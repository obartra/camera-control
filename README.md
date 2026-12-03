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

For twelve generated cameras: `python scripts/generate_demo.py --directory var-twelve --cameras 12`, then `DATA_DIR=var-twelve CAMERAS_FILE=var-twelve/cameras.json camera-control serve`. Extra cameras are generated examples only.

## What works

- Authenticated metadata, streaming and original downloads; durable, revocable sessions.
- Full-height video workspace with a collapsible camera rail, docked transport and timeline, and recordings/health drawers. Camera checkboxes control inclusion; camera names change focus without reloading streams.
- Date navigation, explicit 24-hour time entry, timezone labels, playback speed, ±10-second seek, next/previous clip, keyboard/touch timeline seeking, zoom and pan. The timeline shows focused-camera coverage and aggregate coverage density, with expandable individual lanes.
- Synchronized playback of up to twelve cameras with a shared UTC clock, play/pause, speed and volume; choose one audio source. Automatic grids, two-column, stacked and focus layouts use compact Web Awesome controls and Lucide icons. Focus mode keeps a large primary image with a scrollable filmstrip (horizontal on phones); footage is never cropped to fill a tile.
- Saved views remember camera selection/order, focused camera, layout and quality in this browser, scoped to the signed-in username (up to 20 presets). They do not sync across devices.
- Follow latest uploads: keep the browser playing as new completed recordings arrive, wait at the archive edge and resume automatically. Start twelve seconds behind the newest indexed footage; click Follow latest again to return there. The view shows its delay; no direct camera connection is needed.
- The backend stitches adjacent files into authenticated HLS playlists. Genuine gaps are shown per camera while the shared clock and any available camera continue. Buffering a covered camera pauses all selected streams together.
- UTC timeline calculations with 23/25-hour local days; ambiguous filename timestamps are labeled or withheld rather than invented.
- Read-only B2 adapter, restart-safe paginated indexing, bounded MP4 header reads, and missing-object reconciliation.
- HTTP single-range and suffix-range playback; missing clips return 410, changed clips 409, transient storage failures 503.
- Per-camera upload freshness and index health, a persistent shared-storage used/limit indicator from the existing retention report, optional FTP/disk/certificate checks.
- Optional transition/recovery alerts and external liveness heartbeat. Publishing is opt-in; an accepted notification is never presented as confirmed phone delivery.

Keyboard controls outside form fields and dialogs: **Space** toggles playback, **K** pauses, **L** plays, **←/→** seek ten seconds, **[/]** jump between clips, **F** toggles fullscreen, **G** selects the automatic grid, and **1–9** focus selected cameras. The timeline slider supports one-second arrow-key seeking and one-minute Page Up/Page Down steps.

## Phone installation and sign-in

The app includes a standalone web manifest, home-screen icons, phone safe areas and an Install action. Offline launch shows a generic connection notice; recordings require internet access. Google-only sign-in supports a server-environment email allowlist and disables password access when enabled. See [installation and Google setup](docs/install-and-sign-in.md).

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
npm ci --ignore-scripts
npm run build
npm test
node --check camera_control/static/app.js
```

See [local Lighthouse results](docs/performance.md), [verification notes](docs/verification.md) for the test scope and browser checks, and [architecture](docs/architecture.md) for behavior and limits. The sample browser test plan is reproducible without private footage.

## Current limits

- This is archive playback, not a live camera connection or a replacement for Reolink's native SD/NVR playback.
- Original-quality production playback and live Google sign-in have been verified. Sustained small-VPS load, actual iPhone Safari, push delivery and independent server-outage alerts still need integration testing.
- File-header validation is not a full video-integrity scan. Unsupported metadata, codecs, and uncertain timestamps are reported without modifying the original.
- Original-quality H.264 video is repackaged without video re-encoding. Other codecs use a bounded compatibility conversion. Optional 480p/12 fps playback derivatives are cached locally; original cloud recordings remain untouched.
- Preparation windows are bounded and prefetched, but crossing a window or a real gap can briefly rebuffer. First-time low-bandwidth conversion can be slow on the small server; this is not adaptive bitrate streaming.
- No camera/router control, reboots, firmware changes, cloud deletion controls, or retention replacement are included.
