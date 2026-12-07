# Storage and notifications

## Shared rolling storage

Run `scripts/maintenance/retention.py` as a separate maintenance identity with a key limited to the camera bucket and `camera/` prefix. The viewer remains read-only. The script defaults to a dry run; `--apply` is required for mutation. Supply an operator-owned JSON configuration with `bucket`, `prefix`, `endpoint`, `region`, `limit_bytes` and `target_bytes`. Optional `unfinished_max_age_seconds` defaults to 86400 and is constrained to one through seven days.

Every two minutes, the deployed timer inventories all file versions and uploaded multipart parts. Above 100,000,000,000 bytes it removes the oldest uploaded file groups until the snapshot reaches 95,000,000,000 bytes. It removes all versions of an expired filename, preventing an old version from resurfacing. The pool is shared across cameras; there are no per-camera reservations.

Unfinished uploads older than 24 hours are cancelled. Recent uploads are preserved. Listing and completion can race, so a disappeared multipart upload is treated as completed/cancelled, while other storage errors fail the run. The next run inventories again. Reports are written atomically only after successful work; a failed cleanup leaves an older timestamp that health checks flag.

This is a soft capacity target, not a billing ceiling. Incoming uploads and listing snapshots can briefly exceed it. Local playback/export caches occupy separately bounded server disk. Event metadata does not pin original recordings. When automatic event copies are enabled, they have a separate local retention window described below. Download important clips to keep them permanently.

Tests cover pagination, global ordering, multiple versions, namespace rejection, dry runs, deletion failure, partial-upload accounting and stale-versus-active upload handling.

## Phone alerts

Set private `NTFY_URL`, start `camera-control worker --notify`, and retire the old notification sender after the handoff so there is one owner. The receiver is unrelated: camera email alerts come in; ntfy service-health alerts go out.

In **Health & storage → Set up phone alerts**, obtain the private server/topic. Subscribe in the ntfy phone app, allow notifications, then use **Send a test notification**. Only a human confirmation on the phone establishes end-to-end delivery. Treat the topic as a secret; anyone with an unprotected ntfy topic can read or publish to it. Do not send images, credentials, addresses or other sensitive material in alert bodies.

Connection and freshness issues must persist for five minutes before a phone alert; recovery must stay healthy for two minutes. Brief interruptions send neither an outage nor a recovery notification. The app still shows current health immediately. Disk, capacity, certificate and other non-connection warnings remain immediate. Motion notifications are unchanged. Failure and recovery transitions are deduplicated. Failed deliveries are retried by subsequent worker cycles. Check upload freshness per camera, indexing, cleanup age/capacity, server disk, FTP listener, certificate expiry, receiver heartbeat and the independent checker. Upload silence does not prove that the camera itself is offline.

## Independent outage checks

The optional `Independent archive monitor` GitHub workflow runs approximately every ten minutes on the default branch. Configure repository Actions secrets:

- `CAMERA_MONITOR_URL`: the HTTPS origin followed by `/monitor/health`.
- `CAMERA_MONITOR_TOKEN`: a random 256-bit URL-safe secret matching server `MONITOR_TOKEN`.
- `CAMERA_NTFY_URL`: the private notification destination.

This separate bearer credential exposes only web/background liveness. It cannot authenticate to the archive API, read recordings, or access camera settings. The workflow never runs on pull requests, does not print private responses, retries a failed probe, and requires at least two failed scheduled checks spanning ten minutes before sending an outage notification. A successful check sends recovery only for an announced outage. Its cache stores debounce timestamps and the last announced state; cache eviction restarts the grace period and can cause a later repeat alert. Pin action versions and review changes to this workflow before merging.

Run the workflow manually with `send_test=true` and confirm receipt. Simulate transitions in tests instead of stopping a production service. GitHub schedules can be delayed or disabled after repository inactivity; this is best-effort monitoring rather than an uptime SLA. Each authenticated check registers its arrival. The on-server monitor warns if none arrives for 60 minutes (plus the five-minute notification grace period). GitHub/ntfy/network failures can still affect delivery.

## Motion notifications and recording links

