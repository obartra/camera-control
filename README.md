<p align="center">
  <img src="camera_control/static/aperture-192.png" width="96" height="96" alt="Camera Control mint aperture logo">
</p>

<h1 align="center">Camera Control</h1>
<p align="center"><strong>Your cameras. One timeline.</strong><br>Follow the latest recording, rewind the day, and keep the moments that matter.</p>
<p align="center">
  <a href="#try-it-locally">Try the demo</a> ·
  <a href="docs/deployment.md">Self-host</a> ·
  <a href="docs/operations.md">Storage & alerts</a> ·
  <a href="docs/architecture.md">How it works</a>
</p>

Camera Control turns camera uploads into a private, installable web app. Browse a day without juggling filenames, watch up to twelve cameras on the same clock, and export a single clip across recording boundaries. Your existing FTP service keeps collecting footage independently of the viewer.

![Camera Control viewer with generated demonstration footage](docs/images/viewer.png)

*Screenshots use generated demonstration footage. No home recordings or production credentials are included in this repository.*

## A calmer way to review recordings

- **Follow latest.** With the optional [near-live observer](docs/near-live.md), watch arriving fragments before the upload finishes. Otherwise follow completed footage. Playback resumes automatically after interruptions; while waiting, the last frame stays visible.
- **One timeline, up to twelve views.** Shared play/pause, volume, speed and time, with automatic grids, stacked and focus layouts. Save camera selections as account-synced presets.
- **Move through time.** Pick a date, jump to a time, zoom and pan the timeline, or skip ten seconds. Recording gaps stay visible instead of disappearing into a seamless-looking fiction.
- **Keep a moment.** Download originals, stitch a time range into an MP4, or capture a JPEG and use your phone's share sheet.
- **Find motion.** Connect authenticated, text-only camera email alerts. Events include ten seconds before the first alert and sixty seconds after the last; nearby alerts merge into one window. Completed events can be prepared automatically as downloadable MP4s.
- **Make yourself at home.** Compact desktop, portrait and landscape layouts; home-screen installation; an expanded-view fallback when native fullscreen is unavailable.
- **Know what is working.** Shared storage usage, per-camera upload freshness, receiver health, ntfy alerts, and an independent outage check.

## Try it locally

Requires **Python 3.12+** and **FFmpeg**. The demo needs no camera, cloud account or credentials.

```sh
git clone https://github.com/obartra/camera-control.git
cd camera-control
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock
pip install -e '.[test]'
python scripts/generate_demo.py
camera-control serve
```

Open the local address printed by the server. Sign in with **`demo` / `demo-camera-viewer`**. Those credentials exist only after you explicitly generate demo data; production never creates a default account.

For a twelve-camera demo, generate a fresh directory:

```sh
python scripts/generate_demo.py --directory var-twelve --cameras 12
DATA_DIR=var-twelve CAMERAS_FILE=var-twelve/cameras.json camera-control serve
```

## Bring your own archive

```text
Camera ── encrypted FTP ──► upload service ──► camera-only B2 storage
                                                       │
                                           read-only archive index
                                                       │
Phone / browser ◄── HTTPS + Google sign-in ── Camera Control
```

Use a separate upload identity for each camera and a **read-only** storage key for the viewer. Keep the server IP, storage keys, Google client secret and allowed email addresses in private server configuration. The public repository contains examples only.

Start with the [deployment guide](docs/deployment.md), [configuration example](.env.example), and [camera registry example](config/cameras.example.json). The [phone installation guide](docs/install-and-sign-in.md) covers home-screen installation and Google sign-in.

## Private by design, bounded by default

Google sign-in uses an explicit email allowlist. Archive APIs, video and exports require authentication; footage and credentials are never cached by the service worker. Processing is serialized and resource-limited. The application cannot overwrite or delete cloud recordings; a separate, narrowly scoped maintenance process owns rolling retention.

The default camera pool rolls from **100 GB down to 95 GB**, including completed versions and uploaded parts. Stale partial uploads expire after 24 hours. Notifications report changes, not a stream of healthy status messages. See [storage, notification delivery and operational limits](docs/operations.md).

## Honest limits

- “Latest” means **completed uploads**, not a direct camera stream or playback of a growing upload.
- Twelve views are supported; twelve high-resolution feeds on a small VPS still need workload-specific testing.
- The 480p playback option is an on-demand conversion, not automatic adaptive bitrate or compression of the cloud archive.
- Motion events need a tested alert source. Automatic copies have a separate seven-day / 1 GB local limit and a 30-minute per-event limit; download important moments for permanent retention.
- Phone installation, sharing and fullscreen behavior depend on the browser. Offline launch shows a connection notice, not offline recordings.
- Notification acceptance is not proof of phone delivery. External GitHub checks are best-effort, and the app warns when they stop checking in.

## Develop and contribute

```sh
npm ci --ignore-scripts
npm run build
npm test
pytest -q
```

Keep fixtures synthetic and configuration generic. Never commit footage, private storage inventories, notification topics, IP addresses or credentials. Start with [architecture](docs/architecture.md), [verification notes](docs/verification.md), and the [performance audit](docs/performance.md). Improvements to playback reliability, accessibility, and recovery are especially welcome.
