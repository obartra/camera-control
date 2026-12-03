# Camera Control

A private recording archive for cameras that upload MP4 clips over FTP/FTPS. Browse by camera and day, scrub a zoomable timeline, play adjacent clips, see recording gaps, and download originals.

The application reads a camera-only Backblaze B2 bucket. Your FTP service continues recording independently. **This version never uploads, deletes, rewrites, or re-encodes cloud objects.** The existing shared-capacity retention process remains authoritative.

## Run the local demo

Requires Python 3.12+ and FFmpeg with libx264. No cloud account or camera is needed.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.lock
pip install -e '.[test]'
python scripts/generate_demo.py
camera-control serve
```

Open http://127.0.0.1:8091 and sign in with **demo / demo-camera-viewer**. The demo contains generated footage for two cameras, adjacent clips, gaps, and intentionally invalid/incomplete files. It is labeled as a demo at both desktop and mobile widths. These public credentials work only after explicitly generating a local demo; production never creates a default account.

To regenerate, use a fresh directory, e.g. `python scripts/generate_demo.py --directory var-next`, then `DATA_DIR=var-next camera-control serve`. The script refuses to overwrite an existing database.

## What works

- Authenticated metadata, streaming and original downloads; durable, revocable sessions.
- Camera/date selection, timezone labels, playback speed, ±10-second seek, next/previous clip, keyboard/touch timeline seeking, zoom and pan.
- Optional synchronized comparison of two cameras at the same UTC recording time, with one shared playhead and muted comparison audio. Larger grids are deferred until server/device performance is measured.
- Adjacent playback continues automatically. A gap longer than three seconds pauses playback and offers a deliberate jump.
- UTC timeline calculations with 23/25-hour local days; ambiguous filename timestamps are labeled or withheld rather than invented.
- Read-only B2 adapter, restart-safe paginated indexing, bounded MP4 header reads, and missing-object reconciliation.
- HTTP single-range and suffix-range playback; missing clips return 410, changed clips 409, transient storage failures 503.
- Per-camera upload freshness and index health, shared-storage reporting from the existing retention report, optional FTP/disk/certificate checks.
- Optional transition/recovery alerts and external liveness heartbeat. Publishing is opt-in; an accepted notification is never presented as confirmed phone delivery.

## Production integration

Read [deployment](docs/deployment.md) before installing anything. There is no automatic deployment workflow. The initial deployment is an authenticated loopback preview on **8091**, using a **read-only key restricted to the camera bucket and prefixes**.

Configuration lives outside the repo. See [.env.example](.env.example) and [camera registry](config/cameras.example.json). Replace the example two-camera registry with the actual cameras; the example second camera is not an instruction to provision a device.

```sh
# With private runtime environment already loaded:
camera-control user viewer       # prompts privately; revokes prior sessions for this user
camera-control index             # one bounded read-only scan
camera-control worker            # index/health loop; no notifications by default
```

Run production with the supplied systemd units or optional Docker configuration, not Flask's development server. Do not add real secrets, footage, object inventories, database files, or private notification URLs to this public repository.

## Verification

```sh
pytest -q
node --check camera_control/static/app.js
```

See [verification notes](docs/verification.md) for the test scope and browser checks, and [architecture](docs/architecture.md) for behavior and limits. The sample browser test plan is reproducible without private footage.

## Current limits

- This is archive playback, not a live camera connection or a replacement for Reolink's native SD/NVR playback.
- Production playback, resource usage on the small VPS, actual iPhone Safari, push delivery, and an independent server-outage alert require an approved integration test.
- File-header validation is not a full video-integrity scan. Unsupported metadata, codecs, and uncertain timestamps are reported without modifying the original.
- H.264 sample playback is verified; other codecs depend on the browser. No transcoding runs automatically.
- No camera/router control, reboots, firmware changes, cloud deletion controls, or retention replacement are included.
