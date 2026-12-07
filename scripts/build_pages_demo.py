#!/usr/bin/env python3
"""Build a static demo exclusively from fresh, synthetic fixtures.

No existing archive or environment configuration is accepted as input.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from camera_control.config import Settings
from camera_control.db import connect
from camera_control.playback import assemble, playlist
from camera_control.storage import LocalStore
from camera_control.web import create_app

ROOT = Path(__file__).resolve().parents[1]
DATE = "2026-01-15"


def build(output, base):
    if not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*", base):
        raise ValueError("Base path must be / or a slash-delimited project path")
    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError("Output must be a fresh or empty directory")
    # Strip deployment variables before initializing any app components.
    for key in list(os.environ):
        if key.startswith(('B2_', 'AWS_', 'GOOGLE_', 'LIVE_', 'NTFY_', 'MOTION_', 'AUTO_EVENT_')):
            os.environ.pop(key)
    os.environ['STORAGE_BACKEND'] = 'local'
    with tempfile.TemporaryDirectory(prefix="camera-pages-") as temp:
        data_dir = Path(temp) / 'archive'
        subprocess.run([sys.executable, str(ROOT / 'scripts/generate_demo.py'),
                        '--date', DATE, '--directory', str(data_dir), '--cameras', '12'],
                       cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        cameras = json.loads((data_dir / 'cameras.json').read_text())
        # Fixture timestamps were generated in New York. Display all of them
        # in UTC in this static demo, so date/time navigation needs no timezone adapter.
        for c in cameras:
            c['timezone'] = 'UTC'
            c['name'] = 'Sample ' + c['name'].lower() if c['id'] in {'e330', 'entry'} else c['name']
        settings = Settings(data_dir=data_dir, cameras=cameras, origin='http://localhost').validate()
        store = LocalStore(settings)
        app = create_app(settings, store)
        client = app.test_client()
        assert client.post('/api/auth/login', headers={'Origin': settings.origin}, json={
            'username': 'demo', 'password': 'demo-camera-viewer'
        }).status_code == 200
        payload = {'date': DATE, 'status': client.get('/api/status').json,
                   'timelines': {}, 'runs': {}, 'downloads': {}}
        output.mkdir(parents=True, exist_ok=True)
        media = output / 'media'
        media.mkdir()
        playback = app.extensions['playback']
        try:
            for camera in cameras:
                cid = camera['id']
                payload['timelines'][cid] = client.get(
                    f'/api/cameras/{cid}/timeline?date={DATE}').json
                with connect(settings) as con:
                    rows = [dict(r) for r in con.execute(
                        "SELECT * FROM recordings WHERE camera_id=? AND status='ready' ORDER BY start", (cid,))]
                prepared = []
                session = dict(id=cid, start=rows[0]['start'], end=rows[-1]['end'],
                               cameras=[cid], quality='original', keys=set(), cancel=threading.Event())
                for row in rows:
                    key, segments, adjusted = playback._convert(row, session, time.monotonic() + 120)
                    prepared.append((adjusted, key, segments))
                    # Only generated, indexed MP4s and their HLS derivatives are published.
                    name = f"sample-{row['id']}.mp4"
                    shutil.copyfile(data_dir / 'objects' / row['object_key'], media / name)
                    payload['downloads'][str(row['id'])] = f'media/{name}'
                    target = media / 'assets' / key
                    target.mkdir(parents=True)
                    for segment in segments:
                        shutil.copyfile(playback.root / key / segment['name'], target / segment['name'])
                runs = assemble(cid, prepared)
                payload['runs'][cid] = []
                for run in runs:
                    (media / run['name']).write_text(playlist(run))
                    preview = run['name'].replace('.m3u8', '-preview.mp4')
                    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-threads','1',
                        '-ss','0.5','-i',str(media/run['name']),'-t','3','-an',
                        '-vf','scale=640:-2,fps=15','-c:v','libx264','-preset','veryfast',
                        '-crf','27','-threads','1','-movflags','+faststart',str(media/preview)],check=True)
                    payload['runs'][cid].append({k: run[k] for k in ('start', 'end', 'parts')} |
                                               {'url': 'media/' + run['name'], 'preview_url':'media/'+preview})
        finally:
            playback.close()
        (output / 'demo-data.json').write_text(json.dumps(payload, separators=(',', ':')))

    assets = output / 'assets'
    assets.mkdir()
    # Explicit public UI assets only: never copy a checkout or generated data directory.
    for path in (ROOT / 'camera_control/static').iterdir():
        if path.suffix not in {'.js', '.css', '.png', '.ico', '.jpg', '.svg', '.txt'}:
            continue
        if path.name in {'bootstrap.js', 'sw.js', 'install.js'}:
            continue
        if path.suffix in {'.js', '.css'}:
            text = path.read_text().replace('/assets/', base + 'assets/')
            (assets / path.name).write_text(text)
        else:
            shutil.copyfile(path, assets / path.name)
    for name in ('api.js', 'boot.js', 'demo.css'):
        shutil.copyfile(ROOT / 'demo' / name, assets / ('demo-' + name if name != 'demo.css' else name))
    html = (ROOT / 'camera_control/static/index.html').read_text()
    html = re.sub(r'    <link rel="(?:canonical|manifest)"[^>]+>\n', '', html)
    html = re.sub(r'    <meta (?:property="og:[^"]+"|name="(?:twitter:[^"]+|msapplication-config)")[^>]+>\n', '', html)
    html = html.replace('/assets/', base + 'assets/').replace('/favicon.ico', base + 'assets/favicon.ico')
    html = html.replace('bootstrap.js', 'demo-boot.js')
    html = html.replace('Camera Control — Your home, in view.', 'Camera Control — Interactive demo')
    html = html.replace('Generated sample footage · Local preview', 'Generated sample footage · Public demo')
    html = html.replace('<head>', '''<head>
    <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; form-action 'none'">
    <link rel="stylesheet" href="''' + base + '''assets/components.css">
    <link rel="stylesheet" href="''' + base + '''assets/demo.css">
    <script src="''' + base + '''assets/hls.light.min.js"></script>''')
    html = html.replace('Camera groups, layout and quality. Synced across devices for your account.', 'Camera groups, layout and quality. Saved in this browser for the demo.')
    html = html.replace('Past 7 days · 3 seconds per trigger', 'Sample alerts · 3 seconds per trigger')
    html = html.replace('Your progress syncs across devices for your account.', 'Sample review progress stays in this browser.')
    html = html.replace('</body>', '''<dialog id="demo-about" aria-labelledby="demo-title">
      <h2 id="demo-title">Try Camera Control</h2>
      <p>This demo plays generated footage from twelve sample cameras. Choose cameras,
      switch layouts, explore the timeline or capture a snapshot.</p>
      <p>Sample recordings are on January 15, 2026, from 15:00 UTC. Gaps are intentional.
      Press Play to start; use the timeline or recording list to replay.</p>
      <p>Saved views stay in this browser. Live uploads, motion alerts and custom clip exports
      need a self-hosted server. The sample videos are silent.</p>
      <p><a href="https://github.com/obartra/camera-control">Source code and setup guide ↗</a></p>
      <button id="demo-close" class="login-action">Got it</button>
    </dialog></body>''')
    (output / 'index.html').write_text(html)
    (output / '.nojekyll').touch()
    print(f"Built static demo: {sum(p.stat().st_size for p in output.rglob('*') if p.is_file()) / 1e6:.1f} MB")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('var-pages'))
    parser.add_argument('--base-path', default='/camera-control/')
    args = parser.parse_args()
    build(args.output, args.base_path)
