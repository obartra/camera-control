import time
from dataclasses import replace
from urllib.parse import urlparse, parse_qs
import pytest
from camera_control import auth, google_login
from camera_control.db import connect, initialize
from camera_control.web import create_app
from test_web import call, ORIGIN


@pytest.fixture
def google(settings, archive):
    settings = replace(
        settings,
        auth_mode="google",
        google_client_id="test-client",
        google_client_secret="test-secret",
        google_allowed_emails=("owner@example.com", "second@example.com"),
    ).validate()
    initialize(settings)
    client = create_app(settings, archive[0]).test_client()
    return settings, client


def start(client):
    r = call(client, "/auth/google/start")
    q = parse_qs(urlparse(r.location).query)
    assert q["scope"] == ["openid email"] and q["code_challenge_method"] == ["S256"]
    assert (
        "HttpOnly" in r.headers["Set-Cookie"]
        and "SameSite=Lax" in r.headers["Set-Cookie"]
    )
    return q["state"][0], q["nonce"][0]


def test_google_session_and_allowlist_revocation(google, monkeypatch):
    settings, client = google
    old = auth.create_session(settings, "legacy-password-user")
    assert auth.current_user(settings, old) is None
    assert (
        call(
            client, "/api/auth/login", "POST", headers={"Origin": ORIGIN}, json={}
        ).status_code
        == 403
    )
    state, nonce = start(client)

    def exchange(s, code, tx):
        assert code == "code" and tx["nonce"] == nonce
        return google_login.authorize(
            s,
            {
                "email": "OWNER@example.com",
                "email_verified": True,
                "sub": "123",
                "nonce": nonce,
            },
            nonce,
        )

    monkeypatch.setattr(google_login, "exchange", exchange)
    result = call(client, "/auth/google/callback?state=" + state + "&code=code")
    assert result.location == "/"
    assert call(client, "/api/auth/me").json["username"] == "google:owner@example.com"
    assert "SameSite=Strict" in result.headers.getlist("Set-Cookie")[0]
    assert (
        call(client, "/auth/google/callback?state=" + state + "&code=code").location
        == "/?signin=failed"
    )
    settings.google_allowed_emails = ("second@example.com",)
    assert call(client, "/api/auth/me").status_code == 401


def test_state_bound_to_browser_expiry_and_single_use(google):
    settings, client = google
    state, _ = start(client)
    browser = client.get_cookie(
        google_login.COOKIE, domain="127.0.0.1", path="/auth/google"
    ).value
    with pytest.raises(ValueError):
        google_login.consume(settings, state, "different-browser")
    assert google_login.consume(settings, state, browser)["verifier"]
    with pytest.raises(ValueError):
        google_login.consume(settings, state, browser)
    state, _ = start(client)
    with connect(settings) as con:
        con.execute("UPDATE oauth_states SET expires=0")
    with pytest.raises(ValueError):
        google_login.consume(settings, state, browser)


@pytest.mark.parametrize(
    "changes",
    [
        {"email": "intruder@example.com"},
        {"email_verified": False},
        {"email_verified": "true"},
        {"nonce": "wrong"},
        {"azp": "wrong-client"},
        {"sub": ""},
    ],
)
def test_disallowed_claims(google, changes):
    settings, _ = google
    claims = {
        "email": "owner@example.com",
        "email_verified": True,
        "nonce": "n",
        "sub": "123",
        **changes,
    }
    with pytest.raises(ValueError):
        google_login.authorize(settings, claims, "n")


def test_provider_error_creates_no_session(google, monkeypatch):
    settings, client = google
    state, _ = start(client)
    monkeypatch.setattr(
        google_login,
        "exchange",
        lambda *a: (_ for _ in ()).throw(ValueError("secret token")),
    )
    r = call(client, "/auth/google/callback?state=" + state + "&code=bad")
    assert r.location == "/?signin=failed"
    assert call(client, "/api/auth/me").status_code == 401
    assert b"secret token" not in r.data


def test_google_signature_audience_issuer_and_expiry():
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization
    from google.auth import jwt, crypt
    from google.auth.exceptions import GoogleAuthError
    from google.oauth2.id_token import verify_oauth2_token
    import json

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode()
    )
    signer = crypt.RSASigner.from_string(private, key_id="test")

    class Response:
        status = 200
        data = json.dumps({"test": public}).encode()

    claims = dict(
        iss="https://accounts.google.com",
        aud="test-client",
        sub="123",
        iat=int(time.time()) - 10,
        exp=int(time.time()) + 600,
    )

    def verify(changes):
        token = jwt.encode(signer, {**claims, **changes}).decode()
        return verify_oauth2_token(token, lambda *args, **kw: Response(), "test-client")

    assert verify({})["sub"] == "123"
    for change in [
        {"aud": "other"},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 100},
        {"iat": int(time.time()) + 1000},
    ]:
        with pytest.raises((ValueError, GoogleAuthError)):
            verify(change)
    bad = jwt.encode(signer, claims).decode()
    bad = bad[:-12] + "AAAAAAAAAAAA"
    with pytest.raises(ValueError):
        verify_oauth2_token(bad, lambda *args, **kw: Response(), "test-client")


def test_exchange_keeps_secret_server_side_and_bounds_network(google, monkeypatch):
    settings, _ = google
    observed = {}

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, **kwargs):
            observed["exchange"] = (url, kwargs)

            class Response:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {"id_token": "signed-provider-token"}

            return Response()

    monkeypatch.setattr(google_login.requests, "Session", Session)

    def request_factory(session):
        def request(url, **kwargs):
            observed["certs"] = (url, kwargs)
            return None

        return request

    monkeypatch.setattr(google_login, "Request", request_factory)

    def verify(token, request, audience):
        assert (
            token == "signed-provider-token" and audience == settings.google_client_id
        )
        request("https://www.googleapis.com/oauth2/v1/certs", method="GET")
        return {
            "email": "second@example.com",
            "email_verified": True,
            "sub": "second",
            "nonce": "nonce",
        }

    monkeypatch.setattr(google_login, "verify_oauth2_token", verify)
    assert (
        google_login.exchange(settings, "code", {"nonce": "nonce", "verifier": "pkce"})
        == "google:second@example.com"
    )
    url, options = observed["exchange"]
    assert url == "https://oauth2.googleapis.com/token"
    assert (
        options["timeout"] == 10 and options["data"]["client_secret"] == "test-secret"
    )
    assert options["data"]["code_verifier"] == "pkce"
    assert options["data"]["redirect_uri"] == ORIGIN + "/auth/google/callback"
    assert observed["certs"][1]["timeout"] == 10
