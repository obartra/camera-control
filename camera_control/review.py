"""Per-account review receipts for individual motion signals, never footage copies."""
import math
import time
from .db import connect
from .events import recording_parts, PRE_ROLL, QUIET_WINDOW

DAYS = 7
PAGE_SIZE = 100


def listing(settings, username, scope='new', cursor='', summary=False, now=None):
    now = time.time() if now is None else now
    if scope not in {'new', 'all'}:
        raise ValueError('invalid_review_scope')
    after, rowid = 0, 0
    if cursor:
        try:
            stamp, key = cursor.split(':')
            after, rowid = float(stamp), int(key)
            if not math.isfinite(after) or after < 0 or rowid < 0:
                raise ValueError()
        except (ValueError, AttributeError):
            raise ValueError('invalid_review_cursor') from None
    cameras = {c['id']: c for c in settings.cameras}
    marks = ','.join('?' for _ in cameras)
    base = f'''FROM motion_signals s JOIN motion_events e ON e.id=s.event_id
        LEFT JOIN event_clips c ON c.event_id=e.id
        LEFT JOIN motion_reviews r ON r.camera_id=s.camera_id AND r.signal_id=s.signal_id AND r.username=?
        WHERE s.at>=? AND s.at<=? AND s.camera_id IN ({marks})'''
    params = [username, now-DAYS*86400, now, *cameras]
    with connect(settings) as con:
        total = con.execute('SELECT COUNT(*) '+base+' AND r.signal_id IS NULL', params).fetchone()[0]
        if summary:
            return dict(new_count=total, days=DAYS)
        unread = ' AND r.signal_id IS NULL' if scope == 'new' else ''
        rows = con.execute('''SELECT s.rowid AS key,s.*,c.filename,e.first_at,e.last_at,r.reviewed_at,
                           (c.state='ready' AND c.expires>? AND c.first_at=e.first_at AND c.last_at=e.last_at) AS saved '''+base+unread+
                           ' AND (s.at>? OR (s.at=? AND s.rowid>?)) ORDER BY s.at,s.rowid LIMIT ?',
                           [now, *params, after, after, rowid, PAGE_SIZE+1]).fetchall()
    items = []
    for row in rows[:PAGE_SIZE]:
        camera = cameras[row['camera_id']]
        start, end = row['at']-.5, row['at']+2.5
        try:
            recording_parts(settings, row['camera_id'], start, end)
            state = 'available'
        except ValueError:
            state = 'unavailable'
        from .review_previews import preview_key, ready_path
        key = preview_key(row)
        preview = ready_path(settings,key,now)
        if preview: state = 'available'
        items.append(dict(preview_url=f'/api/review/preview/{key}.mp4' if preview else None, camera=row['camera_id'], signal_id=row['signal_id'], at=row['at'],
                          name=camera['name'], timezone=camera['timezone'], start=start, end=end,
                          event_id=row['event_id'], event_start=row['first_at']-PRE_ROLL,
                          event_end=row['last_at']+QUIET_WINDOW, state=state,
                          saved_clip=bool(row['saved']),
                          reviewed=row['reviewed_at'] is not None))
    last = rows[PAGE_SIZE-1] if len(rows)>PAGE_SIZE else None
    return dict(items=items, next_cursor=f"{last['at']}:{last['key']}" if last else None,
                new_count=total, days=DAYS)


def mark(settings, username, body, now=None, undo=False):
    now = time.time() if now is None else now
    if not isinstance(body, dict) or not isinstance(body.get('camera'), str) or not isinstance(body.get('signal_id'), str):
        raise ValueError('invalid_review')
    cid, signal = body['camera'], body['signal_id']
    if cid not in {c['id'] for c in settings.cameras} or not 1 <= len(signal) <= 128:
        raise ValueError('invalid_review')
    with connect(settings) as con:
        exists = con.execute('SELECT 1 FROM motion_signals WHERE camera_id=? AND signal_id=? AND at>=? AND at<=?',
                             (cid, signal, now-DAYS*86400, now)).fetchone()
        if not exists:
            raise ValueError('review_signal_expired')
        if undo:
            con.execute('DELETE FROM motion_reviews WHERE username=? AND camera_id=? AND signal_id=?',(username,cid,signal))
            return
        con.execute('INSERT INTO motion_reviews VALUES(?,?,?,?) ON CONFLICT(username,camera_id,signal_id) DO NOTHING',
                    (username,cid,signal,now))
        con.execute('DELETE FROM motion_reviews WHERE reviewed_at<?', (now-30*86400,))
