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

### Mobile playback, images and event clips

The viewer falls back to an expanded in-page layout when element fullscreen is unavailable (including iPhone Safari). Browser chrome may remain; install the home-screen app for the standalone display. Portrait and short landscape layouts share the same controls. At the archive edge, the last frame remains visible with an honest waiting state; new completed recordings resume automatically. Held previews are capped at 640×360 per feed and never persisted. Image capture produces a local JPEG; Web Share offers the phone's Save Image action when supported, otherwise use Download or the image preview. No automatic Photos-library permission is requested.

Recordings → Export time range creates one H.264/AAC MP4 across source boundaries, normalized to 720p/20fps for compatibility. Internal gaps become clearly labeled “No recording” segments, preserving elapsed time. Missing footage at the beginning or end is reported instead of fabricating coverage. Limits: 30 minutes, 32 source files, 256 MB output, one export at a time, two cached exports, one-hour expiry. Download to preserve a clip. Original files remain available. Exports share the playback preparation lock and may delay new playback preparation; existing buffered playback continues. A service restart invalidates temporary export links.

Motion events group signals less than 60 seconds apart; clip boundaries are 10 seconds before the first and 60 seconds after the last signal. Late signals can merge groups; duplicate signals are ignored. Event metadata is retained for 30 days, but footage remains subject to shared archive retention. Export the event to preserve footage. Automatic alert collection is **not enabled merely by deploying this code**. Camera push notifications are not a server feed. Set `motion_source` to `email` only after configuring and testing an actual receiver. The local `camera-control motion` command accepts a trusted `{camera,id,at}` JSON signal on stdin; there is no public unauthenticated ingestion API.

The optional `python -m camera_control.mail_receiver` service is a single-identity, implicit-TLS SMTP sink, not a mail server or relay. Run it as a separate non-login user, with only read access to its TLS credentials and write access to its own bounded metadata spool. It must not receive B2, viewer or Google credentials. Environment: `SMTP_CAMERA_ID`, `SMTP_ALLOWED_EMAIL` (one address used for login, envelope sender, recipient and message headers), `SMTP_PASSWORD` (48+ random characters), `SMTP_BIND`, `SMTP_PORT`, `CAMERAS_FILE`, `MOTION_SPOOL`; systemd credentials `tls-cert` and `tls-key`. Use TLS 1.2+, never expose plaintext SMTP. Firewall-limit connections. The service caps messages at 128 KiB, accepts text only, allows four active connections with 30-second lifetimes, limits AUTH/SMTP commands and message rates, and stores no email contents or attachments. It cannot deliver or forward mail. Deny outgoing connect syscalls and all unnecessary privileges in its service sandbox.

Give the viewer worker read-only access to the spool via a separate group and set `MOTION_SPOOL` on the worker and web service. Signals are imported on the worker's next cycle; heartbeat staleness appears in health status. Spool is capped at 5,000 metadata files with 48-hour expiry. A receiver outage or notification interval can lose precision: emails are not a continuous motion sensor. Configure text-only motion alerts with the shortest available interval (ideally 30 seconds), no timer emails, and use a camera-generated test before treating the source as connected. Test messages never create motion events. Actual motion timing must be checked after a real alert arrives.
