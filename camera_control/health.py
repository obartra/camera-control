import json
import os
import shutil
import socket
import ssl
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler
from .db import connect


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(url, message=None, *, click=None):
    """No credentials/URLs in errors; no redirect forwarding to another destination."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username:
        return False
    try:
        headers = {"Content-Type": "text/plain; charset=utf-8"}
        if click is not None:
            target = urlparse(click)
            if target.scheme != "https" or not target.hostname or target.username or any(c in click for c in "\r\n"):
                return False
            headers.update({"Click": click, "Title": "Camera Control"})
        data = message.encode() if message is not None else None
        request = Request(url, data=data, headers=headers)
        with build_opener(NoRedirect()).open(request, timeout=8) as r:
            return 200 <= r.status < 300
    except Exception:
        return False


def state_get(settings, key):
    with connect(settings) as con:
        row = con.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def state_set(settings, key, value):
    with connect(settings) as con:
        con.execute(
            "INSERT INTO state VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )


def status(settings, now=None, infrastructure=False):
    now = now or time.time()
    issues, cameras = [], []
    if os.environ.get('LIVE_PREVIEW_DIR'):
        from .live import Live
        preview = Live(os.environ['LIVE_PREVIEW_DIR']).read()
        if preview is None:
            issues.append({'id':'live-preview','message':'Near-live preview is unavailable; completed archive uploads remain independent'})
    external = state_get(settings, "external_monitor_seen")
    if settings.monitor_token and (not external or not now-3600 < external <= now+30):
        issues.append({"id": "external-monitor", "message": "Independent outage checks have not reported in the last 60 minutes"})
    if os.environ.get('MOTION_SPOOL') or any(c.get('motion_source') == 'email' for c in settings.cameras):
        try:
            spool=Path(os.environ['MOTION_SPOOL'])
            checked=json.loads((spool.parent/'heartbeat.json').read_text())['checked_at']
            if not now-180 < checked <= now+30:
                raise ValueError('stale')
        except (OSError,ValueError,TypeError,KeyError):
            issues.append({'id':'motion-receiver','message':'Motion email receiver is unavailable or its heartbeat is stale'})
    with connect(settings) as con:
        if os.environ.get('AUTO_EVENT_CLIPS') == 'true':
            behind=con.execute("""SELECT COUNT(*) FROM motion_events e LEFT JOIN event_clips c ON c.event_id=e.id
                WHERE e.last_at BETWEEN ? AND ? AND (c.event_id IS NULL OR c.state IN ('waiting','preparing','failed'))""",
                (now-86400,now-1200)).fetchone()[0]
            if behind:
                issues.append({'id':'event-clips','message':'Automatic event clips are waiting for recordings or processing for over 20 minutes'})
        indexed_bytes = con.execute(
            "SELECT COALESCE(SUM(size),0) FROM recordings WHERE status<>'missing'"
        ).fetchone()[0]
        for c in settings.cameras:
            cid = c["id"]
            r = con.execute(
                "SELECT MIN(start) oldest,MAX(end) newest,MAX(uploaded) uploaded,COUNT(*) count FROM recordings WHERE camera_id=? AND status='ready'",
                (cid,),
            ).fetchone()
            bad = con.execute(
                "SELECT COUNT(*) FROM recordings WHERE camera_id=? AND status NOT IN ('ready','missing','incomplete')",
                (cid,),
            ).fetchone()[0]
            scan = con.execute(
                "SELECT * FROM scans WHERE camera_id=?", (cid,)
            ).fetchone()
            scan_ok = (
                scan
                and not scan["error"]
                and scan["completed"]
                and now - scan["completed"] < 900
            )
            if not settings.demo:
                if not scan_ok:
                    issues.append(
                        {
                            "id": f"index:{cid}",
                            "message": f"{c['name']}: recording index is incomplete or stale",
                        }
                    )
                if c.get("mode", "continuous") == "continuous":
                    if r["uploaded"] is None:
                        issues.append(
                            {
                                "id": f"uploads:{cid}",
                                "message": f"{c['name']}: awaiting first valid recording",
                            }
                        )
                    elif now - r["uploaded"] > c.get("stale_seconds", 1800):
                        issues.append(
                            {
                                "id": f"uploads:{cid}",
                                "message": f"{c['name']}: no recent completed uploads",
                            }
                        )
                if bad:
                    issues.append(
                        {
                            "id": f"media:{cid}",
                            "message": f"{c['name']}: {bad} recording(s) need inspection",
                        }
                    )
            cameras.append(
                {
                    "id": cid,
                    "name": c["name"],
                    "timezone": c["timezone"],
                    "mode": c.get("mode", "continuous"),
                    **dict(r),
                    "unindexed": bad,
                    "index_complete": bool(scan_ok),
                }
            )
    storage = {
        "limit_bytes": settings.limit_bytes,
        "indexed_current_bytes": indexed_bytes,
        "all_version_bytes": None,
        "measured_at": None,
        "managed_by": "Existing camera archive cleanup",
    }
    if settings.retention_report:
        try:
            report = json.loads(Path(settings.retention_report).read_text())
            if (
                report["prefix"] != "camera/"
                or report["bucket"] != settings.bucket
                or report.get("applied") is not True
            ):
                raise ValueError("Wrong retention report")
            checked = datetime.fromisoformat(report["checked_at"]).timestamp()
            storage.update(
                all_version_bytes=report["bytes_after_snapshot"], measured_at=checked,
                unfinished_bytes=report.get("unfinished_bytes"),
                unfinished_uploads=report.get("unfinished_uploads"),
                completed_version_bytes=report.get("completed_version_bytes"),
                stale_uploads_aborted=report.get("stale_uploads_aborted", 0),
            )
            if now - checked > 600:
                issues.append(
                    {"id": "retention", "message": "Storage cleanup report is stale"}
                )
            if report["bytes_after_snapshot"] > settings.limit_bytes:
                issues.append(
                    {
                        "id": "capacity",
                        "message": "Recording pool is above its storage target",
                    }
                )
        except (OSError, ValueError, KeyError, TypeError):
            issues.append(
                {"id": "retention", "message": "Storage cleanup report is unavailable"}
            )
    elif not settings.demo:
        issues.append(
            {"id": "retention", "message": "Storage cleanup reporting is not connected"}
        )
    if infrastructure:
        disk = shutil.disk_usage(settings.data_dir)
        if disk.used / disk.total > 0.85:
            issues.append({"id": "disk", "message": "Server disk is above 85% usage"})
        if settings.ftp_host:
            try:
                with socket.create_connection(
                    (settings.ftp_host, settings.ftp_port), timeout=3
                ):
                    pass
            except OSError:
                issues.append({"id": "ftp", "message": "FTP listener is unreachable"})
        if settings.certificate_path:
            try:
                cert = ssl._ssl._test_decode_cert(settings.certificate_path)
                expires = ssl.cert_time_to_seconds(cert["notAfter"])
                if expires - now < 86400:
                    issues.append(
                        {
                            "id": "certificate",
                            "message": "TLS certificate expires in less than 24 hours",
                        }
                    )
            except (OSError, ValueError, ssl.SSLError):
                issues.append(
                    {
                        "id": "certificate",
                        "message": "TLS certificate could not be checked",
                    }
                )
        state_set(
            settings,
            "infrastructure",
            {
                "checked_at": now,
                "issues": [
                    i for i in issues if i["id"] in {"disk", "ftp", "certificate"}
                ],
            },
        )
    else:
        snapshot = state_get(settings, "infrastructure")
        if snapshot:
            issues.extend(snapshot["issues"])
        if not settings.demo and (not snapshot or now - snapshot["checked_at"] > 900):
            issues.append(
                {"id": "monitor", "message": "Background health checks are stale"}
            )
    return {
        "demo": settings.demo,
        "checked_at": now,
        "cameras": cameras,
        "storage": storage,
        "issues": issues,
        "notifications": {
            "configured": bool(settings.ntfy_url),
            "last_accepted": state_get(settings, "notification_accepted"),
            "phone_confirmed": False,
            "heartbeat_configured": bool(settings.heartbeat_url or settings.monitor_token),
            "external_last_seen": external,
        },
    }


# Delay transient availability alerts, while capacity/certificate warnings stay immediate.
CONNECTION_ISSUES = {'live-preview','external-monitor','motion-receiver','ftp','monitor'}


def notification_grace(key, active):
    transient = key in CONNECTION_ISSUES or key.startswith(('uploads:', 'index:'))
    return (300 if active else 120) if transient else 0


def notify_changes(settings, report, sender=send):
    now = report["checked_at"]
    current = {i["id"]: i["message"] for i in report["issues"]}
    pending = state_get(settings, 'notification_debounce') or {}
    with connect(settings) as con:
        old = {r["key"]: dict(r) for r in con.execute("SELECT * FROM alerts")}
    for key in sorted(current.keys() | old.keys() | pending.keys()):
        active = key in current
        previous = old.get(key)
        changed = not previous or bool(previous["active"]) != active
        # Migrate the last delivered state, including a recovery still awaiting retry.
        announced = bool(previous and (bool(previous['active']) == bool(previous['notified'])))
        item = pending.setdefault(key, {'announced': announced})
        notified = active == item['announced']
        if notified:
            item.pop('since', None)
            item.pop('active', None)
        else:
            if item.get('active') != active or 'since' not in item or now < item['since']:
                item.update(active=active, since=now)
            if now-item['since'] >= notification_grace(key,active) and settings.ntfy_url:
                message = current[key] if active else f"Recovered: {key}"
                notified = sender(settings.ntfy_url, f"Camera archive: {message}")
                if notified:
                    item.clear()
                    item['announced'] = active
                    state_set(settings, "notification_accepted", now)
        with connect(settings) as con:
            con.execute(
                """INSERT INTO alerts VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET
                active=excluded.active,notified=excluded.notified,changed=excluded.changed""",
                (key,int(active),int(notified),now if changed else previous["changed"]),
            )
    state_set(settings,'notification_debounce',pending)
    if settings.heartbeat_url:
        # Liveness independent of camera health; individual issues have separate alerts.
        sender(settings.heartbeat_url)
