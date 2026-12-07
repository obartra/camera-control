<p align="center">
  <img src="camera_control/static/aperture-192.png" width="80" height="80" alt="Camera Control">
</p>

<h1 align="center">Camera Control</h1>
<p align="center">A self-hosted web player for your camera recordings.</p>
<p align="center">
  <a href="https://obartra.github.io/camera-control/">Try the demo</a> ·
  <a href="#run-locally">Run locally</a> ·
  <a href="docs/deployment.md">Deployment guide</a>
</p>

Open straight into motion review: watch a three-second preview, dismiss it and move on. Browse recordings on a timeline, play up to twelve cameras in sync, and download clips across file boundaries. Camera Control reads footage from Backblaze B2 and works alongside an existing FTP upload service.

[![Camera Control player showing generated sample footage](docs/images/viewer.png)](https://obartra.github.io/camera-control/)

## Features

- **Synchronized playback:** one set of controls for all selected cameras, with grid, split, stacked and focus layouts. Save views across devices.
- **Timeline navigation:** choose a date, jump to a time, zoom, scroll and see gaps in coverage.
- **Follow latest:** keep playing as recordings arrive. An optional [near-live observer](docs/near-live.md) can play incoming video before the upload finishes.
- **Clips and snapshots:** export a time range as one MP4, download original recordings, or capture and share a JPEG.
- **Motion events:** turn camera email alerts into timeline markers and clips with five seconds before the first alert and sixty seconds after the last.
- **Quick review:** the default landing screen shows individual motion alerts in three-second previews. Dismiss and move on, undo a dismissal, or open the full event. Unreviewed alerts from the past seven days sync per account across devices. Small server-prepared MP4 previews preload one alert ahead; the original archive remains available for full detail.
- **Phone and desktop:** install on your home screen or use the browser. Expanded viewing fills the window and hides controls while you watch.
- **Storage and alerts:** view shared storage usage and upload status, with optional ntfy notifications and an external outage monitor.

## Try the demo

**[Open the browser demo →](https://obartra.github.io/camera-control/)**

No account or setup required. Try the timeline, camera layouts, playback controls and snapshots with generated sample footage. Saved views and sample-alert review progress stay in your browser. The demo has no live cameras, server-side clip exports or real alerts.

## Run locally

Requires **Python 3.12+** and **FFmpeg**.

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

Open the address printed by the server and sign in with **`demo` / `demo-camera-viewer`**. The generator creates this local account and two sample cameras. For twelve cameras, use a fresh directory:

```sh
python scripts/generate_demo.py --directory var-twelve --cameras 12
DATA_DIR=var-twelve CAMERAS_FILE=var-twelve/cameras.json camera-control serve
```

## Connect your cameras

```text
Camera → FTPS upload service → Backblaze B2 → Camera Control → Browser
```

Configure each camera's storage prefix and timezone, give the viewer a read-only B2 key, and serve it over HTTPS. Google sign-in restricts access to an email allowlist. Credentials and deployment settings belong in private server configuration.

Uploads run independently of the viewer. A separate retention process removes the oldest recordings across cameras when the shared storage target is exceeded. The supplied setup uses a 100 GB target and cleans down to 95 GB; this is a rolling target, not a hard billing cap.

Start with the [deployment guide](docs/deployment.md), [environment variables](.env.example) and [camera registry example](config/cameras.example.json).

| Guide | Covers |
| --- | --- |
| [Phone setup and sign-in](docs/install-and-sign-in.md) | Home-screen installation and Google OAuth |
| [Storage and alerts](docs/operations.md) | Rolling retention, motion email, ntfy and monitoring |
| [Near-live preview](docs/near-live.md) | Supported upload adapter, buffering and latency |
| [Security](docs/security.md) | Authentication and service isolation |
| [Architecture](docs/architecture.md) | Indexing, playback and exports |

## Playback requirements

Without the near-live observer, playback waits for completed uploads. The observer currently supports disk-buffered SFTPGo uploads of Reolink fragmented H.264/AAC MP4. It does not connect directly to cameras.

The 480p option converts archive footage on demand; it is not adaptive streaming. Twelve-camera playback depends on server capacity, connection speed and the viewing device. Installation on a phone still requires a network connection for recordings.

## Development

With the Python environment above and **Node.js 22**:

```sh
npm ci --ignore-scripts
npm run build
npm test
pytest -q
```

See the [verification notes](docs/verification.md), [performance audit](docs/performance.md) and [static demo build](docs/demo.md). Use generated footage for tests and screenshots, and keep private recordings and credentials out of commits.
