import json
from datetime import datetime, timezone
from camera_control.health import status, notify_changes
from camera_control.indexer import run_index

NOW = 1796324400


def test_independent_camera_freshness(settings, archive):
    store, add = archive
    add(uploaded=NOW - 4000)
    add("camera/entry/Room_00_20261203100000.mp4", uploaded=NOW - 100)
    run_index(settings, store, NOW)
    settings.backend = "b2"
    ids = {i["id"] for i in status(settings, NOW)["issues"]}
    assert "uploads:e330" in ids and "uploads:entry" not in ids
    settings.cameras[0]["mode"] = "motion"
    assert "uploads:e330" not in {i["id"] for i in status(settings, NOW)["issues"]}


def test_alert_dedup_recovery_retry(settings, archive):
    settings.ntfy_url = "https://example.invalid/private-topic"
    messages = []
    sender = lambda url, message=None: messages.append(message) or True
    report = {
        "checked_at": NOW,
        "issues": [{"id": "uploads:e330", "message": "No recent uploads"}],
    }
    notify_changes(settings, report, sender)
    assert not messages
    report["checked_at"] += 300
    notify_changes(settings, report, sender)
    assert len(messages) == 1
    report["issues"] = []
    notify_changes(settings, report, sender)
    report["checked_at"] += 120
    notify_changes(settings, report, sender)
    assert len(messages) == 2 and "Recovered" in messages[1]
    report["issues"] = [{"id": "disk", "message": "Disk full"}]
    notify_changes(settings, report, lambda *a: False)
    notify_changes(settings, report, sender)
    assert len(messages) == 3


def test_all_version_report_is_not_confused_with_index(settings, archive, tmp_path):
    settings.bucket = "reolink-video-example"
    settings.retention_report = str(tmp_path / "report.json")
    report = {
        "prefix": "camera/",
        "bucket": settings.bucket,
        "applied": True,
        "bytes_after_snapshot": 99_000_000_000,
        "checked_at": datetime.fromtimestamp(NOW, timezone.utc).isoformat(),
    }
    (tmp_path / "report.json").write_text(json.dumps(report))
    r = status(settings, NOW)
    assert (
        r["storage"]["all_version_bytes"] == 99_000_000_000
        and r["storage"]["indexed_current_bytes"] == 0
    )
    report["bucket"] = "photos"
    (tmp_path / "report.json").write_text(json.dumps(report))
    r = status(settings, NOW)
    assert r["storage"]["all_version_bytes"] is None and "retention" in {
        i["id"] for i in r["issues"]
    }


def test_brief_disconnect_and_recovery_flapping_stay_quiet(settings, archive):
    settings.ntfy_url='https://example.invalid/private-topic'
    messages=[]
    sender=lambda url,message=None: messages.append(message) or True
    def check(at,active,send=sender):
        notify_changes(settings,{'checked_at':NOW+at,'issues':[{'id':'live-preview','message':'Unavailable'}] if active else []},send)
    check(0,True);check(299,True);check(300,False)
    assert not messages  # No recovery for an outage never announced.
    check(400,True);check(699,True)
    assert not messages
    check(700,True,lambda *a:False);check(760,True)
    assert len(messages)==1
    check(800,False);check(919,False);check(920,True)
    assert len(messages)==1  # Brief recovery does not reset the announced outage.
    check(1000,False);check(1120,False);check(1180,False)
    assert len(messages)==2 and 'Recovered' in messages[-1]


def test_failed_outage_delivery_does_not_send_recovery(settings, archive):
    settings.ntfy_url='https://example.invalid/private-topic'
    messages=[]
    def report(at,issues):
        return {'checked_at':NOW+at,'issues':issues}
    issue=[{'id':'ftp','message':'Listener unavailable'}]
    notify_changes(settings,report(0,issue),lambda *a:False)
    notify_changes(settings,report(300,issue),lambda *a:False)
    notify_changes(settings,report(400,[]),lambda *a:messages.append(a) or True)
    notify_changes(settings,report(600,[]),lambda *a:messages.append(a) or True)
    assert not messages
