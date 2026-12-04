import argparse
import getpass
import json
import os
import time
import threading
import sys
from concurrent.futures import ThreadPoolExecutor
from .auth import set_password
from .config import Settings
from .db import initialize
from .health import status, notify_changes
from .indexer import run_index
from .storage import make_store


def run_worker(settings, store, notify=False, stop=None):
    """Keep health checks timely even during a slow initial archive scan."""
    stop = stop or threading.Event()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="index") as executor:
        pending = None
        while not stop.is_set():
            started = time.monotonic()
            from .events import drain_spool
            drain_spool(settings)
            if pending is None or pending.done():
                if pending is not None:
                    pending.result()  # Let service supervision handle unexpected failures.
                pending = executor.submit(run_index, settings, store)
            report = status(settings, infrastructure=True)
            if notify:
                notify_changes(settings, report)
                from .motion_notifications import notify_motion
                notify_motion(settings)
            stop.wait(max(5, 60 - (time.monotonic() - started)))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(
        description="Camera archive viewer. No storage mutation commands."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser(
        "user", help="Set a local viewer password; revokes its existing sessions"
    )
    p.add_argument("username")
    sub.add_parser(
        "index", help="Index completed recordings, read-only against storage"
    )
    p = sub.add_parser("worker", help="Run bounded indexing and health checks")
    p.add_argument(
        "--notify",
        action="store_true",
        help="Enable configured outbound alerts and heartbeat",
    )
    sub.add_parser("status", help="Show non-secret health summary")
    sub.add_parser("motion", help="Ingest one trusted motion signal as JSON on stdin (camera, id, at). Does not connect an alert source.")
    p = sub.add_parser("serve", help="Loopback development server only")
    p.add_argument("--port", type=int, default=8091)
    args = parser.parse_args()
    settings = Settings.from_env()
    initialize(settings)
    if args.command == "motion":
        from .events import ingest
        signal = json.loads(sys.stdin.read(4097))
        eid = ingest(settings, signal.get("camera"), signal.get("id"), signal.get("at"))
        print(json.dumps({"event": eid}))
    elif args.command == "user":
        password = getpass.getpass("New password (12+ characters): ")
        if password != getpass.getpass("Repeat password: "):
            parser.error("Passwords do not match")
        set_password(settings, args.username, password)
        print("Viewer password saved; prior sessions revoked.")
    elif args.command == "status":
        print(json.dumps(status(settings), indent=2))
    elif args.command == "serve":
        from .web import create_app

        create_app(settings).run(
            host="127.0.0.1", port=args.port, debug=False, threaded=True
        )
    else:
        store = make_store(settings)
        if args.command == "index":
            run_index(settings, store)
        else:
            run_worker(settings, store, args.notify)


if __name__ == "__main__":
    main()
