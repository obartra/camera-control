"""One notification per motion window; no footage or mail body leaves the server."""
import time
from urllib.parse import urlencode
from .db import connect
from .events import PRE_ROLL
from .health import send, state_set

MAX_AGE = 15 * 60


def recording_link(settings, camera_id, at):
    return settings.origin + '/#' + urlencode({'camera': camera_id, 'at': int(at)})


def notify_motion(settings, sender=send, now=None):
    if not settings.ntfy_url:
        return
    now = time.time() if now is None else now
    with connect(settings) as con:
        con.execute('DELETE FROM motion_notifications WHERE accepted<?', (now - 30 * 86400,))
        rows = con.execute('''SELECT e.* FROM motion_events e
            WHERE e.first_at BETWEEN ? AND ? AND NOT EXISTS (
                SELECT 1 FROM motion_notifications n WHERE n.camera_id=e.camera_id
                AND n.at BETWEEN e.first_at AND e.last_at)
            ORDER BY e.first_at LIMIT 12''', (now - MAX_AGE, now)).fetchall()
    allowed = {c['id'] for c in settings.cameras}
    for event in rows:
        if event['camera_id'] not in allowed:
            continue
        # Open pre-roll rather than the newest footage, even if clicked much later.
        link = recording_link(settings, event['camera_id'], event['first_at'] - PRE_ROLL)
        accepted = sender(settings.ntfy_url,
                          'Motion detected. Open the recording, starting five seconds before the alert. '
                          'Recent footage may still be uploading.', click=link)
        if accepted:
            with connect(settings) as con:
                con.execute('INSERT OR IGNORE INTO motion_notifications VALUES(?,?,?)',
                            (event['camera_id'], event['first_at'], now))
            state_set(settings, 'motion_notification_accepted', now)
