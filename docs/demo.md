# GitHub Pages demo

The [public demo](https://obartra.github.io/camera-control/) serves the same player
as the application, backed by generated files and a browser-only API adapter.
There is no Python server, login or connection to a real archive. The adapter is
not imported or served by the production app.

It supports up to twelve sample cameras, synchronized HLS playback, timeline
navigation, layouts, expanded viewing, snapshots, original MP4 downloads and
browser-local saved views. Live following, custom clip exports, quality conversion,
installation and real notifications are disabled. Sample clips are silent and
include recording gaps; they do not simulate a continuous live camera.

## Build and preview

Use the Python dependencies from the README and install FFmpeg. From the repository:

```sh
python scripts/build_pages_demo.py --output var-preview/camera-control
python -m http.server 8092 --directory var-preview
```

Open `http://localhost:8092/camera-control/`. For a site at the origin root, pass
`--base-path /`. Choose a fresh output directory for each build.

The builder creates a new temporary synthetic archive every time. It does not
accept an existing archive, storage credentials or deployment configuration.
Only public UI assets, generated metadata, MP4s, HLS playlists and segments enter
the published artifact. The temporary database and demo login stay unpublished.
The sample date is fixed so screenshots and links are reproducible.

## Publishing

`.github/workflows/pages.yml` builds on pull requests and publishes from `main`
using GitHub Actions Pages. Set the repository's Pages source to **GitHub Actions**.
The build job has read-only repository access; only the deployment job receives
Pages and OIDC permissions. No repository secrets are used.

GitHub Pages is only the public demonstration host. Deploy the authenticated
application separately using the [deployment guide](deployment.md).
