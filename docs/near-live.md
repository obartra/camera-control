# Preview arriving video

The optional Linux/SFTPGo observer reads complete two-second fragments from the
upload service's existing temporary disk buffer. The viewer can play those bytes
before a four-minute file finishes uploading. No camera, router, FTPS, object
storage or retention setting needs to change. The archive remains the source for
date browsing, downloads and saved event clips.

This is an implementation-specific adapter, not a general SFTPGo API guarantee.
It is designed for disk-backed SFTPGo pipes and Reolink fragmented H.264/AAC MP4.
An uploader upgrade, in-memory pipes, an unfamiliar MP4 structure or concurrent
uploads on one camera account may make preview unavailable. They do not stop
uploads. Each configured camera requires a unique account and local home.

The collector opens the uploader's already-open temporary file **read-only**, with
an independent file offset. It never writes, renames, locks, pauses or restarts
that process. SFTPGo's loopback management API is read only by this adapter and
supplies the active upload filename for camera/time attribution. The existing
admin credential stays in a root-only file; the viewer receives neither it nor
access to `/proc`.

The MP4 adapter preserves encoded video/audio samples. It supplies missing decode
clocks and converts absolute fragment offsets to relative offsets for HLS. There
is no FFmpeg/transcoding work in this preview path. Only complete validated
fragments are published atomically; partial fragments wait for more bytes.
Compatible recordings share one initialization header and a continuous decode
clock, with camera time gaps preserved. Segment URLs also include their clock
origin so an observer restart cannot change the contents of an existing URL.

The shared local preview pool has a 256 MB target, a roughly 40-second playable
window and up to 60 seconds of file grace. The active manifest pool targets half
that byte budget so retired fragments can finish in-flight requests. Twelve
high-bitrate cameras may therefore have a shorter window. A 512 MB free-disk
reserve stops preview writes before they endanger uploads. Per-fragment reads
are capped at 8 MB; the service is capped at 128 MB RAM and 20% CPU. Preview is
transient: download the archived recording once its upload completes.

## Deployment

Review `config/live-capture.example.json` and `deploy/camera-live.service` against
the installed uploader. The service assumes its process is called `sftpgo`, runs
as UID 1000, and stores disk pipes under the configured camera homes. It needs
Linux process-file access; do not grant these privileges to the web application.
The example credentials file is the existing integration's root-only JSON with
an `admin_password` key for its `archive-admin` account. No new public listener,
FTP identity or storage permission is added.

Create `/var/lib/camera-live` as root:camera-control, mode 0750. Save the private
configuration as `/etc/camera-control/live-capture.json`, root-only. Install and
start the isolated unit only after verifying the adapter with a staged buffer.
Set `LIVE_PREVIEW_DIR=/var/lib/camera-live` in the viewer environment. Its account
must have read-only access to the ring. An empty value disables the feature.
Rollback: unset this variable and stop the observer; archive ingestion continues.

Follow latest uses the continuous preview when all selected cameras have recent
fragments and Original quality is selected. Otherwise startup uses the completed
archive. It preserves one updating playlist across file boundaries, retries
connection failures, holds the last frame during interruptions, and catches up
when buffering has accumulated. Pause stays paused. Browsing dates uses the
archive. Low-bandwidth 480p remains an archive derivative and has archive delay.

HLS.js maps every segment's program date-time to the shared camera clock. Older
native HLS without that API uses the seekable edge and marks its delay as
approximate. Camera clock error also affects the displayed estimate; a physical
clock-in-frame test is needed for an exact end-to-end delay measurement.

## Validation and limits

Synthetic tests check sample preservation, decoding, partial writes, malformed
offsets, path/camera isolation, authentication, stale data and reconnect clocks.
Real-buffer probes must remain on the server, emit metadata only, and never copy
home footage into the repository. Verify more than one upload rollover and
unchanged archive uploads before enabling the UI. Physical iPhone/native HLS and
twelve simultaneous real feeds need separate device/load verification.

Current verification: 127 Python tests pass in GitHub CI on 3.12 and 3.13,
plus 26 JavaScript tests. The full local matrix passed 125 cases; the two
subsequent boundary/URL regression cases also passed on both versions.
A five-minute real-buffer probe crossed two uploads with no decode errors; the
median newest-fragment timestamp was 0.27 seconds behind server time, with an
8.53-second maximum around upload rollover. These are source timestamps, not a
physical end-to-end measurement. The test browser rendered two synchronized
synthetic feeds around five seconds behind across repeated file rollovers;
shared pause/resume was checked. Production/device measurements are tracked
separately from these initial adapter checks.

Production follow-up: 66 authenticated checks spanning three camera uploads had
no fragment decode errors. The available fragment edge was a median 1.02 seconds
behind the server clock, 4.01 seconds at the 95th percentile, and 12.08 seconds
at the worst sampled rollover. The initial player reserved another four seconds, so the
usual target is about 5–8 seconds before client-network effects; brief rollovers
can exceed ten seconds. These remain camera-timestamp estimates. Initialization
plus one fragment fetched on the server in 20–46 ms. Archive indexing advanced,
all health checks passed, and the uploader container was never restarted.
The preview used about 35 MB of RAM and 23 MB of local disk in the single-camera
sample. Anonymous access and the health-only monitor token were rejected.

The continuous-clock browser check kept two generated feeds playing for over
seven minutes at about six seconds behind. This validates client continuity,
not physical camera-to-phone latency. For independent FFmpeg HLS diagnostics,
set `-max_reload 1000`: the server distribution defaults to three playlist
retries, which can end a test during a normal camera upload pause. An early EOF
with that default is not evidence that the browser or media clock failed.

The corrected production continuous-reader check ran for 333 seconds, consumed
330 seconds of media across two incoming recordings, and was stopped deliberately.
It reported no HLS or manifest-publisher errors and did not end early. This was
a demux/stream-copy continuity test; separate fragment tests verified decoding.
The uploader remained running with zero restarts and application health was clear.

## Immersive playback and smoother following

Expanded view is app-owned: it fills the browser viewport with the existing camera
layout, shared back/play/pause/forward controls and a Back to timeline button.
Escape also exits. No browser fullscreen permission/API is needed, and entering
or leaving preserves mounted video elements. Mobile browser chrome can remain.

The current preview reserves seven seconds of available footage. The main video's
media clock drives live UTC; other feeds correct only significant drift. Brief
ready-state changes no longer pause all media or dim the picture. Waiting messages
are delayed 1.5 seconds and clear after stable recovery. When tracking latest,
accumulated lag triggers a coordinated seek to downloaded media with a cooldown.
Manual rewind keeps the polling playlist and reloads evicted browser-buffer data.

Forward is disabled while tracking latest and within ten seconds of the available
edge. Navigation clamps to real coverage, not the end of the calendar day. Preview
coverage appears in cyan, separate from green archived clips; gaps remain explicit.
The server chooses the buffered target from coverage shared by selected cameras.

Expanded playback uses the full viewport behind floating controls. During playback,
controls, camera labels and the pointer fade after three seconds idle (sooner when
the pointer leaves). Movement or a tap reveals them; the first tap only wakes the
interface. Paused playback and keyboard-focused controls stay visible. The full
camera picture is preserved without cropping, and reduced-motion preference is
respected. Browser chrome may remain on mobile.
