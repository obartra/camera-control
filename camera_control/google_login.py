"""Google authorization-code sign-in. Secrets/tokens never enter browser storage."""

import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode
import requests
from google.auth.transport.requests import Request
from google.oauth2.id_token import verify_oauth2_token
from . import auth
from .db import connect

COOKIE = "camera_oauth"
CALLBACK = "/auth/google/callback"


def begin(settings):
    state, nonce, verifier, browser = (secrets.token_urlsafe(32) for _ in range(4))
    with connect(settings) as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM oauth_states WHERE expires<=?", (time.time(),))
        if con.execute("SELECT COUNT(*) FROM oauth_states").fetchone()[0] >= 100:
            raise ValueError("Too many sign-in attempts")
        con.execute(
            "INSERT INTO oauth_states VALUES(?,?,?,?,?,?)",
            (
                auth.token_hash(state),
                auth.token_hash(browser),
                nonce,
                verifier,
                time.time() + 600,
                settings.google_client_id,
            ),
        )
    query = urlencode(
        dict(
            client_id=settings.google_client_id,
            redirect_uri=settings.origin + CALLBACK,
            response_type="code",
            scope="openid email",
            state=state,
            nonce=nonce,
            prompt="select_account",
            code_challenge=base64.urlsafe_b64encode(
                hashlib.sha256(verifier.encode()).digest()
            )
            .decode()
            .rstrip("="),
            code_challenge_method="S256",
        )
    )
    return "https://accounts.google.com/o/oauth2/v2/auth?" + query, browser


def consume(settings, state, browser):
    if not state or not browser or len(state) > 128 or len(browser) > 128:
        raise ValueError("Invalid sign-in state")
    with connect(settings) as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT * FROM oauth_states WHERE state_hash=?", (auth.token_hash(state),)
        ).fetchone()
        if (
            not row
            or row["expires"] <= time.time()
            or row["client_id"] != settings.google_client_id
            or not secrets.compare_digest(row["browser_hash"], auth.token_hash(browser))
        ):
            raise ValueError("Invalid sign-in state")
        con.execute(
            "DELETE FROM oauth_states WHERE state_hash=?", (auth.token_hash(state),)
        )
        return dict(row)


def exchange(settings, code, transaction):
    with requests.Session() as session:
        response = session.post(
            "https://oauth2.googleapis.com/token",
            data=dict(
                code=code,
                client_id=settings.google_client_id,
                client_secret=settings.google_client_secret,
                redirect_uri=settings.origin + CALLBACK,
                grant_type="authorization_code",
                code_verifier=transaction["verifier"],
            ),
            timeout=10,
        )
        response.raise_for_status()
        token = response.json()["id_token"]
        # Google's maintained verifier checks signature, audience, issuer and time.
        transport = Request(session=session)

        def bounded_request(*args, **kwargs):
            kwargs["timeout"] = 10
            return transport(*args, **kwargs)

        claims = verify_oauth2_token(token, bounded_request, settings.google_client_id)
    return authorize(settings, claims, transaction["nonce"])


def authorize(settings, claims, nonce):
    email = claims.get("email", "").lower()
    if (
        claims.get("email_verified") is not True
        or email not in settings.google_allowed_emails
        or not claims.get("sub")
        or claims.get("nonce") != nonce
        or claims.get("azp", settings.google_client_id) != settings.google_client_id
    ):
        raise ValueError("Account not allowed")
    return "google:" + email
