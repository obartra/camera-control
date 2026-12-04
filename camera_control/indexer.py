import fcntl
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from .db import connect
from .media import probe_mp4, recording_start, ProbeError, ProbeLimit
from .storage import MissingObject, ObjectChanged, StoreUnavailable


def save_recording(settings, cid, generation, update):
    obj, start, end, duration, codec, status, reason, note = update
    with connect(settings) as con:
        con.execute(
            """INSERT INTO recordings(camera_id,object_key,etag,size,uploaded,start,end,
            duration,codec,status,reason,generation,timestamp_note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(object_key) DO UPDATE SET etag=excluded.etag,size=excluded.size,
            uploaded=excluded.uploaded,start=excluded.start,end=excluded.end,duration=excluded.duration,
            codec=excluded.codec,status=excluded.status,reason=excluded.reason,
            generation=excluded.generation,timestamp_note=excluded.timestamp_note""",
            (
                cid,
                obj.key,
                obj.etag,
                obj.size,
                obj.uploaded,
                start,
                end,
                duration,
                codec,
                status,
                reason,
                generation,
                note,
            ),
        )


def index_camera(settings, store, camera, now):
    cid = camera["id"]
    probe_identity = "2:" + camera["timezone"]
    with connect(settings) as con:
        version = con.execute(
            "SELECT value FROM state WHERE key=?", ("probe:" + cid,)
        ).fetchone()
        current_probe = version and version[0] == probe_identity
        scan = con.execute("SELECT * FROM scans WHERE camera_id=?", (cid,)).fetchone()
        generation = scan["generation"] if scan and scan["cursor"] else uuid.uuid4().hex
        cursor = scan["cursor"] if scan else None
        completed = scan["completed"] if scan else None
        scan_probe = con.execute(
            "SELECT value FROM state WHERE key=?", ("scan-probe:" + cid,)
        ).fetchone()
        if cursor and (not scan_probe or scan_probe[0] != probe_identity):
            # A resumed scan may contain pages parsed by an older implementation.
            cursor, generation = None, uuid.uuid4().hex
        con.execute(
            "INSERT INTO state VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("scan-probe:" + cid, probe_identity),
        )
    for _ in range(settings.scan_pages):
        objects, next_cursor = store.page(camera["prefix"], cursor)
        # Publish each finished probe immediately; remote metadata can take seconds.
        # Prefer recent objects within this bounded storage page.
        def process(obj):
            if not obj.size or not obj.key.lower().endswith(".mp4"):
                return
            with connect(settings) as con:
                old = con.execute(
                    "SELECT * FROM recordings WHERE object_key=?", (obj.key,)
                ).fetchone()
            if (
                old
                and current_probe
                and old["etag"] == obj.etag
                and old["size"] == obj.size
                and old["status"] not in {"incomplete", "missing"}
            ):
                save_recording(
                    settings,
                    cid,
                    generation,
                    (
                        obj,
                        old["start"],
                        old["end"],
                        old["duration"],
                        old["codec"],
                        old["status"],
                        old["reason"],
                        old["timestamp_note"],
                    ),
                )
                return
            start = end = duration = codec = note = None
            status, reason = "ready", None
            if now - obj.uploaded < 30:
                status, reason = "incomplete", "Waiting for upload to settle"
            else:
                try:
                    duration, codec = probe_mp4(store, obj, settings.probe_bytes)
                    try:
                        start, note = recording_start(
                            obj.key, camera["timezone"], obj.uploaded, duration
                        )
                        end = start + duration
                    except ValueError as exc:
                        status, reason = "timestamp_unknown", str(exc)
                except ProbeLimit:
                    status, reason = "unindexed", "Metadata exceeds safe probe limits"
                except ProbeError:
                    status, reason = "corrupt", "MP4 timing could not be read"
                except (MissingObject, ObjectChanged):
                    status, reason = "incomplete", "Object changed during indexing"
            save_recording(
                settings,
                cid,
                generation,
                (obj, start, end, duration, codec, status, reason, note),
            )
        ordered = sorted(objects, key=lambda item: item.uploaded, reverse=True)
        if settings.backend == "b2":
            # Latency dominates bounded range probes. Four in flight keep the
            # initial archive usable without unbounded threads or downloads.
            with ThreadPoolExecutor(max_workers=4) as executor:
                list(executor.map(process, ordered))
        else:
            for obj in ordered:
                process(obj)
        with connect(settings) as con:
            if not next_cursor:
                con.execute(
                    "UPDATE recordings SET status='missing',reason='No longer in storage' WHERE camera_id=? AND generation<>?",
                    (cid, generation),
                )
                completed = now
                con.execute(
                    "INSERT INTO state VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    ("probe:" + cid, probe_identity),
                )
            con.execute(
                """INSERT INTO scans VALUES(?,?,?,?,?,NULL) ON CONFLICT(camera_id) DO UPDATE SET
                generation=excluded.generation,cursor=excluded.cursor,completed=excluded.completed,
                updated=excluded.updated,error=NULL""",
                (cid, generation, next_cursor, completed, now),
            )
        if not next_cursor:
            break
        cursor = next_cursor


def run_index(settings, store, now=None):
    now = now or time.time()
    with (settings.data_dir / "index.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        for camera in settings.cameras:
            try:
                index_camera(settings, store, camera, now)
            except StoreUnavailable:
                with connect(settings) as con:
                    con.execute(
                        """INSERT INTO scans VALUES(?,?,NULL,NULL,?,?)
                        ON CONFLICT(camera_id) DO UPDATE SET error=excluded.error""",
                        (
                            camera["id"],
                            uuid.uuid4().hex,
                            now,
                            "Storage could not be reached",
                        ),
                    )
        return True
