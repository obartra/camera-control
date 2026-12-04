import json
import subprocess
import time
import pytest
from camera_control.events import recording_parts
from camera_control.exports import Exports
from camera_control.playback import Playback
from camera_control.db import connect
from test_playback import real_archive


def test_stitched_export_crosses_boundary_and_rejects_gaps(settings, real_archive):
    with connect(settings) as con:
        first = con.execute(
            "SELECT start FROM recordings WHERE camera_id='e330' ORDER BY start LIMIT 1"
        ).fetchone()[0]
    with pytest.raises(ValueError, match="recording_gap"):
        recording_parts(settings, "e330", first + 14, first + 26)
    player = Playback(settings, real_archive)
    manager = Exports(settings, player)
    try:
        job = manager.create("e330", first + 5, first + 11)
        for _ in range(300):
            job = manager.get(job["id"])
            if job["state"] in {"ready", "failed"}:
                break
            time.sleep(0.05)
        assert job["state"] == "ready", job
        assert abs(job["seconds"] - 6) < 0.2
        path = manager.path(job["id"])
        result = json.loads(
            subprocess.run(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
                check=True,
                capture_output=True,
            ).stdout
        )
        video = next(s for s in result["streams"] if s["codec_type"] == "video")
        assert (video["width"], video["height"]) == (1280, 720)
        assert any(s["codec_type"] == "audio" for s in result["streams"])
        assert manager.create("e330", first + 5, first + 11)["id"] == job["id"]
        assert set(p.name for p in path.parent.iterdir()) == {"clip.mp4"}
        with pytest.raises(ValueError):
            manager.create("e330", first, first + 1801)
    finally:
        manager.thread.join(timeout=20)
        player.close()


def test_export_marks_internal_gaps_and_keeps_elapsed_time(settings, real_archive):
    with connect(settings) as con:
        start = con.execute(
            "SELECT MIN(start) FROM recordings WHERE camera_id='e330'"
        ).fetchone()[0]
    parts = recording_parts(settings, "e330", start + 14, start + 26, allow_gaps=True)
    assert [(a - start, b - start) for row, a, b in parts if row is None] == [(16, 24)]
    player = Playback(settings, real_archive)
    manager = Exports(settings, player)
    try:
        job = manager.create("e330", start + 14, start + 26)
        manager.thread.join(timeout=20)
        job = manager.get(job["id"])
        assert job["state"] == "ready", job
        assert abs(job["seconds"] - 12) < 0.2
        assert job["gaps"] == [{"start": start + 16, "end": start + 24}]
    finally:
        player.close()
