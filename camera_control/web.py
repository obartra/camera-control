from functools import lru_cache
import gzip
import re
import hashlib
from html import escape
import json
import time
import os
import hmac
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from flask import Flask, Response, g, jsonify, request, send_from_directory, redirect
from werkzeug.exceptions import HTTPException
from . import auth, google_login
from .config import Settings
from .db import initialize, connect
from .health import status, send, state_set, state_get
from .media import day_bounds, timeline
from .playback import Playback, PlaybackError
from . import events
from .exports import Exports
from .storage import make_store, MissingObject, ObjectChanged, StoreUnavailable


@lru_cache(maxsize=16)
def compressed_public_asset(body):
    return gzip.compress(body, compresslevel=5, mtime=0)


def byte_range(value, size):
    if not value:
        return 0, size - 1, False
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
    if not match or not any(match.groups()):
        raise ValueError("Invalid range")
    first, last = match.groups()
    if not first:
        count = int(last)
        if count <= 0:
            raise ValueError("Invalid suffix range")
        start, end = max(0, size - count), size - 1
    else:
        start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        raise ValueError("Unsatisfiable range")
    return start, end, True


def create_app(settings=None, store=None):
    settings = (settings or Settings.from_env()).validate()
    initialize(settings)
    store = store or make_store(settings)
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=4096, MAX_FORM_MEMORY_SIZE=4096)
    static = Path(__file__).parent / "static"
    playback = Playback(settings, store)
    app.extensions["playback"] = playback
    from .live import Live
    live = Live(os.environ.get("LIVE_PREVIEW_DIR", ""))
    app.extensions["live"] = live
    exports = Exports(settings, playback)
    app.extensions["exports"] = exports
    from .event_clips import EventClips
    saved_events = EventClips(settings, exports)
    app.extensions["event_clips"] = saved_events
    from .review_previews import ReviewPreviews
    previews = ReviewPreviews(settings, saved_events)
    app.extensions["review_previews"] = previews
    if os.environ.get("AUTO_EVENT_CLIPS") == "true":
        saved_events.start()
        previews.start()

    @app.get("/monitor/health")
    def external_health():
        # A separate credential can inspect liveness only, never archive data.
        supplied = request.headers.get("Authorization", "")
        if not settings.monitor_token or not hmac.compare_digest(supplied.encode(), ("Bearer " + settings.monitor_token).encode()):
            return jsonify(error="not_found"), 404
        now = time.time()
        state_set(settings, "external_monitor_seen", now)
        snapshot = state_get(settings, "infrastructure") or {}
        return jsonify(ok=True, background_ok=now-900 < snapshot.get("checked_at", 0) <= now+30)

    @app.get("/api/health/subscription")
    def notification_subscription():
        if not settings.ntfy_url:
            return jsonify(error="notifications_not_configured"), 409
        return jsonify(url=settings.ntfy_url)

    @app.route('/api/views', methods=['GET', 'PUT', 'DELETE'])
    def saved_views():
        from . import views
        try:
            if request.method == 'PUT':
                views.save(settings, g.username, request.get_json(silent=True))
            elif request.method == 'DELETE':
                views.remove(settings, g.username, request.get_json(silent=True))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(views=views.listing(settings, g.username))

    @app.before_request
    def guard():
        if request.host != settings.origin.split("://", 1)[1]:
            return jsonify(error="invalid_host"), 400
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("Origin") != settings.origin:
                return jsonify(error="invalid_origin"), 403
        if request.path.startswith("/api/") and request.path != "/api/auth/login":
            g.username = auth.current_user(settings, request.cookies.get(auth.COOKIE))
            if not g.username:
                return jsonify(error="authentication_required"), 401

    @app.after_request
    def headers(response):
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        if settings.secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.errorhandler(Exception)
    def error(exc):
        if isinstance(exc, HTTPException):
            return jsonify(error=exc.name.lower().replace(" ", "_")), exc.code
        # Do not log raw exception strings from storage libraries.
        app.logger.error("Request failed: %s", type(exc).__name__)
        return jsonify(error="internal_error"), 500

    def public_file(name):
        response = send_from_directory(static, name, conditional=False)
        response.headers["Cache-Control"] = "public, max-age=0, must-revalidate"
        if response.mimetype.startswith("text/") or response.mimetype in {
            "application/javascript",
            "application/manifest+json",
            "application/json",
        }:
            response.direct_passthrough = False
            body = response.get_data()
            if name == "index.html":
                # Deployment identity comes from the validated environment, never Git
                # or an untrusted request Host. Include rendered metadata in the ETag.
                body = body.replace(b"__APP_ORIGIN__", escape(settings.origin, quote=True).encode())
                response.set_data(body)
                response.headers.pop("Last-Modified", None)
            response.vary.add("Accept-Encoding")
            if request.accept_encodings["gzip"] > 0 and len(body) > 1024:
                body = compressed_public_asset(body)
                response.set_data(body)
                response.headers["Content-Encoding"] = "gzip"
            response.set_etag(hashlib.sha256(body).hexdigest())
        return response.make_conditional(request)

    @app.get("/")
    def home():
        return public_file("index.html")

    @app.get("/favicon.ico")
    def favicon():
        return public_file("favicon.ico")

    @app.get("/apple-touch-icon.png")
    @app.get("/apple-touch-icon-precomposed.png")
    def apple_icon():
        return public_file("aperture-180.png")

    @app.get("/browserconfig.xml")
    def browser_config():
        return public_file("browserconfig.xml")

    @app.get("/robots.txt")
    def robots():
        return Response("User-agent: *\nDisallow: /\n", mimetype="text/plain")

    @app.get("/assets/<path:name>")
    def assets(name):
        return public_file(name)

    @app.get("/manifest.webmanifest")
    def manifest():
        response = public_file("manifest.webmanifest")
        response.headers["Content-Type"] = "application/manifest+json"
        return response

    @app.get("/sw.js")
    def service_worker():
        return public_file("sw.js")

    @app.get("/auth/config")
    def auth_config():
        return jsonify(
            mode=settings.auth_mode,
            signed_in=bool(
                auth.current_user(settings, request.cookies.get(auth.COOKIE))
            ),
        )

    def session_cookie(response, token):
        response.set_cookie(
            auth.COOKIE,
            token,
            secure=settings.secure,
            httponly=True,
            samesite="Strict",
            max_age=settings.session_hours * 3600,
            path="/",
        )
        return response

    @app.get("/auth/google/start")
    def google_start():
        if settings.auth_mode != "google":
            return jsonify(error="not_available"), 404
        try:
            url, browser = google_login.begin(settings)
        except ValueError:
            return jsonify(error="rate_limited"), 429
        response = redirect(url)
        response.set_cookie(
            google_login.COOKIE,
            browser,
            secure=settings.secure,
            httponly=True,
            samesite="Lax",
            max_age=600,
            path="/auth/google",
        )
        return response

    @app.get(google_login.CALLBACK)
    def google_callback():
        if settings.auth_mode != "google":
            return jsonify(error="not_available"), 404
        response = redirect("/?signin=failed")
        try:
            transaction = google_login.consume(
                settings,
                request.args.get("state"),
                request.cookies.get(google_login.COOKIE),
            )
            code = request.args.get("code", "")
            if not code or len(code) > 4096 or request.args.get("error"):
                raise ValueError("Invalid authorization response")
            username = google_login.exchange(settings, code, transaction)
            # Revoke any prior local session before issuing the replacement.
            auth.logout(settings, request.cookies.get(auth.COOKIE))
            response = session_cookie(
                redirect("/"), auth.create_session(settings, username)
            )
        except Exception:
            # Never log authorization codes, provider responses, tokens or secrets.
            app.logger.warning("Google sign-in rejected")
        response.delete_cookie(
            google_login.COOKIE,
            path="/auth/google",
            secure=settings.secure,
            httponly=True,
            samesite="Lax",
        )
        return response

    @app.post("/api/auth/login")
    def login():
        if settings.auth_mode != "password":
            return jsonify(error="password_signin_disabled"), 403
        data = request.get_json(silent=True) or {}
        username, password = data.get("username", ""), data.get("password", "")
        if (
            not isinstance(username, str)
            or not isinstance(password, str)
            or len(username) > 80
            or len(password) > 256
        ):
            return jsonify(error="invalid_credentials"), 400
        token, err = auth.login(
            settings, username, password, request.remote_addr or "unknown"
        )
        if err:
            response = jsonify(error=err)
            response.status_code = 429 if err == "rate_limited" else 401
            if response.status_code == 429:
                response.headers["Retry-After"] = "900"
            return response
        response = jsonify(username=username)
        response.set_cookie(
            auth.COOKIE,
            token,
            secure=settings.secure,
            httponly=True,
            samesite="Strict",
            max_age=settings.session_hours * 3600,
            path="/",
        )
        return response

    @app.post("/api/auth/logout")
    def logout():
        auth.logout(settings, request.cookies.get(auth.COOKIE))
        response = jsonify(ok=True)
        response.delete_cookie(
            auth.COOKIE,
            path="/",
            secure=settings.secure,
            httponly=True,
            samesite="Strict",
        )
        return response

    @app.get("/api/auth/me")
    def me():
        return jsonify(username=g.username, demo=settings.demo)

    @app.get("/api/status")
    def get_status():
        return jsonify(status(settings))

    @app.route('/api/review', methods=['GET', 'POST', 'DELETE'])
    def motion_review():
        from . import review
        try:
            if request.method in {'POST','DELETE'}:
                review.mark(settings, g.username, request.get_json(silent=True), undo=request.method=='DELETE')
                return jsonify(reviewed=request.method != 'DELETE')
            return jsonify(review.listing(settings, g.username,
                scope=request.args.get('scope', 'new'), cursor=request.args.get('cursor', ''),
                summary=request.args.get('summary') == '1'))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/health/test-alert")
    def test_alert():
        if not settings.ntfy_url:
            return jsonify(error="notifications_not_configured"), 409
        from .health import state_get

        previous = state_get(settings, "notification_test_attempt")
        if previous and time.time() - previous < 60:
            return jsonify(error="try_again_in_one_minute"), 429
        state_set(settings, "notification_test_attempt", time.time())
        if not send(
            settings.ntfy_url,
            "Camera archive: test notification. Confirm receipt on your phone.",
        ):
            return jsonify(error="notification_service_unavailable"), 503
        state_set(settings, "notification_accepted", time.time())
        return jsonify(accepted=True, phone_confirmed=False)

    def get_camera(cid):
        return next((c for c in settings.cameras if c["id"] == cid), None)

    @app.get("/api/cameras/<cid>/events")
    def camera_events(cid):
        from .health import state_get
        camera = get_camera(cid)
        if not camera:
            return jsonify(error="unknown_camera"), 404
        try:
            start, end = day_bounds(request.args.get("date", ""), camera["timezone"])
        except ValueError:
            return jsonify(error="invalid_date"), 400
        # A local, trusted adapter must supply actual alerts. Push notifications
        # alone are not an event source, and an empty list never proves no motion.
        items=events.list_events(settings, cid, start, end)
        for item in items:
            saved=saved_events.metadata(item['id'])
            if saved and (saved['first_at']!=item['first_at'] or saved['last_at']!=item['last_at']):
                saved={'state':'updating'}
            item['saved_clip']=saved
        received=state_get(settings,'motion_mail_'+cid)
        return jsonify(events=items,
                       source='email' if state_get(settings, 'motion_email_seen_'+cid) else camera.get("motion_source", "none"),
                       last_received=received,
                       pre_roll=events.PRE_ROLL, quiet_window=events.QUIET_WINDOW)

    @app.post("/api/exports")
    def create_export():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="invalid_export_interval"), 400
        try:
            result = exports.create(body.get("camera"), body.get("start"), body.get("end"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 409
        return jsonify(result), 202

    @app.get("/api/exports/<jid>")
    def export_status(jid):
        result = exports.get(jid)
        return jsonify(result) if result else (jsonify(error="export_expired"), 410)

    def download_clip(stream, name):
        if stream is None:
            return jsonify(error="export_unavailable"), 410
        size = os.fstat(stream.fileno()).st_size
        try:
            start, end, partial = byte_range(request.headers.get("Range"), size)
        except ValueError:
            stream.close()
            return Response(status=416, headers={"Content-Range": f"bytes */{size}"})
        stream.seek(start)
        token = request.cookies.get(auth.COOKIE)
        def chunks():
            try:
                remaining = end - start + 1
                while remaining and auth.current_user(settings, token):
                    chunk = stream.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk
            finally:
                stream.close()
        response = Response(chunks() if request.method != "HEAD" else (),
                            status=206 if partial else 200, mimetype="video/mp4")
        if request.method == "HEAD":
            stream.close()
        response.call_on_close(stream.close)
        response.headers.update({"Accept-Ranges": "bytes", "Content-Length": str(end-start+1),
                                 "Content-Disposition": f'attachment; filename="{name}"'})
        if partial:
            response.headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return response

    @app.route("/api/exports/<jid>/download", methods=["GET", "HEAD"])
    def export_download(jid):
        return download_clip(exports.open(jid), f'camera-clip-{jid[:8]}.mp4')

    @app.route("/api/events/<int:event_id>/download", methods=["GET", "HEAD"])
    def event_download(event_id):
        return download_clip(saved_events.open(event_id), f'camera-event-{event_id}.mp4')

    @app.route('/api/review/preview/<key>.mp4', methods=['GET','HEAD'])
    def review_preview(key):
        from .review_previews import ready_path
        path = ready_path(settings,key)
        try: stream = path.open('rb') if path else None
        except FileNotFoundError: stream = None
        response = download_clip(stream,'preview.mp4')
        if isinstance(response, Response): response.headers.pop('Content-Disposition',None)
        return response

    @app.get("/api/cameras/<cid>/days")
    def days(cid):
        camera = get_camera(cid)
        if not camera:
            return jsonify(error="unknown_camera"), 404
        tz = ZoneInfo(camera["timezone"])
        with connect(settings) as con:
            rows = con.execute(
                "SELECT start,end FROM recordings WHERE camera_id=? AND status='ready' ORDER BY start",
                (cid,),
            )
            found = set()
            for r in rows:
                found.add(datetime.fromtimestamp(r["start"], tz).date().isoformat())
                found.add(
                    datetime.fromtimestamp(r["end"] - 0.001, tz).date().isoformat()
                )
        return jsonify(days=sorted(found), timezone=camera["timezone"])

    @app.get("/api/cameras/<cid>/timeline")
    def get_timeline(cid):
        camera = get_camera(cid)
        if not camera:
            return jsonify(error="unknown_camera"), 404
        tz = request.args.get("tz", camera["timezone"])
        try:
            start, end = day_bounds(request.args.get("date", ""), tz)
        except (ValueError, ZoneInfoNotFoundError):
            return jsonify(error="invalid_date_or_timezone"), 400
        with connect(settings) as con:
            rows = con.execute(
                "SELECT * FROM recordings WHERE camera_id=? AND status='ready' AND start<? AND end>? ORDER BY start",
                (cid, end, start),
            ).fetchall()
        result = timeline(rows, start, end, time.time())
        result.update(timezone=tz, mode=camera.get("mode", "continuous"))
        return jsonify(result)

    @app.get("/api/follow")
    def follow():
        ids = request.args.get("cameras", "").split(",")
        if (
            not 1 <= len(ids) <= 12
            or len(set(ids)) != len(ids)
            or any(not get_camera(cid) for cid in ids)
        ):
            return jsonify(error="invalid_cameras"), 400
        rows = []
        with connect(settings) as con:
            for cid in ids:
                rows.extend(
                    dict(r)
                    for r in con.execute(
                        "SELECT id,camera_id,start,end,duration,etag FROM recordings WHERE camera_id=? AND status='ready' AND start<=? ORDER BY end DESC,id DESC LIMIT 32",
                        (cid, time.time()),
                    )
                )
        revision = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        if not rows:
            return jsonify(start=None, end=None, revision=revision, live=live.snapshot(ids))
        end = min(time.time(), max(r["end"] for r in rows))
        # Follow the newest completed footage. Upload cadence already imposes
        # delay; do not add another whole recording interval of replay.
        target = end - 12
        covering = [r for r in rows if r["start"] <= target < r["end"]]
        start = (
            target if covering else min(r["start"] for r in rows if r["end"] > target)
        )
        return jsonify(start=start, end=end, revision=revision, live=live.snapshot(ids))

    @app.get("/api/live/<cid>/<epoch>.m3u8")
    def live_manifest(cid, epoch):
        if not get_camera(cid):
            return jsonify(error="unknown_camera"), 404
        result = live.manifest(cid, epoch)
        if result is None:
            return jsonify(error="live_preview_unavailable"), 503
        return Response(result, mimetype="application/vnd.apple.mpegurl")

    @app.get("/api/live/<cid>/assets/<name>")
    def live_asset(cid, name):
        if not get_camera(cid):
            return jsonify(error="unknown_camera"), 404
        stream = live.asset(cid, name)
        if stream is None:
            return jsonify(error="live_fragment_expired"), 410
        def chunks():
            try:
                while chunk := stream.read(65536):
                    if not auth.current_user(settings, request.cookies.get(auth.COOKIE)):
                        break
                    yield chunk
            finally:
                stream.close()
        # Preserve request context for session revalidation during streaming.
        from flask import stream_with_context
        if request.method == 'HEAD':
            stream.close()
            return Response(mimetype="video/mp4")
        return Response(stream_with_context(chunks()), mimetype="video/mp4")

    @app.get("/api/cameras/<cid>/moment")
    def moment(cid):
        camera = get_camera(cid)
        if not camera:
            return jsonify(error="unknown_camera"), 404
        try:
            naive = datetime.fromisoformat(
                request.args.get("date", "") + "T" + request.args.get("time", "")
            )
            if naive.tzinfo is not None:
                raise ValueError()
            zone = ZoneInfo(camera["timezone"])
            choices = set()
            for fold in (0, 1):
                stamp = naive.replace(tzinfo=zone, fold=fold).timestamp()
                if datetime.fromtimestamp(stamp, zone).replace(tzinfo=None) == naive:
                    choices.add(stamp)
            if not choices:
                return jsonify(error="time_does_not_exist_on_this_date"), 400
            return jsonify(times=sorted(choices))
        except (ValueError, OverflowError):
            return jsonify(error="invalid_time"), 400

    def media(rid, download=False):
        with connect(settings) as con:
            r = con.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
        if not r:
            return jsonify(error="unknown_recording"), 404
        if r["status"] == "missing":
            return jsonify(error="recording_no_longer_available"), 410
        if r["status"] != "ready":
            return jsonify(error="recording_not_ready"), 422
        try:
            obj = store.head(r["object_key"])
            if obj.etag != r["etag"] or obj.size != r["size"]:
                return jsonify(error="recording_changed_wait_for_index"), 409
            range_header = request.headers.get("Range")
            if request.headers.get("If-Range") not in {None, obj.etag}:
                range_header = None
            try:
                start, end, partial = byte_range(range_header, obj.size)
            except ValueError:
                response = jsonify(error="invalid_range")
                response.status_code = 416
                response.headers["Content-Range"] = f"bytes */{obj.size}"
                return response
            stream = (
                None
                if request.method == "HEAD"
                else store.read(obj.key, start, end, obj.etag)
            )
        except MissingObject:
            with connect(settings) as con:
                con.execute("UPDATE recordings SET status='missing' WHERE id=?", (rid,))
            return jsonify(error="recording_no_longer_available"), 410
        except ObjectChanged:
            return jsonify(error="recording_changed_wait_for_index"), 409
        except StoreUnavailable:
            response = jsonify(error="storage_temporarily_unavailable")
            response.status_code = 503
            response.headers["Retry-After"] = "10"
            return response
        token = request.cookies.get(auth.COOKIE)

        def chunks():
            try:
                remaining = end - start + 1
                while remaining:
                    if not auth.current_user(settings, token):
                        break
                    chunk = stream.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk
            finally:
                if stream:
                    stream.close()

        response = Response(
            chunks() if stream else (),
            status=206 if partial else 200,
            mimetype="video/mp4",
        )
        if stream:
            response.call_on_close(stream.close)
        response.headers.update(
            {
                "Accept-Ranges": "bytes",
                "Content-Length": str(end - start + 1),
                "ETag": obj.etag,
            }
        )
        if partial:
            response.headers["Content-Range"] = f"bytes {start}-{end}/{obj.size}"
        if download:
            # Safe portable filename, no storage key disclosure.
            response.headers["Content-Disposition"] = (
                f'attachment; filename="recording-{rid}.mp4"'
            )
        return response

    @app.route("/api/recordings/<int:rid>/stream", methods=["GET", "HEAD"])
    def stream(rid):
        return media(rid)

    @app.route("/api/recordings/<int:rid>/download", methods=["GET", "HEAD"])
    def download(rid):
        return media(rid, True)

    @app.post("/api/playback")
    def start_playback():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="invalid_playback_window"), 400
        try:
            result = playback.create(
                body.get("cameras"),
                body.get("start"),
                body.get("replace", True),
                body.get("quality", "original"),
                client=body.get("client", "legacy"),
                seconds=body.get("seconds", 120),
            )
        except ValueError:
            return jsonify(error="invalid_playback_window"), 400
        except PlaybackError as exc:
            return jsonify(error=str(exc)), 503
        return jsonify(result), 202

    @app.get("/api/playback/<sid>")
    def playback_status(sid):
        result = playback.get(sid)
        return jsonify(result) if result else (jsonify(error="playback_expired"), 410)

    @app.delete("/api/playback/<sid>")
    def stop_playback(sid):
        playback.cancel(sid)
        return jsonify(ok=True)

    @app.get("/api/playback/<sid>/<name>.m3u8")
    def playback_manifest(sid, name):
        result = playback.manifest(sid, name + ".m3u8")
        if result is None:
            return jsonify(error="playback_expired"), 410
        return Response(result, mimetype="application/vnd.apple.mpegurl")

    @app.get("/api/playback/<sid>/assets/<key>/<name>")
    def playback_asset(sid, key, name):
        stream = playback.asset(sid, key, name)
        if stream is None:
            return jsonify(error="playback_expired"), 410
        token = request.cookies.get(auth.COOKIE)

        def chunks():
            try:
                while auth.current_user(settings, token):
                    chunk = stream.read(65536)
                    if not chunk:
                        break
                    yield chunk
            finally:
                stream.close()

        response = Response(chunks(), mimetype="video/mp2t")
        response.call_on_close(stream.close)
        return response

    return app
