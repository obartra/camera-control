#!/usr/bin/env python3
"""Camera-only B2 rolling storage. Dry run unless --apply is provided."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def validate_config(c):
    bucket = c['bucket']
    if not bucket.startswith('reolink-video-'):
        raise ValueError('Refusing a bucket outside the camera namespace')
    if c.get('prefix') != 'camera/':
        raise ValueError('Only the camera/ prefix is allowed')
    if not 0 < c['target_bytes'] < c['limit_bytes'] <= 100_000_000_000:
        raise ValueError('Expected target < limit <= 100 GB')
    if not c['endpoint'].startswith('https://s3.') or not c['endpoint'].endswith('.backblazeb2.com'):
        raise ValueError('Expected a Backblaze HTTPS endpoint')
    if not 86400 <= c.get('unfinished_max_age_seconds', 86400) <= 604800:
        raise ValueError('Unfinished upload expiration must be between one and seven days')


def unfinished_inventory(client, c, now, apply):
    """Cancel stale camera-only uploads; count all remaining uploaded parts."""
    total, count, aborted, stale = 0, 0, 0, 0
    for page in client.get_paginator('list_multipart_uploads').paginate(Bucket=c['bucket'], Prefix=c['prefix']):
        for upload in page.get('Uploads', []):
            key = upload['Key']
            if not key.startswith(c['prefix']):
                raise ValueError('Unfinished upload is outside camera/')
            old = (now-upload['Initiated']).total_seconds() > c.get('unfinished_max_age_seconds', 86400)
            if old:
                stale += 1
                if apply:
                    try:
                        client.abort_multipart_upload(Bucket=c['bucket'], Key=key, UploadId=upload['UploadId'])
                    except Exception as exc:
                        if getattr(exc, 'response', {}).get('Error', {}).get('Code') != 'NoSuchUpload':
                            raise
                    aborted += 1
                    continue
            try:
                size = sum(part['Size'] for p in client.get_paginator('list_parts').paginate(
                    Bucket=c['bucket'], Key=key, UploadId=upload['UploadId']) for part in p.get('Parts', []))
            except Exception as exc:
                # Uploads may complete between list-uploads and list-parts.
                if getattr(exc, 'response', {}).get('Error', {}).get('Code') != 'NoSuchUpload':
                    raise
                continue
            count += 1
            total += size
    return {'unfinished_bytes': total, 'unfinished_uploads': count,
            'stale_uploads_found': stale, 'stale_uploads_aborted': aborted}


def inventory(client, c):
    result = []
    pages = client.get_paginator('list_object_versions').paginate(
        Bucket=c['bucket'], Prefix=c['prefix'])
    for page in pages:
        for kind in ('Versions', 'DeleteMarkers'):
            for obj in page.get(kind, []):
                if not obj['Key'].startswith(c['prefix']):
                    raise ValueError('Server returned an object outside camera/')
                if not obj.get('VersionId'):
                    raise ValueError('Cannot safely delete without a version ID')
                result.append({**obj, 'marker': kind == 'DeleteMarkers',
                               'Size': obj.get('Size', 0)})
    return result


def deletion_plan(objects, c, unfinished_bytes=0):
    total = sum(o['Size'] for o in objects) + unfinished_bytes
    if total <= c['limit_bytes']:
        return [], total
    selected = []
    # Group versions by key: remove every version of an expired clip so an old
    # version cannot reappear when its newer version is removed.
    groups = {}
    for obj in objects:
        groups.setdefault(obj['Key'], []).append(obj)
    ordered = sorted(groups.values(), key=lambda g: max(o['LastModified'] for o in g))
    for group in ordered:
        if total <= c['target_bytes']:
            break
        # Delete older versions first. If a request fails, a newer version stays.
        group = sorted(group, key=lambda o: o['LastModified'])
        selected.extend(group)
        total -= sum(o['Size'] for o in group)
    return selected, total


def run(client, c, apply=False):
    validate_config(c)
    unfinished = unfinished_inventory(client, c, datetime.now(timezone.utc), apply)
    objects = inventory(client, c)
    selected, predicted = deletion_plan(objects, c, unfinished['unfinished_bytes'])
    for obj in selected:
        if apply:
            client.delete_object(Bucket=c['bucket'], Key=obj['Key'],
                                 VersionId=obj['VersionId'])
    latest_by_camera = {}
    for o in objects:
        relative = o['Key'][len(c['prefix']):]
        camera_id = relative.split('/', 1)[0]
        if (not o['marker'] and o['Size'] > 0 and '/' in relative
                and not camera_id.startswith('_')
                and o['Key'].lower().endswith(('.mp4', '.h264', '.h265', '.264', '.265', '.mov', '.avi'))):
            latest_by_camera[camera_id] = max(o['LastModified'], latest_by_camera.get(camera_id, o['LastModified']))
    report = {
        'checked_at': datetime.now(timezone.utc).isoformat(),
        'bucket': c['bucket'], 'prefix': c['prefix'], 'applied': apply,
        'bytes_before': sum(o['Size'] for o in objects),
        'bytes_after_snapshot': predicted,
        'completed_version_bytes': predicted-unfinished['unfinished_bytes'],
        'limit_bytes': c['limit_bytes'], 'target_bytes': c['target_bytes'],
        **unfinished,
        'versions_selected': len(selected),
        'latest_by_camera': latest_by_camera,
        'latest_upload': max((o['LastModified'] for o in objects
                              if not o['marker'] and o['Size'] > 0
                              and not o['Key'].startswith('camera/_setup-check')
                              and o['Key'].lower().endswith(('.mp4', '.h264', '.h265', '.264', '.265', '.mov', '.avi'))),
                             default=None),
    }
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--config', required=True)
    p.add_argument('--apply', action='store_true')
    p.add_argument('--status-file')
    args = p.parse_args()
    c = json.loads(Path(args.config).read_text())
    validate_config(c)
    import boto3
    from botocore.config import Config
    client = boto3.client('s3', endpoint_url=c['endpoint'], region_name=c['region'],
                         config=Config(retries={'mode': 'standard', 'max_attempts': 5},
                                       request_checksum_calculation='when_required'))
    report = run(client, c, args.apply)
    serialized = json.dumps(report, default=str)
    if args.status_file:
        path = Path(args.status_file)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(serialized + '\n')
        temporary.chmod(0o600)
        os.replace(temporary, path)
    print(serialized)


if __name__ == '__main__':
    main()
