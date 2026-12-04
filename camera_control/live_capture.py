"""Optional Linux/SFTPGo observer. Never writes to or locks the upload buffer.

Run separately from the viewer, with a private configuration. No storage writes,
FTP changes, FFmpeg processes, camera connections or upload dependencies.
"""
import base64
import hashlib
import json
import logging
import os
import re
import stat
import shutil
import struct
import time
import urllib.request
from pathlib import Path
from .live_mp4 import MAX_BOX, init_tracks, normalize, canonical_init
from .media import recording_start

MAX_TOTAL = 256_000_000
KEEP_SECONDS = 60


def atomic(path, data):
    temp = path.with_suffix(path.suffix + '.tmp')
    with temp.open('wb') as f:
        f.write(data)
    os.chmod(temp, 0o640)
    os.replace(temp, path)


class Connections:
    def __init__(self, secret_file):
        self.secret_file = Path(secret_file)
        self.token, self.expires = '', 0
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(self):
        # Fixed loopback endpoint. Credentials never accepted from the browser.
        base = 'http://127.0.0.1:8080/api/v2'
        if time.monotonic() > self.expires:
            secret = json.loads(self.secret_file.read_text())['admin_password']
            value = base64.b64encode(('archive-admin:' + secret).encode()).decode()
            req = urllib.request.Request(base + '/token', headers={'Authorization': 'Basic ' + value})
            with self.opener.open(req, timeout=3) as r:
                self.token = json.loads(r.read(65536))['access_token']
            self.expires = time.monotonic() + 300
        req = urllib.request.Request(base + '/connections', headers={'Authorization': 'Bearer ' + self.token})
        with self.opener.open(req, timeout=3) as r:
            return json.loads(r.read(262144))


def discover(homes, proc=Path('/proc')):
    """Only regular, unlinked pipe files under explicitly allowed camera homes."""
    found = {home: [] for home in homes}
    for process in proc.iterdir():
        if not process.name.isdigit():
            continue
        try:
            if (process / 'comm').read_text().strip() != 'sftpgo':
                continue
            for fd in (process / 'fd').iterdir():
                try:
                    target = os.readlink(fd)
                    for home in homes:
                        if re.fullmatch(re.escape(home) + r'/pipefile\d+ \(deleted\)', target):
                            info = fd.stat()
                            if stat.S_ISREG(info.st_mode) and info.st_uid == 1000:
                                found[home].append((fd, info.st_dev, info.st_ino))
                except (FileNotFoundError, PermissionError):
                    pass
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return found


class Source:
    def __init__(self, fd, identity, start, root, namespace="test", origin=None):
        self.file = Path(fd).open('rb')
        info = os.fstat(self.file.fileno())
        if (info.st_dev, info.st_ino) != identity:
            self.file.close()
            raise ValueError('buffer_changed')
        self.identity, self.start, self.root = identity, start, root
        self.namespace = namespace
        self.origin = start if origin is None else origin
        if self.origin > start:
            self.file.close()
            raise ValueError("camera_clock_reversed")
        self.token = hashlib.sha256(f'{identity}:{start}:{self.origin}'.encode()).hexdigest()[:24]
        self.position, self.duration = 0, 0
        self.init, self.tracks, self.clocks = b'', None, {}
        self.pending = None
        self.sequence = 0

    def close(self):
        self.file.close()

    def read(self, now):
        result = []
        occupied = sum(p.stat().st_size for p in self.root.iterdir() if p.is_file())
        size = os.fstat(self.file.fileno()).st_size
        if size > 1_100_000_000 or size < self.position:
            raise ValueError('unsupported_buffer_size')
        # Bounded per-tick work, including attaching halfway through a long file.
        for _ in range(260):
            if self.position + 8 > size:
                break
            self.file.seek(self.position)
            head = self.file.read(8)
            if len(head) != 8:
                break
            length, kind = struct.unpack('>I4s', head)
            if not 8 <= length <= MAX_BOX:
                raise ValueError('unsupported_box_size')
            if self.position + length > size:
                break
            data = head + self.file.read(length - 8)
            if len(data) != length:
                break
            offset = self.position
            self.position += length
            if kind in (b'ftyp', b'moov') and not self.tracks:
                self.init += data
                if len(self.init) > 262144:
                    raise ValueError('init_too_large')
                if kind == b'moov':
                    self.tracks = init_tracks(self.init)
                    self.init = canonical_init(self.init)
                    self.init_token = hashlib.sha256(self.namespace.encode() + self.init).hexdigest()[:24]
                    self.clocks = {tid: round((self.start-self.origin)*track['scale']) for tid,track in self.tracks.items()}
            elif kind == b'moof' and self.tracks:
                self.pending = (offset, data)
            elif kind == b'mdat' and self.pending:
                off, moof = self.pending
                self.pending = None
                segment, duration, self.clocks = normalize(moof, data, off, self.tracks, self.clocks)
                start = self.start + self.duration
                self.duration += duration
                self.sequence += 1
                if start + duration < now - KEEP_SECONDS:
                    continue
                if start > now + 5:
                    raise ValueError('camera_clock_ahead')
                # Enforce the shared bound before each write, even on first attach
                # to twelve large uploads. Dropping preview bytes cannot block FTP.
                reserve = len(segment) + len(self.init) + 524288
                if occupied + reserve > MAX_TOTAL or shutil.disk_usage(self.root).free < reserve + 512_000_000:
                    continue
                init_name = self.init_token + '.mp4'
                if not (self.root / init_name).exists():
                    atomic(self.root / init_name, self.init)
                name = f'{self.init_token}-{int(self.token, 16)}{self.sequence:06d}.m4s'
                atomic(self.root / name, segment)
                occupied += len(segment) + len(self.init)
                result.append(dict(name=name, init=init_name, start=start,
                                   duration=duration, end=start + duration, size=len(segment)))
        return result


