import pytest
from camera_control.auth import set_password
from camera_control.indexer import run_index
from camera_control.storage import StoreUnavailable
from camera_control.web import create_app, byte_range

ORIGIN = "http://127.0.0.1:8091"


@pytest.fixture
def web(settings, archive):
    store, add = archive
    obj = add()
    run_index(settings, store, 1796324400)
    set_password(settings, "viewer", "correct-demo-password")
    app = create_app(settings, store)
    app.testing = True
    return app.test_client(), store, obj


def call(client, path, method="GET", **kwargs):
    return client.open(path, method=method, base_url=ORIGIN, **kwargs)


def login(client):
    return call(
        client,
        "/api/auth/login",
        "POST",
        json={"username": "viewer", "password": "correct-demo-password"},
        headers={"Origin": ORIGIN},
    )


def test_auth_csrf_range_and_original_download(web):
    client, store, obj = web
    assert (
        call(client, "/api/status").status_code == 401
        and call(client, "/api/recordings/1/stream").status_code == 401
    )
    assert call(client, "/api/auth/login", "POST", json={}).status_code == 403
    response = login(client)
    assert response.status_code == 200
    assert (
        "HttpOnly" in response.headers["Set-Cookie"]
        and "SameSite=Strict" in response.headers["Set-Cookie"]
    )
    assert call(client, "/api/status").status_code == 200
    r = call(client, "/api/recordings/1/stream", headers={"Range": "bytes=10-19"})
    assert (
        r.status_code == 206 and r.headers["Content-Range"] == f"bytes 10-19/{obj.size}"
    )
    assert r.data == store.path(obj.key).read_bytes()[10:20]
    head = call(
        client, "/api/recordings/1/stream", "HEAD", headers={"Range": "bytes=-10"}
    )
    assert head.status_code == 206 and head.data == b""
    original = call(client, "/api/recordings/1/download")
    assert (
        original.data == store.path(obj.key).read_bytes()
        and "attachment" in original.headers["Content-Disposition"]
    )
    assert (
        call(
            client, "/api/recordings/1/stream", headers={"Range": "bytes=1-2,5-6"}
        ).status_code
        == 416
    )
    assert (
        call(client, "/api/auth/logout", "POST", headers={"Origin": ORIGIN}).status_code
        == 200
    )
    assert call(client, "/api/recordings/1/stream").status_code == 401


def test_expired_object_and_storage_failure(web):
    client, store, obj = web
    login(client)
    original = store.head

    def fail(key):
        raise StoreUnavailable()

    store.head = fail
    r = call(client, "/api/recordings/1/stream")
    assert r.status_code == 503 and r.headers["Retry-After"] == "10"
    store.head = original
    store.path(obj.key).unlink()
    assert call(client, "/api/recordings/1/stream").status_code == 410


def test_password_change_revokes_session_and_restart_preserves_it(settings, web):
    client, store, obj = web
    login(client)
    cookie = client.get_cookie("camera_session", domain="127.0.0.1")
    second = create_app(settings, store).test_client()
    second.set_cookie("camera_session", cookie.value, domain="127.0.0.1")
    assert call(second, "/api/status").status_code == 200
    set_password(settings, "viewer", "another-secure-password")
    assert call(second, "/api/status").status_code == 401


def test_validation_and_date_api(web):
    client, _, _ = web
    login(client)
    assert (
        call(client, "/api/cameras/e330/timeline?date=2026-12-03").json["clips"][0][
            "duration"
        ]
        == 8
    )
    assert (
        call(
            client, "/api/cameras/e330/timeline?date=2026-12-03&tz=invalid"
        ).status_code
        == 400
    )
    assert call(client, "/api/cameras/e330/days").json["days"] == ["2026-12-03"]
    assert client.get("/", base_url="http://evil.invalid").status_code == 400
    assert call(client, "/assets/../../config.py").status_code == 404


