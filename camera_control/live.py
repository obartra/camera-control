"""Authenticated read-only delivery of the observer's bounded preview ring."""
import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path


class Live:
    def __init__(self, root):
        self.root = Path(root) if root else None

    def read(self):
        if not self.root:
            return None
        try:
            with (self.root / 'index.json').open('rb') as f:
                value = json.loads(f.read(524289))
            now = time.time()
            if not isinstance(value, dict) or not now-15 < value['updated'] <= now+5:
                return None
            if not re.fullmatch(r'[a-f0-9]{24}', value['epoch']) or not isinstance(value['cameras'], dict) or len(value['cameras']) > 12:
                return None
            for camera in value['cameras'].values():
                if not isinstance(camera['sequence'], int) or camera['sequence'] < 0 or len(camera['segments']) > 256:
                    return None
                for row in camera['segments']:
                    if not re.fullmatch(r'[a-f0-9]{24}-\d+\.m4s', row['name']) or not re.fullmatch(r'[a-f0-9]{24}\.mp4', row['init']):
                        return None
                    if not all(isinstance(row[k], (int, float)) and math.isfinite(row[k]) for k in ('start', 'end', 'duration')):
                        return None
                    if not 0 < row['duration'] <= 10 or abs(row['end']-row['start']-row['duration']) > .001:
                        return None
            return value
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return None

    def snapshot(self, ids):
        data = self.read()
        if not data:
            return None
        cameras = {}
        for cid in ids:
            rows = data['cameras'].get(cid, {}).get('segments', [])
            if not rows:
                continue
            ranges = []
            for row in rows:
                if ranges and row['start'] <= ranges[-1]['end'] + .01:
                    ranges[-1]['end'] = max(ranges[-1]['end'], row['end'])
                else:
                    ranges.append(dict(start=row['start'], end=row['end']))
            cameras[cid] = dict(start=rows[0]['start'], end=rows[-1]['end'], ranges=ranges,
                url=f'/api/live/{cid}/{data["epoch"]}.m3u8')
        if len(cameras) != len(ids):
            return None
        common = next(iter(cameras.values()))['ranges']
        for camera in list(cameras.values())[1:]:
            common = [dict(start=max(a['start'], b['start']), end=min(a['end'], b['end']))
                      for a in common for b in camera['ranges']
                      if max(a['start'], b['start']) < min(a['end'], b['end'])]
        if not common:
            return None
        edge = common[-1]['end']
        desired = edge - 7
        earlier = [r for r in common if r['start'] <= desired]
        target = min(desired, earlier[-1]['end'] - .05) if earlier else common[0]['start']
        return dict(epoch=data['epoch'], cameras=cameras, ranges=common, end=edge,
                    target=target, age=max(0, time.time() - edge))

    def manifest(self, cid, epoch):
        data = self.read()
        if not data or data['epoch'] != epoch:
            return None
        camera = data['cameras'].get(cid)
        if not camera or not camera['segments']:
            return None
        rows = camera['segments']
        lines = ['#EXTM3U', '#EXT-X-VERSION:7', '#EXT-X-INDEPENDENT-SEGMENTS',
                 f'#EXT-X-TARGETDURATION:{math.ceil(max(r["duration"] for r in rows))}',
                 f'#EXT-X-MEDIA-SEQUENCE:{camera["sequence"]}',
                 f'#EXT-X-DISCONTINUITY-SEQUENCE:{rows[0].get("cc", camera.get("discontinuities", 0))}',
                 '#EXT-X-START:TIME-OFFSET=-7,PRECISE=YES']
        previous = None
        previous_cc = None
        for row in rows:
            if previous is not None and (row['init'] != previous or row.get('cc') != previous_cc):
                lines.append('#EXT-X-DISCONTINUITY')
            previous_cc = row.get('cc')
            if row['init'] != previous:
                lines.append(f'#EXT-X-MAP:URI="/api/live/{cid}/assets/{row["init"]}"')
                previous = row['init']
            stamp = datetime.fromtimestamp(row['start'], timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
            lines.extend([f'#EXT-X-PROGRAM-DATE-TIME:{stamp}', f'#EXTINF:{row["duration"]:.6f},',
                          f'/api/live/{cid}/assets/{row["name"]}'])
        return '\n'.join(lines) + '\n'

    def asset(self, cid, name):
        if not self.root or not re.fullmatch(r'[a-f0-9]{24}(?:-\d+\.m4s|\.mp4)', name):
            return None
        # Camera ownership derives from the current signed-in-accessible index.
        # Include 60s grace via a per-camera token registry in the index.
        data = self.read()
        if not data:
            return None
        rows = data['cameras'].get(cid, {}).get('segments', [])
        if not any(r['init'][:24] == name[:24] for r in rows):
            return None
        try:
            return (self.root / name).open('rb')
        except OSError:
            return None
