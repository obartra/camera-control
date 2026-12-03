import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from camera_control import auth
from camera_control.indexer import run_index
from camera_control.playback import Playback, PlaybackError, assemble, playlist
from camera_control.web import create_app

ORIGIN = "http://127.0.0.1:8091"


@pytest.mark.parametrize("failure", [None, "truncated", "changed", "cancelled"])
def test_parallel_source_download_is_bounded_exact_and_fail_closed(tmp_path, failure):
    import io
    import threading
    from camera_control.storage import Object, ObjectChanged
    from camera_control.playback import Cancelled

    payload = bytes(range(251)) * 32000
    obj = Object("camera/e330/sample.mp4", len(payload), "immutable-etag", 0)
    barrier = threading.Barrier(4, timeout=5)
    streams, ranges = [], []
    session = {"cancel": threading.Event()}

    class Reader(io.BytesIO):
        def read(self, size=-1):
            assert 0 < size <= 65536
            return super().read(size)

    class Store:
        def read(self, key, start, end, etag):
            assert key == obj.key and etag == obj.etag
            ranges.append((start, end))
            barrier.wait()
            if start == 0:
                if failure == "changed":
                    raise ObjectChanged()
                if failure == "cancelled":
                    session["cancel"].set()
            stream = Reader(payload[start:end + 1 - (1 if failure == "truncated" and start == 0 else 0)])
            streams.append(stream)
            return stream

    manager = object.__new__(Playback)
    manager.store, manager.closed = Store(), False
    source = tmp_path / "download.mp4"
    if failure:
        error = {"changed": ObjectChanged, "truncated": PlaybackError, "cancelled": Cancelled}[failure]
        with pytest.raises(error):
            manager._download(obj, source, session, time.monotonic() + 10)
    else:
        manager._download(obj, source, session, time.monotonic() + 10)
        assert source.read_bytes() == payload
        assert session["progress"] == {"stage": "downloading", "percent": 100}
    assert len(ranges) == 4
    assert all(stream.closed for stream in streams)
    ordered = sorted(ranges)
    assert ordered[0][0] == 0 and ordered[-1][1] == obj.size - 1
    assert all(a[1] + 1 == b[0] for a, b in zip(ordered, ordered[1:]))


def wait(manager, sid):
    for _ in range(300):
        result = manager.get(sid)
        if result["state"] in ("ready", "failed"):
            return result
        time.sleep(0.05)
    raise AssertionError("Preparation did not finish")


def test_playlist_keeps_gaps_discontinuities_and_clock_mapping():
    rows = [
        (
            {"start": a, "end": a + 8},
            str(a),
            [{"name": "segment-00000.ts", "duration": 8}],
        )
        for a in (100, 108, 124)
    ]
    runs = assemble("one", rows)
    assert [(r["start"], r["end"]) for r in runs] == [(100, 116), (124, 132)]
    assert runs[0]["parts"][1]["media_start"] == 8
    text = playlist(runs[0])
    assert text.count("#EXT-X-DISCONTINUITY\n") == 1
    assert "#EXT-X-PROGRAM-DATE-TIME:1970-01-01T00:01:48.000Z" in text
    assert "#EXT-X-TARGETDURATION:8" in text and text.endswith("#EXT-X-ENDLIST\n")
    with pytest.raises(PlaybackError, match="duration_mismatch"):
        assemble("one", [({"start": 0, "end": 10}, "x", rows[0][2])])


@pytest.fixture
def real_archive(settings, archive, tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg integration requires ffmpeg")
    store, add = archive
    sample = tmp_path / "generated.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x90:rate=12",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100",
            "-t",
            "8",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-g",
            "48",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(sample),
        ],
        check=True,
    )
    payload = sample.read_bytes()
    for cid, offsets in [("e330", [0, 8, 24]), ("entry", [4, 12, 20])]:
        for offset in offsets:
            add(f"camera/{cid}/Room_00_202612031000{offset:02d}.mp4", payload=payload)
    run_index(settings, store, 1796324400)
    return store