def test_login_rate_limit(web):
    client, _, _ = web
    for _ in range(10):
        assert (
            call(
                client,
                "/api/auth/login",
                "POST",
                json={"username": "viewer", "password": "wrong"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 401
        )
    assert login(client).status_code == 429


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, (0, 99, False)),
        ("bytes=0-0", (0, 0, True)),
        ("bytes=90-", (90, 99, True)),
        ("bytes=-200", (0, 99, True)),
    ],
)
def test_range(value, expected):
    assert byte_range(value, 100) == expected


@pytest.mark.parametrize(
    "value", ["bytes=-0", "bytes=100-", "bytes=20-10", "bytes=1-2,3-4", "junk"]
)
def test_invalid_range(value):
    with pytest.raises(ValueError):
        byte_range(value, 100)


def test_synchronized_cameras_share_utc_window(settings, archive):
    store, add = archive
    settings.cameras[1]["timezone"] = "America/Chicago"
    add("camera/e330/Room_00_20261203100000.mp4")
    add("camera/entry/Room_00_20261203090000.mp4")
    run_index(settings, store, 1796324400)
    set_password(settings, "viewer", "correct-demo-password")
    client = create_app(settings, store).test_client()
    login(client)
    a = call(
        client, "/api/cameras/e330/timeline?date=2026-12-03&tz=America/New_York"
    ).json
    b = call(
        client, "/api/cameras/entry/timeline?date=2026-12-03&tz=America/New_York"
    ).json
    assert a["start"] == b["start"] and a["end"] == b["end"]
    assert a["clips"][0]["start"] == b["clips"][0]["start"]


def test_time_jump_respects_camera_timezone_and_dst(web):
    client, _, _ = web
    login(client)
    assert call(client, "/api/cameras/e330/moment?date=2026-12-03&time=10:00:10").json[
        "times"
    ] == [1796310010]
    assert (
        len(
            call(client, "/api/cameras/e330/moment?date=2026-11-01&time=01:30").json[
                "times"
            ]
        )
        == 2
    )
    assert (
        call(client, "/api/cameras/e330/moment?date=2026-03-08&time=02:30").status_code
        == 400
    )
    assert (
        call(
            client, "/api/cameras/e330/moment?date=2026-12-03&time=10:00%2B03:00"
        ).status_code
        == 400
    )


def test_follow_latest_is_authenticated_scoped_and_changes_on_new_upload(
    web, settings, archive
):
    client, store, obj = web
    assert call(client, "/api/follow?cameras=e330").status_code == 401
    login(client)
    for ids in ("", "unknown", "e330,e330", "e330,entry,other"):
        assert call(client, "/api/follow?cameras=" + ids).status_code == 400
    empty = call(client, "/api/follow?cameras=entry").json
    assert empty["start"] is None and empty["end"] is None
    first = call(client, "/api/follow?cameras=e330").json
    assert first["start"] == 1796310000 and first["end"] == 1796310008
    assert set(first) == {"start", "end", "revision", "live"}
    assert first["live"] is None
    assert first == call(client, "/api/follow?cameras=e330").json
    _, add = archive
    add("camera/e330/Room_00_20261203100008.mp4")
    run_index(settings, store, 1796324400)
    second = call(client, "/api/follow?cameras=e330,entry").json
    assert second["end"] == first["end"] + 8
    assert second["revision"] != first["revision"]
    # A new calendar day does not require a browser page/date reload.
    add("camera/e330/Room_00_20261202235956.mp4")
    run_index(settings, store, 1796324400)
    assert call(client, "/api/follow?cameras=e330").json["end"] == second["end"]


def test_follow_starts_near_completed_edge_even_with_long_camera_files(web, settings):
    from camera_control.db import connect

    client, _, _ = web
    login(client)
    with connect(settings) as con:
        con.execute("UPDATE recordings SET duration=250,end=start+250")
    result = call(client, "/api/follow?cameras=e330").json
    assert result["end"] - result["start"] == 12


