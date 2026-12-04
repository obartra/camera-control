# Architecture and contracts

## Components

- Existing camera → FTPS/SFTPGo → private B2 camera prefixes: independently operated ingestion.
- B2 → read-only index worker → SQLite WAL metadata index.
- Browser → authenticated Flask/Gunicorn app → bounded ranged B2 reads.
- Existing retention job → read-only status report → shared-capacity display.
- Optional worker → notification service and independent liveness monitor.

The interface is JavaScript/CSS with locally bundled Web Awesome components, Lucide icons and HLS.js. `npm run build` reproducibly rebuilds the selected vendored dependencies; deployment requires no Node runtime. A single Gunicorn process with four threads serves requests. A separate worker runs indexing and health checks. There is no Redis, Postgres, cloud playback token in the browser, or runtime frontend build.

Resource limits in deploy templates are ceilings, not measured promises: web 256 MB, worker 192 MB, modest CPU quotas. They do not reserve memory or guarantee room alongside the upload container. Measure total RSS, swap and ingestion latency before public cutover on a 1 GB host. MP4 reads use at most 256 KiB and 256 requests per new object; original byte serving streams 64 KiB chunks. HLS preparation downloads bounded source files to private temporary disk and removes them after conversion. Large `mdat` and sample-index boxes are skipped. Unexpected metadata is flagged for inspection instead of triggering unbounded parsing.

## Index lifecycle

Each camera has a unique `camera/<id>/` prefix and explicit IANA timezone. A single OS file lock prevents overlapping index workers. Each bounded iteration handles at most four pages of 100 objects per camera, persisting a continuation token and scan generation after every page. A failed page leaves committed earlier pages intact. Only a successfully completed full scan marks unseen objects missing. Scans repeat rather than relying on filename ordering, so late uploads behind a previous key high-water mark are eventually found.

Unchanged ETag/size objects reuse parsed metadata only when the parser version and camera timezone also match. Fragmented MP4 duration is derived from track timing, fragment defaults and sample durations, including files with a zero initial movie duration. Newly completed objects wait 30 seconds before probing. MP4 headers provide duration; B2 modification time supplies upload freshness only. Filename dates provide recording start. The verified filename pattern is `Label_00_YYYYMMDDHHMMSS.mp4`. Other names with an unambiguous 14-digit start timestamp work; names without one are withheld from the timeline with an inspection warning.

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
| GET `/api/cameras/<id>/moment?date=...&time=...` | Resolve a local time without silently choosing a DST fold |
| GET `/api/follow?cameras=id,id` | Bounded latest-upload revision and suggested buffered start |
| POST `/api/playback` | Prepare a bounded UTC window for up to twelve cameras |
| GET/DELETE `/api/playback/<session>` | Poll or cancel preparation |
| GET `/api/playback/<session>/<playlist>.m3u8` | Authenticated stitched HLS manifest |
| GET `/api/playback/<session>/assets/<key>/<segment>` | Authenticated cached segment |
| GET/HEAD `/api/recordings/<id>/stream` | Authenticated byte-range MP4 |
| GET/HEAD `/api/recordings/<id>/download` | Exact original download |
| POST `/api/health/test-alert` | Explicit test send, limited to once per minute |

## Shared playback and preparation

An independent UTC clock drives up to twelve video elements. Neither camera is the master. Each clip maps wall-clock time to its position in the backend playlist; file boundaries remain inside HLS, with discontinuities when needed. Timestamp alignment is approximate, not frame-accurate evidence synchronization: camera clock errors still matter.

One shared play/pause, speed, volume and audio-source selector control all selected panes. A camera gap shows an overlay, pauses that pane and lets the clock and any other camera continue. A covered stream that buffers freezes the clock and all covered videos until ready. Drift beyond 350 ms is corrected. Offline and hidden-tab transitions pause playback; reconnection preserves the chosen time and asks for Play. Automatic, two-column, stacked and focus layouts do not reload media. Selection changes rebuild panes at the same UTC time. Named presets store selection/order, focused camera, layout and quality in localStorage, scoped to username and browser origin; up to 20 views, with no cross-device synchronization.

Preparation is serialized in one background worker and one FFmpeg process. The web server must use **one Gunicorn process**, because preparation sessions and cache pins are process-local. The worker indexes independently. Sessions last ten minutes, with two sessions per browser tab (current and prefetch), two tabs and four sessions maximum. Replacements only cancel the requesting tab's sessions; all tabs still share the same serialized preparation worker and cache ceiling. Hidden follow tabs do not start preparation; page exit releases its sessions. Each request covers 120 seconds for one/two cameras, or 30 seconds for larger groups, and up to 32 intersecting files per camera. A file can extend beyond that window. Cached H.264/economy clips can be reused after a seek; a HEAD/ETag check still verifies their sources. Prefetch starts 30 seconds before a window boundary. Crossing windows reattaches a prepared playlist and can rebuffer; the implementation does not promise seamless playback under every network condition.

Original-quality H.264 video is stream-copied into MPEG-TS HLS; audio is normalized to AAC. Other video codecs are converted only for the requested window. Low-bandwidth mode converts a whole clip of at most ten minutes to H.264, maximum 480 pixels high, 12 fps and a 700 kbit/s video rate target, with 64 kbit/s AAC. It is explicit selection, not automatic adaptive streaming. Whole-clip conversion allows cached reuse across seeks but adds first-use latency. For three or more cameras, only overlapping keyframe-aligned H.264 segments are retained; other codecs/economy mode convert the requested window. Whole source files are still downloaded and H.264 is temporarily remuxed before trimming, so adjacent windows may repeat source downloads. This bounds retained disk use but increases storage requests/transfer and preparation cost. No output is uploaded to B2.

Limits: 256 MB per source; 256 MB per converted file; 512 MB persistent derivative cache; a 120-second preparation deadline (300 seconds for larger groups); one FFmpeg thread; disk headroom check; obsolete work cancellation; LRU eviction of unpinned derivatives. Temporary source/output space is additional to the cache ceiling. HLS.js targets at most 16 MB per stream and 96 MB across selected streams, with shorter buffers for groups over four. These are HLS.js buffer targets, not a total browser-memory bound; native HLS manages its own buffers. These bounds protect ingestion but are not proof that a 1 GB server can sustain every real recording; benchmark before cutover. Original downloads remain available when preparation cannot fit its limits.

## Following new uploads

See [Follow latest uploads](live-view.md). A separate client controller polls the authenticated index every ten seconds, preserves play intent at the upload edge, rebuilds stale finite playlists when recordings arrive and keeps the UTC position. Explicit pause is respected; manual seeking exits following. Upload/indexing delay is visible and no camera connection is added.