def test_real_remux_stitches_authenticated_streams_and_reuses_cache(
    settings, real_archive
):
    auth.set_password(settings, "viewer", "correct-demo-password")
    app = create_app(settings, real_archive)
    client = app.test_client()
    manager = app.extensions["playback"]

    def call(path, method="GET", **kw):
        return client.open(path, method=method, base_url=ORIGIN, **kw)

    try:
        assert (
            call(
                "/api/playback", "POST", json={}, headers={"Origin": ORIGIN}
            ).status_code
            == 401
        )
        call(
            "/api/auth/login",
            "POST",
            json={"username": "viewer", "password": "correct-demo-password"},
            headers={"Origin": ORIGIN},
        )
        assert call("/api/playback", "POST", json={}).status_code == 403
        assert (
            call(
                "/api/playback",
                "POST",
                json={"cameras": ["e330"], "start": float("nan")},
                headers={"Origin": ORIGIN},
            ).status_code
            == 400
        )
        response = call(
            "/api/playback",
            "POST",
            json={"cameras": ["e330", "entry"], "start": 1796310000},
            headers={"Origin": ORIGIN},
        )
        assert response.status_code == 202
        result = wait(manager, response.json["id"])
        assert result["state"] == "ready", result
        runs = result["cameras"]["e330"]
        assert len(runs) == 2 and len(runs[0]["parts"]) == 2
        manifest = call(runs[0]["url"])
        assert manifest.status_code == 200
        assert b"#EXT-X-DISCONTINUITY" in manifest.data
        segment = next(
            line for line in manifest.text.splitlines() if line.startswith("assets/")
        )
        path = runs[0]["url"].rsplit("/", 1)[0] + "/" + segment
        asset = call(path)
        assert asset.status_code == 200 and asset.data[0] == 0x47
        assert call(path.replace("segment-00000.ts", "source.mp4")).status_code == 410
        # Cached conversion is reused, but the source identity is revalidated.
        reads = real_archive.read
        real_archive.read = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("Cache miss")
        )
        second = manager.create(["e330"], 1796310004)
        assert wait(manager, second["id"])["state"] == "ready"
        assert manager.get(result["id"]) is None
        assert call(path).status_code == 410
        real_archive.read = reads
        source = real_archive.path("camera/e330/Room_00_20261203100000.mp4")
        source.unlink()
        third = manager.create(["e330"], 1796310004)
        assert wait(manager, third["id"])["error"] == "recording_expired"
        call("/api/auth/logout", "POST", headers={"Origin": ORIGIN})
        assert call(runs[0]["url"]).status_code == 401
        assert call(path).status_code == 401
    finally:
        manager.close()


def test_reject_limits_and_cancel(settings, archive, monkeypatch):
    store, add = archive
    manager = Playback(settings, store)
    monkeypatch.setattr("camera_control.playback.shutil.which", lambda name: "/ffmpeg")
    try:
        for cameras, start in [
            (["unknown"], 1),
            (["e330"] * 3, 1),
            (["e330", "e330"], 1),
            (["e330"], True),
            (["e330"], float("inf")),
        ]:
            with pytest.raises(ValueError):
                manager.create(cameras, start)
        first = manager.create(["e330"], 1)
        wait(manager, first["id"])
        second = manager.create(["entry"], 1, False)
        with pytest.raises(PlaybackError, match="busy"):
            manager.create(["entry"], 1, False)
        manager.cancel(first["id"])
        assert manager.get(first["id"]) is None
        assert manager.asset(second["id"], "../", "outside") is None
        manager.sessions[second["id"]]["created"] -= 601
        assert manager.get(second["id"]) is None
    finally:
        manager.close()


def test_cache_budget_evicts_only_unpinned(settings, archive, monkeypatch):
    manager = Playback(settings, archive[0])
    monkeypatch.setattr("camera_control.playback.MAX_CACHE", 100)
    for name in ["old", "pinned"]:
        directory = manager.root / name
        directory.mkdir()
        (directory / "part.ts").write_bytes(b"x" * 40)
    manager.sessions["test"] = {"keys": {"pinned"}}
    manager._prune(50)
    assert not (manager.root / "old").exists()
    assert (manager.root / "pinned").exists()
    with pytest.raises(PlaybackError, match="cache_full"):
        manager._prune(80)


def test_other_tabs_cannot_cancel_playback_and_global_work_stays_bounded(settings, archive):
    manager = Playback(settings, archive[0])
    try:
        one = manager.create(["e330"], 1, client="tab-one")
        wait(manager, one["id"])
        two = manager.create(["e330"], 1, client="tab-two")
        wait(manager, two["id"])
        assert manager.get(one["id"])["state"] == "ready"
        with pytest.raises(PlaybackError, match="busy"):
            manager.create(["e330"], 4, client="tab-three")
        replacement = manager.create(["e330"], 2, client="tab-two")
        wait(manager, replacement["id"])
        assert manager.get(two["id"]) is None
        assert manager.get(one["id"])["state"] == "ready"
        manager.create(["e330"], 3, replace=False, client="tab-one")
        manager.create(["e330"], 3, replace=False, client="tab-two")
        with pytest.raises(PlaybackError, match="busy"):
            manager.create(["e330"], 4, client="tab-three")
        assert manager.get(one["id"]) is not None
        for invalid in [None, "", "a" * 81, {"client": "x"}, "bad value"]:
            with pytest.raises(ValueError):
                manager.create(["e330"], 1, client=invalid)
    finally:
        manager.close()