With `worker --notify` and `NTFY_URL` configured, a received motion event sends one
notification per grouped event. Repeated alerts extending the same window and
late alerts joining existing windows do not send duplicates. Failed submissions
retry on later worker cycles for up to fifteen minutes after the first alert;
older events are not replayed as a notification backlog. The worker normally
checks once a minute. A crash between remote acceptance and the local receipt
can cause a duplicate; ntfy acceptance still does not prove phone delivery.

The notification click URL opens `/#camera=<id>&at=<UTC-seconds>`, starting five
seconds before the first alert. No credential is embedded; normal sign-in and
email allowlisting still apply. A short-lived browser-session bookmark preserves
the target during Google sign-in. Playback opens paused at the requested time,
not at the latest recording. If the file is still uploading, the timeline checks
for it every minute; gaps or expired recordings are shown as unavailable.

Motion email reception, event storage, clip preparation and outbound notifications
are distinct stages. Reolink push notifications alone do not reach this service.
Service-health notifications do not correspond to a footage timestamp.

## Camera email alerts

Use the isolated `camera_control.mail_receiver` service with its own non-login user and private environment. It requires implicit TLS, one exact sender/recipient identity and a 48-character random password. Text-only emails, bounded sizes/rates/connections, no relay, no outbound connections, and no access to viewer/storage credentials are intentional restrictions.

Configure the camera for text-only motion alerts, ideally at 30-second intervals. Test delivery, then verify a real alert's timestamp and grouping before setting `motion_source=email`. A test email is recorded as a transport test and never creates an event. Camera push notifications alone do not reach this service. Receiver liveness is monitored separately from motion: an empty apartment need not generate alerts.


## Automatically prepared event clips

Set `AUTO_EVENT_CLIPS=true` in the single web process. After the event quiet window and an additional one-minute grace, the app waits for complete pre/post-roll coverage and prepares one stitched MP4. Interactive playback preparation takes priority before a job starts; conversion shares the same serialized processing budget and can still delay a later seek. A continuous event over 30 minutes is labeled explicitly and remains available for manual shorter-range exports.

Automatic copies survive web restarts and source retention. They are kept in a separate **1 GB shared local store for up to seven days**, oldest first; this is bounded convenience storage, not a permanent archive. The event list exposes a direct authenticated download when ready. Late alerts invalidate an old range and schedule an updated copy. Original objects are never rewritten. Events that were evicted are not endlessly regenerated.

Missing source coverage is retried. Processing delays over 20 minutes appear in health checks and notifications. The automatic worker never turns a test email into an event. Verify a real camera alert before describing the integration as working end to end.

## Saved views across devices

Saved camera groups, focus order, layout and quality belong to the signed-in account. Up to twenty views sync through the server; different users have independent lists. Updates and removals affect one named view, so saving a view does not replace another device's unrelated changes. Reopen Saved views to refresh. Older browser-only views remain available through **Import browser views**; importing does not overwrite existing account names.

## Reviewing motion

The amber timeline flags mark received motion alerts for the focused camera.
Nearby flags combine into a count at wide zoom levels. The Events button opens
a dedicated, date-specific list. Choose one event to play just that window, or
Play events to review complete windows chronologically, skipping quiet gaps.
Previous/next then navigate event windows; playback pauses at the end. Manual
seeking, Browse, Follow latest, or changing the camera/date exits event review.
Waiting or expired recordings remain listed but do not enter the playback queue.

Viewing, new notification links and newly generated exports use five seconds of
pre-roll, with sixty seconds after the last alert. Existing saved MP4 copies
are preserved and may retain the former ten-second pre-roll.

### Quick-review previews

With automatic event clips enabled, the web process also prepares silent three-second H.264 MP4 previews from those local copies: up to 854×480 at 15 fps. It shares the playback conversion lock, uses one FFmpeg thread, and yields to interactive work. No extra B2 requests or cloud objects are created. Previews expire seven days after the alert, use at most 128 MB locally, and have a 2 MB per-file cap. Only the current and next preview are held in browser memory; closing review cancels preloads and releases them. If a preview is missing or not ready, the archive playback path remains available and can take longer.

Review opens by default; timestamp links still open their requested recording. Dismiss marks an alert reviewed without waiting for playback; Undo restores it. Closing review or choosing Browse recordings opens the archive. Watch latest opens the live-delayed view. Review receipts stay private to each account.
