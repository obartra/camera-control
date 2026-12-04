import pytest
from camera_control.db import initialize, connect
from camera_control.events import ingest, list_events, recording_parts


def test_grouping_deduplicates_and_bridges_out_of_order_alerts(settings):
    initialize(settings)
    a = ingest(settings, "e330", "a", 1000, now=1200)
    b = ingest(settings, "e330", "b", 1100, now=1200)
    assert a != b
    assert ingest(settings, "e330", "middle", 1050, now=1200) == a
    assert ingest(settings, "e330", "b", 1100, now=1200) == a
    events = list_events(settings, "e330", 0, 2000, now=1120)
    assert len(events) == 1
    assert (events[0]["start"], events[0]["end"], events[0]["state"]) == (
        995,
        1160,
        "collecting",
    )
    assert ingest(settings, "e330", "separate", 1160, now=1200) != a
    assert ingest(settings, "entry", "a", 1000, now=1200) != a


@pytest.mark.parametrize(
    "stamp", [float("nan"), float("inf"), True, 1231, -90000, "1000"]
)
def test_invalid_alerts_cannot_create_events(settings, stamp):
    initialize(settings)
    with pytest.raises(ValueError):
        ingest(settings, "e330", "id", stamp, now=1200)
    with connect(settings) as con:
        assert con.execute("SELECT COUNT(*) FROM motion_events").fetchone()[0] == 0


def test_event_source_is_private_and_disconnected_by_default(settings, archive):
    from camera_control.web import create_app
    from camera_control import auth

    app = create_app(settings, archive[0])
    client = app.test_client()
    url = "/api/cameras/e330/events?date=2026-12-03"
    assert client.get(url, base_url=settings.origin).status_code == 401
    auth.set_password(settings, "viewer", "correct-demo-password")
    client.post(
        "/api/auth/login",
        base_url=settings.origin,
        headers={"Origin": settings.origin},
        json={"username": "viewer", "password": "correct-demo-password"},
    )
    result = client.get(url, base_url=settings.origin).json
    assert result["source"] == "none" and result["events"] == []
    from camera_control.health import state_set
    state_set(settings, 'motion_mail_e330', {'kind':'test','received_at':123})
    assert client.get(url, base_url=settings.origin).json['source'] == 'none'
    state_set(settings, 'motion_email_seen_e330', 123)
    assert client.get(url, base_url=settings.origin).json['source'] == 'email'
    assert (
        client.post("/api/exports", base_url=settings.origin, json={}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/exports",
            base_url=settings.origin,
            headers={"Origin": settings.origin},
            json=[],
        ).status_code
        == 400
    )
    assert (
        client.get(
            "/api/exports/unknown/download", base_url=settings.origin
        ).status_code
        == 410
    )
    app.extensions["playback"].close()


def test_isolated_mail_spool_is_consumed_once_without_editing_it(
    settings, tmp_path, monkeypatch
):
    import json, time
    from camera_control.events import drain_spool
    from camera_control.health import state_get

    initialize(settings)
    spool = tmp_path / "spool"
    spool.mkdir()
    monkeypatch.setenv("MOTION_SPOOL", str(spool))
    path = spool / "0001-e330.json"
    stamp = time.time() - 5
    path.write_text(
        json.dumps(
            {
                "camera": "e330",
                "id": "sample-alert",
                "at": stamp,
                "received_at": stamp,
                "kind": "motion",
            }
        )
    )
    drain_spool(settings)
    drain_spool(settings)
    with connect(settings) as con:
        assert con.execute("SELECT COUNT(*) FROM motion_signals").fetchone()[0] == 1
    assert path.exists()
    assert state_get(settings, "motion_mail_e330")["kind"] == "motion"
    assert state_get(settings, "motion_email_seen_e330") == stamp
