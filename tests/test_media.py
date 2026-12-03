from datetime import datetime
import pytest
from camera_control.media import (
    probe_mp4,
    ProbeError,
    ProbeLimit,
    recording_start,
    day_bounds,
    timeline,
)
from conftest import mp4, box


def utc(s):
    return datetime.fromisoformat(s).timestamp()


@pytest.mark.parametrize("tail", [False, True])
def test_mp4_headers_and_tail_moov(archive, tail):
    store, add = archive
    assert probe_mp4(store, add(payload=mp4(8, tail))) == (8, "avc1")


def test_probe_skips_large_media_payload(archive):
    store, add = archive
    assert probe_mp4(
        store, add(payload=mp4() + box(b"mdat", b"x" * 1_000_000)), budget=512
    ) == (8, "avc1")


def test_corrupt_and_probe_limit(archive):
    store, add = archive
    with pytest.raises(ProbeError):
        probe_mp4(store, add(payload=b"corrupt"))
    with pytest.raises(ProbeLimit):
        probe_mp4(store, add(), budget=10)


def test_actual_reolink_filename():
    ts, note = recording_start(
        "camera/e330/2026/12/03/Living Room_00_20261203102502.mp4",
        "America/New_York",
        utc("2026-12-03T15:30:00+00:00"),
        250,
    )
    assert ts == utc("2026-12-03T15:25:02+00:00") and note is None


def test_dst_days_and_ambiguous_fold():
    a, b = day_bounds("2026-03-08", "America/New_York")
    assert b - a == 23 * 3600
    a, b = day_bounds("2026-11-01", "America/New_York")
    assert b - a == 25 * 3600
    for hour in (5, 6):
        ts, note = recording_start(
            "Room_00_20261101013000.mp4",
            "America/New_York",
            utc(f"2026-11-01T0{hour}:31:00+00:00"),
            8,
        )
        assert ts == utc(f"2026-11-01T0{hour}:30:00+00:00") and "inferred" in note
    with pytest.raises(ValueError, match="Ambiguous"):
        recording_start(
            "Room_00_20261101013000.mp4",
            "America/New_York",
            utc("2026-11-02T06:00:00+00:00"),
            8,
        )
    with pytest.raises(ValueError, match="nonexistent"):
        recording_start(
            "Room_00_20260308023000.mp4",
            "America/New_York",
            utc("2026-03-08T08:00:00+00:00"),
            8,
        )


def test_coverage_merges_overlaps_and_ignores_future():
    rows = [
        dict(
            id=i,
            start=a,
            end=b,
            duration=b - a,
            size=100,
            codec="avc1",
            timestamp_note=None,
        )
        for i, (a, b) in enumerate([(10, 20), (18, 30), (40, 60)])
    ]
    r = timeline(rows, 0, 100, 50)
    assert r["covered_seconds"] == 30 and r["gaps"] == [
        {"start": 0, "end": 10},
        {"start": 30, "end": 40},
    ]
    assert timeline([], 0, 100, -1)["gaps"] == []
