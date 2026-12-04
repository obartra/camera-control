"""Small per-user view preferences; never camera configuration."""
import json
from .db import connect


def listing(settings, username):
    with connect(settings) as con:
        return [json.loads(r[0]) for r in con.execute(
            'SELECT value FROM saved_views WHERE username=? ORDER BY name', (username,))]


def name_of(body):
    name = body.get('name') if isinstance(body, dict) else None
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or any(ord(c)<32 for c in name):
        raise ValueError('invalid_view_name')
    return name.strip()


def save(settings, username, body):
    name = name_of(body)
    ids = body.get('ids')
    allowed = {c['id'] for c in settings.cameras}
    if not isinstance(ids, list) or not 1 <= len(ids) <= 12 or any(not isinstance(i,str) or i not in allowed for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('choose_one_to_twelve_available_cameras')
    if body.get('layout') not in ('auto','side','stack','focus') or body.get('quality') not in ('original','economy'):
        raise ValueError('invalid_view_options')
    value = dict(name=name, ids=ids, layout=body['layout'], quality=body['quality'])
    with connect(settings) as con:
        con.execute('BEGIN IMMEDIATE')
        exists = con.execute('SELECT 1 FROM saved_views WHERE username=? AND name=?',(username,name)).fetchone()
        count = con.execute('SELECT COUNT(*) FROM saved_views WHERE username=?',(username,)).fetchone()[0]
        if not exists and count >= 20:
            raise ValueError('saved_view_limit_reached')
        con.execute('INSERT INTO saved_views VALUES(?,?,?) ON CONFLICT(username,name) DO UPDATE SET value=excluded.value',
                    (username,name,json.dumps(value)))
    return value


def remove(settings, username, body):
    name = name_of(body)
    with connect(settings) as con:
        con.execute('DELETE FROM saved_views WHERE username=? AND name=?',(username,name))
