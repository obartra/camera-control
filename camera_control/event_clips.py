"""Automatic, bounded local event copies. Original object storage stays read-only."""
import os
import re
import threading
import time
from .db import connect
from .events import PRE_ROLL, QUIET_WINDOW
from .exports import MAX_SECONDS

MAX_SAVED_BYTES = 1_000_000_000
MAX_AGE = 7 * 86400


class EventClips:
    def __init__(self, settings, exports):
        self.settings, self.exports = settings, exports
        self.root = settings.data_dir / 'event-clips'
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.loop, daemon=True, name='event-clips')
        self.thread.start()

    def loop(self):
        while not self.stop.wait(30):
            try:
                self.tick()
            except Exception:
                # Retry without printing private source paths or credentials.
                self.stop.wait(60)

    def prune(self, now, reserve=0):
        with self.lock, connect(self.settings) as con:
            rows = con.execute("SELECT * FROM event_clips WHERE filename IS NOT NULL ORDER BY created").fetchall()
            total = sum(r['bytes'] for r in rows)
            for r in rows:
                if r['expires'] <= now or total+reserve > MAX_SAVED_BYTES:
                    if r['filename'] and re.fullmatch(r'[a-f0-9]{32}\.mp4',r['filename']):
                        (self.root/r['filename']).unlink(missing_ok=True)
                    total -= r['bytes']
                    con.execute("UPDATE event_clips SET state=CASE WHEN state='ready' THEN 'expired' ELSE state END,filename=NULL,bytes=0 WHERE event_id=?",(r['event_id'],))
            referenced={r[0] for r in con.execute('SELECT filename FROM event_clips WHERE filename IS NOT NULL')}
            for p in self.root.glob('*.mp4'):
                if p.name not in referenced:
                    p.unlink()  # Orphaned derivative after a merge/crash, never an original.

    def metadata(self, event_id):
        with connect(self.settings) as con:
            r=con.execute('SELECT state,bytes,created,expires,error,first_at,last_at FROM event_clips WHERE event_id=?',(event_id,)).fetchone()
        return dict(r) if r else None

    def open(self, event_id):
        with self.lock, connect(self.settings) as con:
            r=con.execute("SELECT c.* FROM event_clips c JOIN motion_events e ON e.id=c.event_id WHERE c.event_id=? AND c.state='ready' AND c.first_at=e.first_at AND c.last_at=e.last_at",(event_id,)).fetchone()
            if not r or r['expires'] <= time.time() or not re.fullmatch(r'[a-f0-9]{32}\.mp4',r['filename'] or ''):
                return None
            try:return (self.root/r['filename']).open('rb')
            except FileNotFoundError:return None

    def tick(self, now=None):
        now=time.time() if now is None else now
        self.prune(now)
        with connect(self.settings) as con:
            # A quiet-minute grace lets late alerts merge before producing a copy.
            row=con.execute("""SELECT e.* FROM motion_events e LEFT JOIN event_clips c ON c.event_id=e.id
                WHERE e.last_at+?<? AND e.last_at>? AND
                (c.event_id IS NULL OR c.first_at<>e.first_at OR c.last_at<>e.last_at OR
                 (c.state IN ('waiting','preparing','failed') AND c.retry_after<?))
                ORDER BY e.last_at LIMIT 1""",(QUIET_WINDOW+60,now,now-86400,now)).fetchone()
        if not row:return
        if self.exports.thread and self.exports.thread.is_alive():return
        worker=self.exports.playback.worker
        if worker and worker.is_alive():return  # Interactive preparation takes priority.
        row=dict(row);start=row['first_at']-PRE_ROLL;end=row['last_at']+QUIET_WINDOW
        state='waiting';error=None
        if end-start > MAX_SECONDS:
            state='too_long';error='Choose a range up to 30 minutes for this extended event'
        with connect(self.settings) as con:
            con.execute("""INSERT INTO event_clips(event_id,first_at,last_at,state,created,retry_after,error)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(event_id) DO UPDATE SET
                first_at=excluded.first_at,last_at=excluded.last_at,state=excluded.state,
                retry_after=excluded.retry_after,error=excluded.error""",
                (row['id'],row['first_at'],row['last_at'],state,now,now+300,error))
        if state=='too_long':return
        try:job=self.exports.create(row['camera_id'],start,end)
        except ValueError:return  # Usually the post-roll recording has not finished uploading.
        with connect(self.settings) as con:
            con.execute("UPDATE event_clips SET state='preparing' WHERE event_id=?",(row['id'],))
        self.exports.thread.join(timeout=1250)
        with self.exports.lock:
            job=self.exports.get(job['id'])
            if not job or job['state']!='ready':
                with connect(self.settings) as con:
                    con.execute("UPDATE event_clips SET state='failed',error='Automatic clip preparation failed; retrying',retry_after=? WHERE event_id=?",(now+600,row['id']))
                return
            self.prune(time.time(),job['bytes'])
            filename=job['id']+'.mp4';source=self.exports.path(job['id'])
            with self.lock:
                target=self.root/filename
                if not target.exists():os.link(source,target)
                with connect(self.settings) as con:
                    con.execute("""UPDATE event_clips SET state='ready',filename=?,bytes=?,created=?,expires=?,error=NULL
                        WHERE event_id=? AND first_at=? AND last_at=?""",
                        (filename,job['bytes'],time.time(),time.time()+MAX_AGE,row['id'],row['first_at'],row['last_at']))