class Capture:
    def __init__(self, config, connections=None):
        self.root = Path(config['output'])
        self.root.mkdir(parents=True, mode=0o750, exist_ok=True)
        self.cameras = config['cameras']
        if not 1 <= len(self.cameras) <= 12:
            raise ValueError('invalid_camera_count')
        if any(len({c[k] for c in self.cameras}) != len(self.cameras) for k in ('id', 'home', 'username')):
            raise ValueError('camera_mappings_must_be_unique')
        for c in self.cameras:
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,31}', c['id']) or not c['home'].startswith('/srv/sftpgo/data/'):
                raise ValueError('invalid_camera_mapping')
        self.connections = connections or Connections(config['secret_file'])
        self.sources, self.rows = {}, {c['id']: [] for c in self.cameras}
        self.sequence = {c['id']: 0 for c in self.cameras}
        self.discontinuities = {c['id']: 0 for c in self.cameras}
        self.last_init = {c['id']: None for c in self.cameras}
        self.origins = {}
        # A new observer epoch prevents stale manifests being mistaken for continuity.
        self.epoch = os.urandom(12).hex()
        self.last_end = {c['id']: 0 for c in self.cameras}

    def append(self, cid, rows):
        for row in rows:
            if row['start'] < self.last_end[cid] - .1:
                continue
            if self.last_init[cid] is not None and self.last_init[cid] != row.get('init'):
                self.discontinuities[cid] += 1
            row['cc'] = self.discontinuities[cid]
            self.last_init[cid] = row.get('init')
            self.rows[cid].append(row)
            self.last_end[cid] = row['end']

    def tick(self):
        import shutil
        now = time.time()
        if shutil.disk_usage(self.root).free < 512_000_000:
            raise ValueError('live_disk_reserve')
        connections = self.connections.get()
        buffers = discover({c['home'] for c in self.cameras})
        for camera in self.cameras:
            cid = camera['id']
            uploads = [t for c in connections if c.get('username') == camera['username']
                       for t in c.get('active_transfers', []) if t.get('operation_type') == 'upload']
            candidates = buffers[camera['home']]
            source = self.sources.get(cid)
            # Never guess among concurrent transfers from the same camera account.
            if len(uploads) == len(candidates) == 1:
                fd, dev, ino = candidates[0]
                upload = uploads[0]
                start, _ = recording_start(upload['path'], camera['timezone'], upload['start_time'] / 1000, 0)
                if source and (source.identity != (dev, ino) or source.start != start):
                    self.append(cid, source.read(now))
                    source.close(); source = None
                if source is None:
                    source = Source(fd, (dev, ino), start, self.root, cid, self.origins.setdefault(cid, start))
                    self.sources[cid] = source
                self.append(cid, source.read(now))
            elif source:
                self.append(cid, source.read(now))
                source.close(); self.sources.pop(cid, None)
            self.rows[cid] = sorted({r['name']: r for r in self.rows[cid]}.values(), key=lambda r: r['start'])
        # Cap all cameras together. Remove from manifests first, keep file grace
        # for requests that raced with the previous playlist.
        for cid, rows in self.rows.items():
            while rows and rows[0]['end'] < now - 40:
                rows.pop(0); self.sequence[cid] += 1
        while sum(r['size'] for rows in self.rows.values() for r in rows) > MAX_TOTAL // 2:
            cid = min((c for c in self.rows if self.rows[c]), key=lambda c: self.rows[c][0]['start'])
            self.rows[cid].pop(0); self.sequence[cid] += 1
        payload = {'epoch': self.epoch, 'updated': now, 'cameras': {
            cid: {'sequence': self.sequence[cid], 'discontinuities': self.discontinuities[cid], 'segments': rows} for cid, rows in self.rows.items()}}
        atomic(self.root / 'index.json', json.dumps(payload).encode())
        referenced = {r[k] for rows in self.rows.values() for r in rows for k in ('name', 'init')}
        files = [p for p in self.root.iterdir() if p.suffix in ('.m4s', '.mp4', '.tmp')]
        total = sum(p.stat().st_size for p in files)
        for p in sorted(files, key=lambda p: p.stat().st_mtime):
            if p.name not in referenced and (now - p.stat().st_mtime > KEEP_SECONDS or total > MAX_TOTAL):
                total -= p.stat().st_size; p.unlink()

    def close(self):
        for source in self.sources.values():
            source.close()
        self.sources.clear()


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config')
    args = parser.parse_args()
    os.umask(0o027)
    capture = Capture(json.loads(Path(args.config).read_text()))
    failures = 0
    try:
        while True:
            started = time.monotonic()
            try:
                capture.tick(); failures = 0
            except Exception as exc:
                capture.close()
                if failures == 0:
                    # No credentials, source paths or exception payload in logs.
                    logging.warning('Live observer unavailable (%s); archive upload is independent', type(exc).__name__)
                failures += 1
            time.sleep(max(.1, (2 if failures else .5) - (time.monotonic() - started)))
    finally:
        capture.close()


if __name__ == '__main__':
    main()