def test_economy_transcode_is_cached_and_has_bounded_resolution(settings, real_archive):
    manager = Playback(settings, real_archive)
    try:
        result = wait(
            manager, manager.create(["e330"], 1796310000, quality="economy")["id"]
        )
        assert result["state"] == "ready", result
        session = manager.sessions[result["id"]]
        segment = session["runs"]["e330"][0]["segments"][0]
        path = manager.root / segment["key"] / segment["name"]
        metadata = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=codec_name,height,avg_frame_rate",
                    "-of",
                    "json",
                    str(path),
                ]
            )
        )
        stream = metadata["streams"][0]
        assert stream["codec_name"] == "h264" and stream["height"] <= 480
        assert stream["avg_frame_rate"] == "12/1"
        real_archive.read = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("Should reuse converted source")
        )
        cached = wait(
            manager, manager.create(["e330"], 1796310004, quality="economy")["id"]
        )
        assert cached["state"] == "ready"
    finally:
        manager.close()


def test_fragmented_camera_file_duration_and_remux(settings, archive, tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg required")
    store, add = archive
    sample = tmp_path / "fragmented.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=20",
            "-t",
            "10",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-g",
            "40",
            "-movflags",
            "+frag_keyframe+empty_moov+default_base_moof",
            str(sample),
        ],
        check=True,
    )
    obj = add(payload=sample.read_bytes())
    from camera_control.media import probe_mp4

    duration, codec = probe_mp4(store, obj)
    assert duration == pytest.approx(10) and codec == "avc1"
    run_index(settings, store, 1796324400)
    manager = Playback(settings, store)
    try:
        result = wait(manager, manager.create(["e330"], 1796310000)["id"])
        assert result["state"] == "ready", result
        assert result["cameras"]["e330"][0]["end"] - result["cameras"]["e330"][0][
            "start"
        ] == pytest.approx(10)
    finally:
        manager.close()


def test_twelve_camera_windows_trim_cache_and_keep_non_keyframe_seeks(
    settings, archive, tmp_path
):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg required")
    store, add = archive
    settings.cameras.extend(
        [
            settings.cameras[0] | {"id": f"demo{i}", "prefix": f"camera/demo{i}/"}
            for i in range(3, 13)
        ]
    )
    store.prefixes = tuple(c["prefix"] for c in settings.cameras)
    sample = tmp_path / "long-generated.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x90:rate=12",
            "-t",
            "80",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-g",
            "48",
            "-pix_fmt",
            "yuv420p",
            str(sample),
        ],
        check=True,
    )
    ids = [c["id"] for c in settings.cameras]
    for cid in ids:
        add(f"camera/{cid}/Sample_00_20261203100000.mp4", payload=sample.read_bytes())
    run_index(settings, store, 1796324400)
    manager = Playback(settings, store)
    try:
        with pytest.raises(ValueError):
            manager.create(ids + ["extra"], 1796310003)
        first = wait(manager, manager.create(ids, 1796310003)["id"])
        assert first["state"] == "ready", first
        assert first["end"] - first["start"] == 30
        assert len(first["cameras"]) == 12
        for runs in first["cameras"].values():
            assert len(runs) == 1
            assert runs[0]["start"] == 1796310000
            assert runs[0]["end"] == 1796310036
            assert runs[0]["parts"][0]["media_start"] == 0
        second = wait(manager, manager.create(ids, first["end"], replace=False)["id"])
        assert second["state"] == "ready", second
        for runs in second["cameras"].values():
            assert runs[0]["start"] == 1796310032
            assert 1796310063 <= runs[0]["end"] <= 1796310067
        # Each session caches only overlapping keyframe-aligned segments, not 80 seconds per camera.
        for directory in manager.root.iterdir():
            assert len(list(directory.glob("*.ts"))) <= 9
        store.read = lambda *a, **k: (_ for _ in ()).throw(AssertionError("Cache miss"))
        cached = wait(manager, manager.create(ids, 1796310033)["id"])
        assert cached["state"] == "ready"
    finally:
        manager.close()


def test_small_camera_duration_overstatement_uses_actual_media_end(settings, real_archive):
    from camera_control.db import connect

    with connect(settings) as con:
        con.execute("UPDATE recordings SET end=end+0.67, duration=duration+0.67")
    manager = Playback(settings, real_archive)
    try:
        result = wait(manager, manager.create(["e330"], 1796310000)["id"])
        assert result["state"] == "ready", result
        first = result["cameras"]["e330"][0]["parts"][0]
        # The 0.67s overstatement must not become invented video coverage.
        assert first["end"] - first["start"] == pytest.approx(8, abs=0.1)
    finally:
        manager.close()
