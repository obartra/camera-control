# Follow latest uploads

“Live” in this product means continuously following completed server recordings, with an explicit delay. It does **not** require a direct connection to the camera, RTSP, a home VPN or router changes.

The Follow latest uploads control starts near the newest indexed recording, starting twelve seconds behind the archive edge where coverage permits. Clicking Follow latest again returns to the newest indexed footage rather than retaining accumulated delay. It checks local preview/index metadata every two seconds through authenticated `/api/follow?cameras=...`. The existing index worker discovers completed objects independently, normally on its one-minute loop; playback adds no direct bucket polling.

The shared player keeps play intent when it reaches the newest available recording. It displays “Waiting for next upload”, freezes the clock, and checks for new indexed data. New uploads extend the queue without restarting the current file; the player prefetches the next bounded playlist. If it was already waiting at the edge, it rebuilds there and resumes from the same UTC position without a page reload. Window handoff can cause a brief preparation buffer. This is a sequence of authenticated HLS windows, not a permanently open live camera connection.

The displayed delay is wall-clock time minus recording time. No fixed latency is promised: file duration, upload completion, indexing, network and conversion all contribute. Outages increase the delay and leave the viewer waiting, rather than showing old footage as current.

Explicit pause remains paused even when uploads arrive. Manual date changes and timeline seeks exit following. Camera selection restarts following near the latest uploads for the new group while retaining pause intent. Quality and layout controls remain available. The date updates as playback crosses midnight. Offline/visible-tab recovery retries automatically while follow intent remains active; browsers may still require a click after autoplay refusal. Hidden tabs pause and stop preparing playback to avoid clock drift and interference with an active tab; they resume on visibility. Playback replacement is scoped to the requesting tab, with up to two tabs and four current/prefetch windows sharing one bounded preparation worker. Loading progress distinguishes waiting, fetching recordings and video preparation. If the system sleeps or the tab is closed, it cannot keep playing.

The server returns only bounded metadata for configured camera IDs. Source keys, credentials and object ETags stay server-side. Camera/router/FTP/retention configuration is unchanged.

Downloads are available from the shared transport for the current camera/recording and beside every item in the recordings list. They serve the original uploaded file, with its original quality and audio, through authenticated download endpoints. The recordings drawer also supports stitched exports of ranges up to thirty minutes, with visible placeholders for internal gaps. Automatic motion-event copies use a separate bounded local store; see [operations](operations.md).

## Arriving-video preview

An optional read-only SFTPGo observer can now expose complete fragments while an
upload is growing. It bypasses archive completion/indexing for Follow latest,
with no changes to the uploader or camera. See [near-live preview](near-live.md)
for deployment, permissions, fallback behavior, limits and verification status.

Backblaze Live Read is not required. The completed archive behavior above remains
the fallback when preview is not configured or selected cameras lack a feed.
