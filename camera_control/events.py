"""Motion metadata only. Recordings remain in the existing rolling archive."""

import math
import time
import json
import os
from pathlib import Path
from .db import connect

PRE_ROLL = 10
QUIET_WINDOW = 60


def drain_spool(settings):
    """Consume bounded, text-free metadata from the isolated receiver account."""
    from .health import state_get, state_set

    location = os.environ.get("MOTION_SPOOL")
    if not location:
        return
    cursor = state_get(settings, "motion_spool_cursor") or ""
    paths = sorted(p for p in Path(location).glob("*.json") if p.name > cursor)[:100]
    for path in paths:
        try:
            if path.stat().st_size > 2048:
                raise ValueError("oversized_metadata")
            item = json.loads(path.read_text())
            cid = item["camera"]
            if cid not in {c["id"] for c in settings.cameras}:
                raise ValueError("unknown_camera")
            if item["kind"] == "motion":
                ingest(settings, cid, item["id"], item["at"])
                state_set(settings, "motion_email_seen_" + cid, item["received_at"])
            elif item["kind"] != "test":
                raise ValueError("invalid_signal_kind")
            state_set(
                settings,
                "motion_mail_" + cid,
                {"received_at": item["received_at"], "kind": item["kind"]},
            )
        except (ValueError, KeyError, TypeError):
            state_set(settings, "motion_spool_rejected", time.time())
        state_set(settings, "motion_spool_cursor", path.name)


def ingest(settings, camera_id, signal_id, at, now=None):
    now = time.time() if now is None else now
    if (
        camera_id not in {c["id"] for c in settings.cameras}
        or not isinstance(signal_id, str)
        or not 1 <= len(signal_id) <= 128
        or isinstance(at, bool)
        or not isinstance(at, (int, float))
        or not math.isfinite(at)
        or not now - 86400 <= at <= now + 30
    ):
        raise ValueError("invalid_motion_signal")
    with connect(settings) as con:
        con.execute("BEGIN IMMEDIATE")
        prior = con.execute(
            "SELECT event_id FROM motion_signals WHERE camera_id=? AND signal_id=?",
            (camera_id, signal_id),
        ).fetchone()
        if prior:
            return prior["event_id"]
        count = con.execute(
            "SELECT COUNT(*) FROM motion_signals WHERE camera_id=? AND at>?",
            (camera_id, now - 3600),
        ).fetchone()[0]
        if count >= 3600:
            raise ValueError("motion_rate_limit")
        # Late alerts may join two previously separate windows. Exactly 60 seconds
        # is a new event; pre-roll overlap alone does not merge unrelated activity.
        neighbors = con.execute(
            "SELECT * FROM motion_events WHERE camera_id=? AND first_at<? AND last_at>? ORDER BY first_at",
            (camera_id, at + QUIET_WINDOW, at - QUIET_WINDOW),
        ).fetchall()
        first = min([at] + [e["first_at"] for e in neighbors])
        last = max([at] + [e["last_at"] for e in neighbors])
        if neighbors:
            eid = neighbors[0]["id"]
            for extra in neighbors[1:]:
                con.execute(
                    "UPDATE motion_signals SET event_id=? WHERE event_id=?",
                    (eid, extra["id"]),
                )
                con.execute("DELETE FROM motion_events WHERE id=?", (extra["id"],))
            con.execute(
                "UPDATE motion_events SET first_at=?,last_at=? WHERE id=?",
                (first, last, eid),
            )
        else:
            eid = con.execute(
                "INSERT INTO motion_events(camera_id,first_at,last_at) VALUES(?,?,?)",
                (camera_id, first, last),
            ).lastrowid
        con.execute(
            "INSERT INTO motion_signals VALUES(?,?,?,?)",
            (camera_id, signal_id, at, eid),
        )
        con.execute("DELETE FROM motion_signals WHERE at<?", (now - 30 * 86400,))
        con.execute("DELETE FROM motion_events WHERE last_at<?", (now - 30 * 86400,))
        return eid


def recording_parts(settings, cid, start, end, allow_gaps=False):
    with connect(settings) as con:
        rows = con.execute(
            "SELECT * FROM recordings WHERE camera_id=? AND status='ready' AND end>? AND start<? ORDER BY start,id LIMIT 65",
            (cid, start, end),
        ).fetchall()
    if len(rows) > 64:
        raise ValueError("too_many_recordings")
    cursor, parts = start, []
    for row in rows:
        if row["end"] <= cursor:
            continue
        if row["start"] > cursor + 0.1:
            if not allow_gaps or not parts:
                raise ValueError("recording_gap")
            parts.append((None, cursor, row["start"]))
        stop = min(end, row["end"])
        parts.append((dict(row), max(cursor, row["start"]), stop))
        cursor = stop
        if cursor >= end - 0.05:
            return parts
    raise ValueError("waiting_for_recordings")


def list_events(settings, cid, start, end, now=None):
    now = time.time() if now is None else now
    with connect(settings) as con:
        rows = con.execute(
            "SELECT * FROM motion_events WHERE camera_id=? AND last_at+?>? AND first_at-?<? ORDER BY first_at DESC LIMIT 200",
            (cid, QUIET_WINDOW, start, PRE_ROLL, end),
        ).fetchall()
    result = []
    for r in rows:
        item = dict(r) | dict(
            start=r["first_at"] - PRE_ROLL, end=r["last_at"] + QUIET_WINDOW
        )
        state = "collecting" if item["end"] > now else "available"
        if state == "available":
            try:
                recording_parts(settings, cid, item["start"], item["end"])
            except ValueError as exc:
                state = str(exc)
                if state == "recording_gap":
                    try:
                        recording_parts(
                            settings, cid, item["start"], item["end"], allow_gaps=True
                        )
                        state = "available_with_gaps"
                    except ValueError:
                        pass
        result.append(item | {"state": state})
    return result
