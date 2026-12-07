"""Bounded, read-only archive -> HLS preparation with one serialized worker.

One worker serializes downloads/FFmpeg. Files are private disposable derivatives,
never written back to the archive. A session describes UTC runs, not filenames.
"""

import hashlib
import json
import logging
import math
import os
import secrets
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from .db import connect
from .storage import MissingObject, ObjectChanged, StoreUnavailable

WINDOW = 120
MAX_SOURCE = 256_000_000
MAX_CACHE = 512_000_000
MAX_OUTPUT = 256_000_000
TTL = 600


class PlaybackError(Exception):
    pass


class Cancelled(Exception):
    pass


def assemble(cid, prepared):
    """Join continuous recordings with HLS discontinuities; retain real UTC gaps."""
    runs = []
    for row, key, segments in prepared:
        length = sum(s["duration"] for s in segments)
        if abs(length - (row["end"] - row["start"])) > 0.5:
            raise PlaybackError("recording_duration_mismatch")
        if not runs or abs(runs[-1]["end"] - row["start"]) > 0.05:
            runs.append(
                dict(
                    start=row["start"],
                    end=row["start"],
                    parts=[],
                    segments=[],
                    duration=0,
                )
            )
        run = runs[-1]
        run["parts"].append(
            dict(
                start=row["start"],
                end=row["end"],
                media_start=run["duration"],
                media_end=run["duration"] + length,
            )
        )
        for i, segment in enumerate(segments):
            run["segments"].append(
                dict(
                    **segment,
                    key=key,
                    discontinuity=bool(run["segments"]) and i == 0,
                    utc=row["start"] + sum(s["duration"] for s in segments[:i]),
                )
            )
        run["duration"] += length
        run["end"] = row["end"]
    for i, run in enumerate(runs):
        run["name"] = f"{cid}-{i}.m3u8"
    return runs


