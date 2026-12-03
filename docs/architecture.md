# Architecture and contracts

## Components

- Existing camera → FTPS/SFTPGo → private B2 camera prefixes: independently operated ingestion.
- B2 → read-only index worker → SQLite WAL metadata index.
- Browser → authenticated Flask/Gunicorn app → bounded ranged B2 reads.
- Existing retention job → read-only status report → shared-capacity display.
- Optional worker → notification service and independent liveness monitor.

The interface is buildless JavaScript/CSS. A single Gunicorn process with four threads serves requests. A separate worker runs indexing and health checks. There is no Redis, Postgres, cloud playback token in the browser, or runtime frontend build.

Resource limits in deploy templates are ceilings, not measured promises: web 256 MB, worker 192 MB, modest CPU quotas. They do not reserve memory or guarantee room alongside the upload container. Measure total RSS, swap and ingestion latency before public cutover on a 1 GB host. MP4 reads use at most 256 KiB and 256 requests per new object; playback streams 64 KiB chunks without full-file downloads. Large `mdat` and sample-index boxes are skipped. Unexpected metadata is flagged for inspection instead of triggering unbounded parsing.

## Index lifecycle

Each camera has a unique `camera/<id>/` prefix and explicit IANA timezone. A single OS file lock prevents overlapping index workers. Each bounded iteration handles at most four pages of 100 objects per camera, persisting a continuation token and scan generation after every page. A failed page leaves committed earlier pages intact. Only a successfully completed full scan marks unseen objects missing. Scans repeat rather than relying on filename ordering, so late uploads behind a previous key high-water mark are eventually found.

Unchanged ETag/size objects reuse parsed metadata. Newly completed objects wait 30 seconds before probing. MP4 headers provide duration; B2 modification time supplies upload freshness only. Filename dates provide recording start. The verified filename pattern is `Label_00_YYYYMMDDHHMMSS.mp4`. Other names with an unambiguous 14-digit start timestamp work; names without one are withheld from the timeline with an inspection warning.

States: `ready`, `incomplete`, `corrupt` (header parse failed), `timestamp_unknown`, `unindexed` (safe parsing limit), `missing`. This classification is metadata only, not a storage move or destructive quarantine. A codec name is reported but browser decode support is not guaranteed. Schema version 1 is initialized idempotently; unknown schema versions are refused. Future migrations must be explicit and backed up.

The index covers visible current objects. It is **not** a billable all-version inventory. Storage usage comes from the legacy report after validating bucket, prefix and applied status. When that report is absent, the UI labels indexed current bytes as incomplete accounting. The 100 GB shared cap remains enforced by the existing cleanup (trigger above 100,000,000,000 bytes; reduce toward 95,000,000,000). Active uploads and cleanup intervals can temporarily exceed the target.

## Time and playback

API times are UTC epoch seconds. Day endpoints compute local midnight to next local midnight, including DST. Nonexistent spring-forward times are rejected. An ambiguous autumn time is accepted only when exactly one fold is consistent with completion within 10 minutes of upload (allowing 120 seconds skew); it retains an explicit inference label. Delayed uploads that do not resolve this ambiguity require investigation. Never silently choose a fold or infer a recording time from upload time.

Coverage merges overlapping clips. Gaps represent absence of indexed footage, not a confirmed camera outage or motion event. Future time is not hatched as missing. Motion mode says “No event recording”; silence alone does not trigger its upload outage check. There is no synthetic motion analysis.

Byte serving supports GET/HEAD, single normal/open/suffix ranges, If-Range ETag behavior, 206 and 416 responses, and original attachment downloads. Multi-range requests return 416. Each request heads the object and checks its indexed ETag; reads use If-Match. Missing or replaced recordings produce explicit 410/409 responses. A deletion or network loss after headers have already been sent can only truncate the stream; it cannot retroactively become a JSON 410. The player then displays a playback error. Session validity is checked while streaming; already buffered bytes cannot be withdrawn.

## Health and recovery

“No recent completed uploads” uses each camera's original ready-object upload times. New cameras remain in “awaiting first valid recording” until proven. Other cameras, reindexing and generated derivatives cannot clear that camera's issue.

The worker checks index freshness, reporting freshness, disk usage, optional FTP listener and public certificate. A listening FTP port does not prove credentials or end-to-end delivery; actual camera uploads supply stronger evidence. Certificate expiry warns below 24 hours, appropriate to short-lived certificates rather than a permanently-firing 14-day threshold.

Alerts persist transition and successful-send state in SQLite. Unchanged successfully notified issues stay quiet; failed notifications retry. Recovery sends once. `worker --notify` explicitly enables outbound sends. The app's test button reports only service acceptance; the owner must confirm the push appeared on the phone.

A configured external heartbeat is liveness, separate from camera health: it is sent after completed worker checks even if a camera issue exists. Its service must be hosted independently, configured to alert on missed check-ins, and tested with the whole bridge unavailable. The app cannot notify from a dead host. No software here can recover a powered-off home gateway or camera. Camera/router reboots and automated configuration changes are deliberately absent.

## API

All `/api/*` routes except login require an opaque authenticated session. Same-origin validation is mandatory for POST.

| Route | Purpose |
| --- | --- |
| POST `/api/auth/login` | Create a session, rate limited |
| POST `/api/auth/logout` | Revoke session |
| GET `/api/auth/me` | Session identity and demo flag |
| GET `/api/status` | Cameras, shared-capacity report, health and notification state |
| GET `/api/cameras/<id>/days` | Available recording dates in the camera timezone |
| GET `/api/cameras/<id>/timeline?date=YYYY-MM-DD&tz=IANA` | Clips, gaps, exact day bounds, covered duration |
| GET/HEAD `/api/recordings/<id>/stream` | Authenticated byte-range MP4 |
| GET/HEAD `/api/recordings/<id>/download` | Exact original download |
| POST `/api/health/test-alert` | Explicit test send, limited to once per minute |

## Synchronized comparison

The optional sync view renders the active camera and one selected comparison camera. Both query the same UTC day window even if their configured camera timezones differ. The main camera controls play/pause, seek and speed; the comparison camera is muted. Each comparison frame is located by its recording timestamp and clip offset, not by clip index or filename order. Drift beyond 350 ms is corrected on playback updates. This is approximate timestamp synchronization, not frame-accurate evidence synchronization: inaccurate camera clocks and network/decoder delays still matter.

Missing comparison footage gets an explicit overlay, rather than holding an old frame as if it were current. If the main camera has a gap, its existing explicit pause/jump behavior governs the shared playback. Scrubbing to a gap still shows the comparison camera's frame if available. Switching off sync releases its video source. Two decoders/streams is the initial hard bound; a larger grid requires measurement and an intentional resource-policy change. No transcoding or additional footage storage is needed.