def test_installability_public_cache_and_private_no_store(web):
    import gzip, struct

    client, _, _ = web
    manifest = call(client, "/manifest.webmanifest")
    assert manifest.mimetype == "application/manifest+json"
    assert (
        manifest.json["display"] == "standalone" and manifest.json["start_url"] == "/"
    )
    for icon in manifest.json["icons"]:
        r = call(client, icon["src"])
        assert r.data[:8] == b"\x89PNG\r\n\x1a\n"
        size = int(icon["sizes"].split("x")[0])
        assert struct.unpack(">II", r.data[16:24]) == (size, size)
    script = call(client, "/sw.js")
    assert script.status_code == 200 and b"/api/" not in script.data
    plain = call(client, "/assets/app.js")
    compressed = call(client, "/assets/app.js", headers={"Accept-Encoding": "gzip"})
    assert compressed.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(compressed.data) == plain.data
    assert len(compressed.data) < len(plain.data) / 2
    assert "must-revalidate" in plain.headers["Cache-Control"]
    assert (
        call(
            client, "/assets/app.js", headers={"If-None-Match": plain.headers["ETag"]}
        ).status_code
        == 304
    )
    assert (
        call(
            client, "/assets/app.js", headers={"Accept-Encoding": "gzip;q=0"}
        ).headers.get("Content-Encoding")
        is None
    )
    assert call(client, "/auth/config").json["signed_in"] is False
    assert call(client, "/api/status").headers["Cache-Control"] == "no-store"
    login(client)
    assert call(client, "/auth/config").json["signed_in"] is True
    assert call(client, "/api/status").headers["Cache-Control"] == "no-store"


def test_brand_metadata_uses_configured_origin_and_public_icons(web):
    import gzip
    from html.parser import HTMLParser

    client, _, _ = web
    page = call(client, "/")
    text = page.data.decode()
    assert "__APP_ORIGIN__" not in text
    assert '<title>Camera Control — Your home, in view.</title>' in text
    assert 'content="noindex, nofollow, noarchive"' in text
    assert 'content="http://127.0.0.1:8091/assets/camera-control-share.jpg"' in text
    assert gzip.decompress(call(client, "/", headers={"Accept-Encoding": "gzip"}).data) == page.data
    assert call(client, "/", headers={"If-None-Match": page.headers["ETag"]}).status_code == 304
    assert b"Disallow: /" in call(client, "/robots.txt").data
    assert call(client, "/favicon.ico").data[:4] == b"\x00\x00\x01\x00"
    assert call(client, "/apple-touch-icon.png").data == call(client, "/assets/aperture-180.png").data
    manifest = call(client, "/manifest.webmanifest").json
    assert manifest["name"] == "Camera Control"
    assert manifest["short_name"] == "Cameras"
    assert any(i["purpose"] == "maskable" for i in manifest["icons"])

    class Links(HTMLParser):
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "link" and attrs.get("rel") in {"icon", "apple-touch-icon"}:
                assert call(client, attrs["href"]).status_code == 200

    Links().feed(text)


def test_saved_event_download_requires_session_and_supports_ranges(settings, web):
    import time
    from camera_control.db import connect

    client, _, _ = web
    path = settings.data_dir / 'event-clips' / ('a' * 32 + '.mp4')
    path.write_bytes(b'0123456789')
    with connect(settings) as con:
        eid = con.execute("INSERT INTO motion_events(camera_id,first_at,last_at) VALUES('e330',100,110)").lastrowid
        con.execute("INSERT INTO event_clips(event_id,first_at,last_at,state,filename,bytes,created,expires) VALUES(?,100,110,'ready',?,10,?,?)",
                    (eid, path.name, time.time(), time.time()+60))
    url = f'/api/events/{eid}/download'
    assert call(client, url).status_code == 401
    login(client)
    response = call(client, url, headers={'Range': 'bytes=2-5'})
    assert response.status_code == 206 and response.data == b'2345'
    assert response.headers['Content-Range'] == 'bytes 2-5/10'
    assert response.headers['Cache-Control'] == 'no-store'
    assert 'attachment' in response.headers['Content-Disposition']
    response = call(client, url, 'HEAD')
    assert response.status_code == 200 and response.data == b''
    with connect(settings) as con:
        con.execute('UPDATE motion_events SET last_at=111 WHERE id=?', (eid,))
    assert call(client, url).status_code == 410