def playlist(run):
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        f"#EXT-X-TARGETDURATION:{math.ceil(max(s['duration'] for s in run['segments']))}",
        "#EXT-X-MEDIA-SEQUENCE:0",
    ]
    for s in run["segments"]:
        if s["discontinuity"]:
            lines.append("#EXT-X-DISCONTINUITY")
        stamp = (
            datetime.fromtimestamp(s["utc"], timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        lines.extend(
            [
                f"#EXT-X-PROGRAM-DATE-TIME:{stamp}",
                f"#EXTINF:{s['duration']:.6f},",
                f"assets/{s['key']}/{s['name']}",
            ]
        )
    return "\n".join(lines + ["#EXT-X-ENDLIST", ""])


class Playback:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store
        self.root = settings.data_dir / "playback-cache"
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.processing = threading.Lock()
        self.sessions = {}
        self.worker = None
        self.closed = False

    def create(self, camera_ids, start, replace=True, quality="original", client="legacy", seconds=WINDOW):
        allowed = {c["id"] for c in self.settings.cameras}
        if (
            not isinstance(camera_ids, list)
            or not 1 <= len(camera_ids) <= 12
            or any(not isinstance(c, str) or c not in allowed for c in camera_ids)
            or len(set(camera_ids)) != len(camera_ids)
            or isinstance(start, bool)
            or not isinstance(start, (int, float))
            or not math.isfinite(start)
            or not 0 <= start <= time.time()
            or not isinstance(replace, bool)
            or not isinstance(quality, str)
            or quality not in {"original", "economy"}
            or not isinstance(client, str)
            or not 1 <= len(client) <= 80
            or not all(c.isascii() and (c.isalnum() or c in "-_") for c in client)
            or type(seconds) is not int or not 3 <= seconds <= WINDOW
        ):
            raise ValueError("invalid_playback_window")
        if not shutil.which("ffmpeg"):
            raise PlaybackError("ffmpeg_not_installed")
        with self.lock:
            self._expire()
            if replace:
                for sid, session in list(self.sessions.items()):
                    if session["client"] == client:
                        session["cancel"].set()
                        del self.sessions[sid]
            # Two windows per tab, two tabs maximum. Work still runs serially
            # under the same memory/cache limits; another tab cannot cancel us.
            clients = {s["client"] for s in self.sessions.values()}
            if (
                len(self.sessions) >= 4
                or sum(s["client"] == client for s in self.sessions.values()) >= 2
                or (client not in clients and len(clients) >= 2)
            ):
                raise PlaybackError("playback_busy")
            sid = secrets.token_hex(16)
            session = dict(
                id=sid,
                start=start,
                end=min(start + min(seconds,30 if len(camera_ids) > 2 else WINDOW), time.time()),
                cameras=camera_ids,
                quality=quality,
                client=client,
                progress={"stage": "queued"},
                state="preparing",
                error=None,
                created=time.monotonic(),
                cancel=threading.Event(),
                keys=set(),
                runs={},
            )
            self.sessions[sid] = session
            if not self.worker or not self.worker.is_alive():
                self.worker = threading.Thread(
                    target=self._work, daemon=True, name="playback"
                )
                self.worker.start()
            return self._public(session)

    def _expire(self):
        for sid, s in list(self.sessions.items()):
            if time.monotonic() - s["created"] > TTL:
                s["cancel"].set()
                del self.sessions[sid]

    def _public(self, s):
        return {k: s[k] for k in ("id", "start", "end", "state", "error", "progress")} | {
            "cameras": {
                cid: [
                    {k: r[k] for k in ("start", "end", "parts")}
                    | {"url": f"/api/playback/{s['id']}/{r['name']}"}
                    for r in runs
                ]
                for cid, runs in s["runs"].items()
            }
        }

    def get(self, sid):
        with self.lock:
            self._expire()
            s = self.sessions.get(sid)
            return self._public(s) if s else None

    def cancel(self, sid):
        with self.lock:
            s = self.sessions.pop(sid, None)
            if s:
                s["cancel"].set()

    def close(self):
        with self.lock:
            self.closed = True
            for s in self.sessions.values():
                s["cancel"].set()
        if self.worker:
            self.worker.join(timeout=25)

    def manifest(self, sid, name):
        with self.lock:
            self._expire()
            s = self.sessions.get(sid)
            if not s or s["state"] != "ready":
                return None
            for runs in s["runs"].values():
                for run in runs:
                    if run["name"] == name:
                        return playlist(run)

    def asset(self, sid, key, name):
        with self.lock:
            self._expire()
            s = self.sessions.get(sid)
            if not s or s["state"] != "ready" or key not in s["keys"]:
                return None
            names = {
                seg["name"]
                for runs in s["runs"].values()
                for run in runs
                for seg in run["segments"]
                if seg["key"] == key
            }
            if name not in names:
                return None
            path = self.root / key / name
            # Open while pinned. POSIX open handles survive later eviction.
            return path.open("rb") if path.is_file() else None

    def _check(self, s, deadline):
        if self.closed or s["cancel"].is_set():
            raise Cancelled()
        if time.monotonic() > deadline:
            raise PlaybackError("preparation_timed_out")

    def _work(self):
        while True:
            with self.lock:
                pending = next(
                    (s for s in self.sessions.values() if s["state"] == "preparing"),
                    None,
                )
                if not pending or self.closed:
                    self.worker = None
                    return
                pending["state"] = "processing"
            try:
                with self.processing:
                    result = self._prepare(pending)
                with self.lock:
                    pending["runs"] = result
                    pending["state"] = "ready"
            except Cancelled:
                pass
            except Exception as exc:
                errors = {
                    MissingObject: "recording_expired",
                    ObjectChanged: "recording_changed",
                    StoreUnavailable: "storage_unavailable",
                }
                with self.lock:
                    pending["error"] = (
                        str(exc)
                        if isinstance(exc, PlaybackError)
                        else errors.get(type(exc), "preparation_failed")
                    )
                    pending["state"] = "failed"
                logging.getLogger(__name__).warning(
                    "Playback preparation failed: %s (%s, %d cameras)",
                    pending["error"], pending["quality"], len(pending["cameras"]),
                )

    def _prepare(self, s):
        result = {}
        deadline = time.monotonic() + (300 if len(s["cameras"]) > 2 else 120)
        for cid in s["cameras"]:
            with connect(self.settings) as con:
                rows = con.execute(
                    "SELECT * FROM recordings WHERE camera_id=? AND status='ready' AND end>? AND start<? ORDER BY start,id LIMIT 33",
                    (cid, s["start"], s["end"]),
                ).fetchall()
            if len(rows) > 32:
                raise PlaybackError("too_many_recordings")
            prepared = []
            for row in rows:
                self._check(s, deadline)
                row = dict(row)
                key, segments, row = self._convert(row, s, deadline)
                prepared.append((row, key, segments))
            result[cid] = assemble(cid, prepared)
        return result

    def _prune(self, reserve):
        with self.lock:
            pinned = set().union(*(s["keys"] for s in self.sessions.values()))
            dirs = [
                p
                for p in self.root.iterdir()
                if p.is_dir() and not p.name.startswith("work-")
            ]
            sizes = {
                p: sum(f.stat().st_size for f in p.iterdir() if f.is_file())
                for p in dirs
            }
            total = sum(sizes.values())
            for p in sorted(dirs, key=lambda p: p.stat().st_mtime):
                if total + reserve <= MAX_CACHE:
                    break
                if p.name not in pinned:
                    shutil.rmtree(p)
                    total -= sizes[p]
            if total + reserve > MAX_CACHE:
                raise PlaybackError("playback_cache_full")
        if shutil.disk_usage(self.root).free < MAX_SOURCE + MAX_OUTPUT + 512_000_000:
            raise PlaybackError("insufficient_playback_disk_space")

    def _download(self, obj, source, s, deadline):
        """At most four ETag-guarded ranges, each with a 64 KiB memory buffer.

        Separate file handles write disjoint ranges. FFmpeg never sees a partial
        file; any failed/truncated range aborts preparation and closes all reads.
        """
        if not 0 < obj.size <= MAX_SOURCE:
            raise PlaybackError("recording_exceeds_playback_limit")
        self._check(s, deadline)
        workers = 4 if obj.size >= 8_000_000 else 1
        width = math.ceil(obj.size / workers)
        stopped, progress_lock = threading.Event(), threading.Lock()
        completed = 0
        s["progress"] = {"stage": "downloading", "percent": 0}
        with source.open("wb") as f:
            f.truncate(obj.size)

        def part(start, end):
            nonlocal completed
            self._check(s, deadline)
            if stopped.is_set():
                raise Cancelled()
            stream = self.store.read(obj.key, start, end, obj.etag)
            try:
                with source.open("r+b") as f:
                    f.seek(start)
                    remaining = end - start + 1
                    while remaining:
                        self._check(s, deadline)
                        if stopped.is_set():
                            raise Cancelled()
                        chunk = stream.read(min(65536, remaining))
                        if not chunk or len(chunk) > remaining:
                            raise PlaybackError("incomplete_recording_read")
                        f.write(chunk)
                        remaining -= len(chunk)
                        with progress_lock:
                            completed += len(chunk)
                            s["progress"] = {"stage": "downloading", "percent": int(100 * completed / obj.size)}
            finally:
                stream.close()

        if workers == 1:
            part(0, obj.size - 1)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(part, start, min(obj.size - 1, start + width - 1))
                           for start in range(0, obj.size, width)]
                try:
                    for future in as_completed(futures):
                        future.result()
                finally:
                    stopped.set()
        self._check(s, deadline)

    def _convert(self, row, s, deadline):
        # Repackage H.264; normalize other video codecs only for the requested window.
        copy = row["codec"] == "avc1" and s["quality"] == "original"
        economy = s["quality"] == "economy"
        if economy and row["duration"] > 600:
            raise PlaybackError("recording_too_long_for_economy_mode")
        offset = 0 if copy or economy else max(0, s["start"] - row["start"])
        length = (
            row["duration"]
            if copy or economy
            else min(row["end"], s["end"]) - row["start"] - offset
        )
        compact = len(s["cameras"]) > 2
        if compact and not copy:
            offset = max(0, s["start"] - row["start"])
            length = min(row["end"], s["end"]) - row["start"] - offset
        identity = json.dumps(
            [
                6,
                row["object_key"],
                row["etag"],
                row["size"],
                offset,
                length,
                s["quality"],
                [s["start"], s["end"]] if compact else None,
            ]
        )
        key = hashlib.sha256(identity.encode()).hexdigest()
        target = self.root / key
        obj = self.store.head(row["object_key"])
        if obj.etag != row["etag"] or obj.size != row["size"]:
            raise ObjectChanged()
        if obj.size > MAX_SOURCE:
            raise PlaybackError("recording_exceeds_playback_limit")
        adjusted = row | {
            "start": row["start"] + offset,
            "end": row["start"] + offset + length,
        }
        with self.lock:
            s["keys"].add(key)
        cached = target / "segments.json"
        if cached.exists():
            os.utime(target, None)
            payload = json.loads(cached.read_text())
            return key, payload["segments"], row | payload["bounds"]
        self._prune(
            min(
                MAX_OUTPUT,
                int(obj.size * 1.4 * (min(1, 45 / row["duration"]) if compact else 1))
                + 4_000_000,
            )
        )
        work = self.root / f"work-{s['id']}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(mode=0o700)
        source = work / "source.mp4"
        output = work / "output"
        output.mkdir(mode=0o700)
        try:
            self._download(obj, source, s, deadline)
            args = [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-threads",
                "1",
                "-protocol_whitelist",
                "file,crypto,data",
                "-ss",
                str(offset),
                "-i",
                str(source.resolve()),
                "-t",
                str(length),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-sn",
                "-dn",
            ]
            args += (
                ["-c:v", "copy"]
                if copy
                else [
                    "-c:v",
                    "libx264",
                    "-threads",
                    "1",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "28" if economy else "24",
                    "-vf",
                    "scale=w=-2:h='min(480,ih)',fps=12"
                    if economy
                    else "scale=w='min(1280,iw)':h=-2",
                    "-pix_fmt",
                    "yuv420p",
                    "-force_key_frames",
                    "expr:gte(t,n_forced*4)",
                ]
            )
            if economy:
                args += ["-maxrate", "700k", "-bufsize", "1400k"]
            args += [
                "-c:a",
                "aac",
                "-b:a",
                "64k" if economy else "96k",
                "-threads",
                "1",
                "-f",
                "hls",
                "-hls_time",
                "4",
                "-hls_list_size",
                "0",
                "-hls_playlist_type",
                "vod",
                "-hls_segment_filename",
                str((output / "segment-%05d.ts").resolve()),
                str((output / "index.m3u8").resolve()),
            ]
            # No shell or remote input URLs; errors are never exposed to the client.
            s["progress"] = {"stage": "remuxing" if copy else "converting"}
            process = subprocess.Popen(
                args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            try:
                while process.poll() is None:
                    self._check(s, deadline)
                    if sum(p.stat().st_size for p in output.iterdir()) > MAX_OUTPUT:
                        raise PlaybackError("converted_recording_too_large")
                    s["cancel"].wait(0.1)
                if process.returncode:
                    raise PlaybackError("recording_could_not_be_converted")
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
            self._check(s, deadline)
            if sum(p.stat().st_size for p in output.iterdir()) > MAX_OUTPUT:
                raise PlaybackError("converted_recording_too_large")
            segments, seconds = [], None
            for line in (output / "index.m3u8").read_text().splitlines():
                if line.startswith("#EXTINF:"):
                    seconds = float(line.split(":")[1].split(",")[0])
                elif line and not line.startswith("#"):
                    if (
                        not line.startswith("segment-")
                        or Path(line).name != line
                        or not seconds
                        or seconds <= 0
                    ):
                        raise PlaybackError("invalid_generated_stream")
                    segments.append({"name": line, "duration": seconds})
                    seconds = None
            if not segments:
                raise PlaybackError("empty_generated_stream")
            # Some camera MP4s declare a slightly longer track than their
            # remuxed packets (observed below one second). Use emitted media
            # duration for the UTC end instead of rejecting an otherwise valid
            # clip or pretending the missing tail contains video. Larger
            # discrepancies still fail the assembly validation.
            emitted = sum(segment["duration"] for segment in segments)
            if abs(emitted - (adjusted["end"] - adjusted["start"])) <= 1:
                adjusted["end"] = adjusted["start"] + emitted
            if compact and copy:
                elapsed, retained, first = row["start"], [], None
                for segment in segments:
                    end = elapsed + segment["duration"]
                    if end > s["start"] and elapsed < s["end"]:
                        if first is None:
                            first = elapsed
                        retained.append(segment)
                    else:
                        (output / segment["name"]).unlink()
                    elapsed = end
                if not retained:
                    raise PlaybackError("empty_generated_stream")
                segments = retained
                adjusted = row | {
                    "start": first,
                    "end": first + sum(v["duration"] for v in retained),
                }
            (output / "segments.json").write_text(
                json.dumps(
                    {
                        "segments": segments,
                        "bounds": {k: adjusted[k] for k in ("start", "end")},
                    }
                )
            )
            self._prune(sum(p.stat().st_size for p in output.iterdir()))
            output.rename(target)
            return key, segments, adjusted
        finally:
            shutil.rmtree(work, ignore_errors=True)
