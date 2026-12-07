#!/usr/bin/env python3
"""Validate the static artifact's paths and synthetic-only publication boundary."""
import argparse
import json
import re
from pathlib import Path


def check(root, base):
    payload = json.loads((root / 'demo-data.json').read_text())
    assert payload['status']['demo'] is True
    assert len(payload['status']['cameras']) == 12
    assert not list(root.rglob('*.sqlite*'))
    assert not list(root.rglob('*.env*'))
    assert not (root / 'assets/sw.js').exists()
    assert not (root / 'assets/bootstrap.js').exists()
    for path in root.rglob('*'):
        if not path.is_file():
            continue
        assert path.suffix in {'.json','.js','.css','.png','.ico','.jpg','.svg','.txt','.html','.m3u8','.ts','.mp4',''}
        if path.suffix in {'.html', '.js', '.css'}:
            text = path.read_text()
            assert '__APP_ORIGIN__' not in text, path
            # Absolute production asset imports must all become project-scoped.
            assert not re.search(r'["\'`]\/assets/', text), path
        if path.suffix == '.m3u8':
            for line in path.read_text().splitlines():
                if line and not line.startswith('#'):
                    assert (path.parent / line).is_file(), (path, line)
    html = (root / 'index.html').read_text()
    for url in re.findall(r'(?:src|href)="([^"#]+)"', html):
        if url.startswith(('https:', '/auth/')):
            continue
        assert url.startswith(base), url
        assert (root / url.removeprefix(base).split('?')[0]).is_file(), url
    for runs in payload['runs'].values():
        assert runs
        for run in runs:
            assert (root / run['url']).is_file()
            assert (root / run['preview_url']).is_file()
            assert (root / run['preview_url']).stat().st_size < 2_000_000
    for file in payload['downloads'].values():
        assert (root / file).is_file()
    print('Static demo: 12 cameras; asset, playlist and download paths valid; no database, environment or service worker published.')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('directory', type=Path)
    p.add_argument('--base-path', default='/camera-control/')
    args = p.parse_args()
    check(args.directory, args.base_path)
