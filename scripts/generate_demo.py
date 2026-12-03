#!/usr/bin/env python3
"""Generate synthetic video only. Never reads or writes cloud storage."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from camera_control.auth import set_password
from camera_control.config import Settings
from camera_control.db import initialize
from camera_control.indexer import run_index
from camera_control.storage import LocalStore


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--date", default=date.today().isoformat())
    p.add_argument("--directory", default="var")
    p.add_argument("--cameras", type=int, default=2, choices=range(1, 13))
    args = p.parse_args()
    if os.environ.get("STORAGE_BACKEND", "local") != "local":
        p.error("Demo generation requires local storage")
    if not shutil.which("ffmpeg"):
        p.error("Install FFmpeg to generate the sample footage")
    root = Path(args.directory)
    if (root / "archive.sqlite3").exists():
        p.error("Choose a fresh demo directory to avoid replacing existing data")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    cameras = json.loads(Path("config/cameras.example.json").read_text())
    cameras = cameras[: args.cameras]
    for n in range(3, args.cameras + 1):
        cid = f"demo{n:02d}"
        cameras.append(
            cameras[0]
            | {"id": cid, "name": f"Sample camera {n:02d}", "prefix": f"camera/{cid}/"}
        )
    registry = root / "cameras.json"
    registry.write_text(json.dumps(cameras, indent=2))
    settings = Settings(data_dir=root, cameras=cameras).validate()
    initialize(settings)
    # Camera-like diagram with moving test pattern: deliberately recognizable as synthetic.
    for n, camera in enumerate(cameras):
        base = datetime.combine(
            date.fromisoformat(args.date), time(10, 0), ZoneInfo(camera["timezone"])
        )
        offsets = (0, 8, 16, 48, 56, 180) if n == 0 else (4, 12, 20, 56, 64, 180)
        for i, offset in enumerate(offsets):
            start = base + timedelta(seconds=offset)
            name = f"Sample_{camera['id']}_00_{start:%Y%m%d%H%M%S}.mp4"
            target = (
                root / "objects" / camera["prefix"] / start.strftime("%Y/%m/%d") / name
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            # Synthetic room diagram requires no image dependencies.
            filters = (
                "drawbox=x=0:y=250:w=640:h=110:color=0x4a5750:t=fill,"
                "drawbox=x=30:y=35:w=170:h=125:color=0x8baba0:t=fill,"
                "drawbox=x=35:y=40:w=160:h=115:color=0x698d82:t=fill,"
                "drawbox=x=110:y=40:w=4:h=115:color=0xbacbc0:t=fill,"
                "drawbox=x=35:y=95:w=160:h=4:color=0xbacbc0:t=fill,"
                "drawbox=x=470:y=50:w=120:h=235:color=0x22342c:t=fill,"
                "drawbox=x=478:y=58:w=104:h=227:color=0x6b7767:t=fill,"
                "drawbox=x=550:y=165:w=8:h=8:color=0xc9cfaa:t=fill,"
                "drawbox=x=160:y=205:w=245:h=78:color=0x8fa497:t=fill,"
                "drawbox=x=155:y=245:w=255:h=50:color=0x82998b:t=fill,"
                "drawbox=x=178:y=293:w=12:h=18:color=0x21372a:t=fill,"
                "drawbox=x=376:y=293:w=12:h=18:color=0x21372a:t=fill"
            )
            # drawtext may be absent in a minimal FFmpeg build; testsrc inset supplies motion.
            command = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c=0x354b3f:s=640x360:r=12:d=8, {filters}",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=100x56:r=12:d=8",
                "-filter_complex",
                "[0:v][1:v]overlay=280:130:shortest=1[v]",
                "-map",
                "[v]",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "25",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-threads",
                "1",
                str(target),
            ]
            subprocess.run(command, check=True, timeout=60)
            uploaded = start.timestamp() + 8 + 2
            os.utime(target, (uploaded, uploaded))
        corrupt = root / "objects" / camera["prefix"] / "Sample_00_20260101000000.mp4"
        corrupt.write_bytes(b"invalid sample")
        partial = root / "objects" / camera["prefix"] / "sample.mp4.part"
        partial.write_bytes(b"unfinished sample")
    set_password(settings, "demo", "demo-camera-viewer")
    run_index(
        settings,
        LocalStore(settings),
        now=max(datetime.now().timestamp(), base.timestamp() + 3600),
    )
    print(f"Generated local sample archive in {root}. Login: demo / demo-camera-viewer")
    print(f"Run: DATA_DIR={root} CAMERAS_FILE={registry} camera-control serve")


if __name__ == "__main__":
    main()
