import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);
INSERT INTO schema_version SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM schema_version);
CREATE TABLE IF NOT EXISTS recordings(
 id INTEGER PRIMARY KEY, camera_id TEXT NOT NULL, object_key TEXT NOT NULL UNIQUE,
 etag TEXT NOT NULL, size INTEGER NOT NULL, uploaded REAL NOT NULL,
 start REAL, end REAL, duration REAL, codec TEXT, status TEXT NOT NULL,
 reason TEXT, generation TEXT NOT NULL, timestamp_note TEXT
);
CREATE INDEX IF NOT EXISTS timeline_idx ON recordings(camera_id,status,start,end);
CREATE TABLE IF NOT EXISTS scans(camera_id TEXT PRIMARY KEY, generation TEXT NOT NULL,
 cursor TEXT, completed REAL, updated REAL, error TEXT);
CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, username TEXT NOT NULL,
 expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS login_attempts(address TEXT PRIMARY KEY, count INTEGER NOT NULL,
 window_start REAL NOT NULL);
CREATE TABLE IF NOT EXISTS oauth_states(state_hash TEXT PRIMARY KEY, browser_hash TEXT NOT NULL,
 nonce TEXT NOT NULL, verifier TEXT NOT NULL, expires REAL NOT NULL, client_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS motion_events(
 id INTEGER PRIMARY KEY, camera_id TEXT NOT NULL, first_at REAL NOT NULL, last_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS motion_event_camera ON motion_events(camera_id,first_at,last_at);
CREATE TABLE IF NOT EXISTS motion_signals(
 camera_id TEXT NOT NULL, signal_id TEXT NOT NULL, at REAL NOT NULL,
 event_id INTEGER NOT NULL REFERENCES motion_events(id), PRIMARY KEY(camera_id,signal_id)
);
CREATE INDEX IF NOT EXISTS motion_signal_time ON motion_signals(camera_id,at);
CREATE TABLE IF NOT EXISTS event_clips(
 event_id INTEGER PRIMARY KEY REFERENCES motion_events(id) ON DELETE CASCADE,
 first_at REAL NOT NULL, last_at REAL NOT NULL, state TEXT NOT NULL,
 filename TEXT, bytes INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
 expires REAL NOT NULL DEFAULT 0, retry_after REAL NOT NULL DEFAULT 0, error TEXT
);
CREATE TABLE IF NOT EXISTS motion_notifications(
 camera_id TEXT NOT NULL, at REAL NOT NULL, accepted REAL NOT NULL,
 PRIMARY KEY(camera_id,at)
);
CREATE TABLE IF NOT EXISTS motion_reviews(
 username TEXT NOT NULL, camera_id TEXT NOT NULL, signal_id TEXT NOT NULL,
 reviewed_at REAL NOT NULL, PRIMARY KEY(username,camera_id,signal_id)
);
CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS saved_views(
 username TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL,
 PRIMARY KEY(username,name)
);
CREATE TABLE IF NOT EXISTS alerts(key TEXT PRIMARY KEY, active INTEGER NOT NULL,
 notified INTEGER NOT NULL DEFAULT 0, changed REAL NOT NULL);
"""


@contextmanager
def connect(settings):
    con = sqlite3.connect(settings.db_path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("PRAGMA cache_size=-2048")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def initialize(settings):
    settings.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with connect(settings) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA journal_size_limit=16777216")
        con.executescript(SCHEMA)
        version = con.execute("SELECT version FROM schema_version").fetchone()[0]
        if version != 1:
            raise RuntimeError("Unsupported database schema")
    settings.db_path.chmod(0o600)
