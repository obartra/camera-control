"""Bounded, on-demand stitched MP4 exports. Never writes to object storage."""

import json
import math
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from .events import recording_parts
from .playback import PlaybackError
from .storage import ObjectChanged

MAX_SECONDS = 1800
MAX_BYTES = 256_000_000


class Exports:
    def __init__(self, settings, playback):
        self.settings, self.playback = settings, playback
        self.root = settings.data_dir / "exports"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.jobs = {}
        self.thread = None
        # A previous process may have stopped mid-export; only derived files live here.
        for path in self.root.iterdir():
            if (
                path.is_dir()
                and len(path.name) == 32
                and all(c in "0123456789abcdef" for c in path.name)
            ):
                shutil.rmtree(path)

    def create(self, cid, start, end):
        if (
            cid not in {c["id"] for c in self.settings.cameras}
            or any(
                isinstance(v, bool)
                or not isinstance(v, (int, float))
                or not math.isfinite(v)
                for v in (start, end)
            )
            or not 0 <= start < end <= time.time()
            or end - start > MAX_SECONDS
        ):
            raise ValueError(
                "choose_an_interval_up_to_30_minutes_in_the_available_archive"
            )
        parts = recording_parts(self.settings, cid, start, end, allow_gaps=True)
        if len(parts) > 32:
            raise ValueError("too_many_recordings")
        with self.lock:
            self.expire()
            for job in self.jobs.values():
                if (job["camera_id"], job["start"], job["end"]) == (
                    cid,
                    start,
                    end,
                ) and job["state"] != "failed":
                    return self.public(job)
            if self.thread and self.thread.is_alive():
                raise ValueError("export_busy_try_again_when_current_export_finishes")
            if len(self.jobs) >= 2:
                oldest = min(self.jobs.values(), key=lambda item: item["created"])
                shutil.rmtree(self.root / oldest["id"], ignore_errors=True)
                del self.jobs[oldest["id"]]
            if shutil.disk_usage(self.root).free < 1_500_000_000:
                raise ValueError("insufficient_export_space")
            job = dict(
                id=secrets.token_hex(16),
                camera_id=cid,
                start=start,
                end=end,
                state="queued",
                progress=0,
                created=time.time(),
                error=None,
                gaps=[{"start": a, "end": b} for row, a, b in parts if row is None],
            )
            self.jobs[job["id"]] = job
            self.thread = threading.Thread(
                target=self.work, args=(job, parts), daemon=True, name="clip-export"
            )
            self.thread.start()
            return self.public(job)

    def public(self, job):
        return {k: v for k, v in job.items() if k != "created"} | {
            "expires_at": job["created"] + 3600
        }

    def expire(self):
        for jid, job in list(self.jobs.items()):
            if (
                job["state"] in {"ready", "failed"}
                and time.time() - job["created"] > 3600
            ):
                shutil.rmtree(self.root / jid, ignore_errors=True)
                del self.jobs[jid]

    def get(self, jid):
        with self.lock:
            self.expire()
            job = self.jobs.get(jid)
            return self.public(job) if job else None

    def path(self, jid):
        with self.lock:
            self.expire()
            job = self.jobs.get(jid)
            return (
                self.root / jid / "clip.mp4"
                if job and job["state"] == "ready"
                else None
            )

    def open(self, jid):
        with self.lock:
            path = self.path(jid)
            return path.open("rb") if path else None

    def run(self, args, folder, deadline):
        process = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            while process.poll() is None:
                if (
                    time.monotonic() > deadline
                    or sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
                    > MAX_BYTES * 3
                ):
                    raise PlaybackError("export_limit_reached")
                time.sleep(0.2)
            if process.returncode:
                raise PlaybackError("export_conversion_failed")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()

    def work(self, job, parts):
        folder = self.root / job["id"]
        folder.mkdir(mode=0o700)
        deadline = time.monotonic() + 1200
        state = {"cancel": threading.Event()}
        try:
            output_parts = []
            for i, (row, start, end) in enumerate(parts):
                # Share the existing preparation budget; never run two FFmpegs
                # together on the small server. Yield between source files.
                with self.playback.processing:
                    job["state"] = "fetching"
                    source = folder / "source.mp4"
                    if row is not None:
                        obj = self.playback.store.head(row["object_key"])
                        if obj.size != row["size"] or obj.etag != row["etag"]:
                            raise ObjectChanged()
                        self.playback._download(obj, source, state, deadline)
                        probe = subprocess.run(
                            [
                                "ffprobe",
                                "-v",
                                "error",
                                "-select_streams",
                                "a:0",
                                "-show_entries",
                                "stream=codec_name",
                                "-of",
                                "json",
                                str(source),
                            ],
                            capture_output=True,
                            timeout=10,
                            check=True,
                        )
                        audio = bool(json.loads(probe.stdout).get("streams"))
                        inputs = ["-ss", str(start - row["start"]), "-i", str(source)]
                    else:
                        audio = False
                        inputs = [
                            "-loop",
                            "1",
                            "-framerate",
                            "20",
                            "-i",
                            str(Path(__file__).parent / "static/recording-gap.png"),
                        ]
                    target = folder / f"part-{i:03}.mp4"
                    job["state"] = "trimming"
                    args = [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-filter_threads",
                        "1",
                        "-filter_complex_threads",
                        "1",
                        "-threads",
                        "1",
                        *inputs,
                        "-f",
                        "lavfi",
                        "-i",
                        "anullsrc=r=48000:cl=stereo",
                        "-t",
                        str(end - start),
                        "-map",
                        "0:v:0",
                        "-map",
                        "0:a:0" if audio else "1:a:0",
                        "-vf",
                        "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=20",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "ultrafast",
                        "-crf",
                        "24",
                        "-maxrate",
                        "1800k",
                        "-bufsize",
                        "3600k",
                        "-threads",
                        "1",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "64k",
                        "-ar",
                        "48000",
                        "-ac",
                        "2",
                        "-movflags",
                        "+faststart",
                        str(target),
                    ]
                    self.run(args, folder, deadline)
                    source.unlink(missing_ok=True)
                    output_parts.append(target)
                    if sum(p.stat().st_size for p in output_parts) > MAX_BYTES:
                        raise PlaybackError("export_too_large")
                    job["progress"] = round(90 * (i + 1) / len(parts))
            with self.playback.processing:
                job["state"] = "stitching"
                listing = folder / "parts.txt"
                listing.write_text("".join(f"file '{p.name}'\n" for p in output_parts))
                self.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-f",
                        "concat",
                        "-safe",
                        "1",
                        "-i",
                        str(listing),
                        "-c",
                        "copy",
                        "-movflags",
                        "+faststart",
                        str(folder / "clip.mp4"),
                    ],
                    folder,
                    deadline,
                )
                probe = subprocess.run(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "json",
                        str(folder / "clip.mp4"),
                    ],
                    capture_output=True,
                    timeout=10,
                    check=True,
                )
                duration = float(json.loads(probe.stdout)["format"]["duration"])
                if abs(duration - (job["end"] - job["start"])) > 1:
                    raise PlaybackError("source_timing_mismatch")
                if (folder / "clip.mp4").stat().st_size > MAX_BYTES:
                    raise PlaybackError("export_too_large")
                for path in output_parts + [listing]:
                    path.unlink()
                job.update(
                    progress=100,
                    seconds=round(duration, 3),
                    bytes=(folder / "clip.mp4").stat().st_size,
                )
                job["state"] = "ready"
        except Exception as exc:
            shutil.rmtree(folder, ignore_errors=True)
            job.update(
                state="failed",
                error=(
                    str(exc)
                    if isinstance(exc, PlaybackError)
                    else "recording_unavailable_or_export_failed"
                ),
            )
