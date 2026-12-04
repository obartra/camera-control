## Immersive viewer and live buffering follow-up

128 Python tests pass on local Python 3.12 and 3.13; 30 JavaScript tests pass.
Bundled assets reproduce without changes. Generated-footage browser checks at
desktop, 390×844 portrait and 844×390 landscape verified app-owned expansion,
exit, shared pause, bounded forward, paused rewind after buffer eviction, and
normal-brightness held frames during an upload interruption. Playback recovered
without refreshing when uploads resumed. Cyan incoming coverage is separate from
green archived recordings. These are browser-size checks, not physical iPhone
Safari verification. Current preview reserve is seven seconds; earlier four-second
measurements below describe the previous build.

## Current preview verification

Near-live preview is deployed; see [measured results and limits](near-live.md).
GitHub CI passes 127 Python tests on 3.12/3.13 and 26 JavaScript tests.
The full local matrix passed 125 cases; the two subsequent regressions passed
on both versions. All four checks passed before PR #4 was merged.
Browser checks used generated footage and verified two synchronized previews,
pause/resume, file rollover, held frames during an interruption and automatic
catch-up. Real camera checks stayed on the server and emitted metadata only.
A production continuous reader consumed 330 seconds of media over 333 seconds
across two uploads, without early EOF or HLS/publisher errors. It was stopped
deliberately. This verifies demux continuity; separate fragment checks cover
decoding. Older sections below record earlier archive implementation measurements.

# Verification record

## Automated checks

60 Python tests pass locally (Python 3.15), plus twenty JavaScript player/follower/view-model tests and JavaScript syntax validation. CI also runs Python 3.12 and 3.13, installs FFmpeg, runs the player suite and verifies reproducible bundled assets.

Coverage includes authentication/Origin/Host, session revocation, scoped storage and range reads, DST/day boundaries, bounded MP4 parsing, fragmented MP4 timing, parser-upgrade reindexing (including partial scans), restart-safe index scans, health/alert deduplication, real FFmpeg HLS preparation, file discontinuities, per-camera gaps, cache reuse/pins/limits, expired or replaced originals, economy conversion dimensions/frame rate, shared-clock drift mapping, buffering both players together and one selected audio source.

## Browser checks with generated footage

Verified in the in-app Chromium browser at 1280×800, 390×844 and 320×740:

- Web Awesome sign-in/sign-out and health dialog; unavailable notification action stays disabled.
- Compact Lucide controls with accessible names and hover hints; generated-footage notice stays visible; no horizontal document overflow at the tested widths.
- Both HLS videos decode to readyState 4. At recording time 10:00:18 their positions were approximately 18.254 and 14.254 seconds, reflecting the comparison camera's four-second recording offset.
- Shared play/pause and speed, direct local-time seeking, transparent file boundaries inside the stitched playlist, and explicit missing-footage overlay at 10:00:26 for the primary camera while comparison footage is available.
- Automatic, two-column, stacked and focus layouts; switching layouts preserves media state. Twelve generated feeds decoded to readyState 4 at the same UTC time. A saved twelve-camera view survived reload and restored selection. Desktop 4×3 and mobile 2-column grids had no horizontal document overflow at 390px and 320px.
- A real FFmpeg test prepares twelve 80-second generated recordings in adjacent 30-second windows, retains only overlapping keyframe-aligned segments, preserves non-keyframe seek coverage and reuses cached bounds.
- Low-bandwidth mode under simulated 350 ms latency and 32 KB/s download throughput recovered from preparation/buffering and advanced playback. This uses tiny synthetic clips, not a production throughput benchmark.
- Twelve-camera Follow latest waited at 10:03:08; six new generated clips per camera were indexed and all twelve resumed without reload, crossing the next 30-second preparation window. At 10:03:38 all videos had readyState 4 and media positions within 0.11 seconds.
- Follow latest was left waiting at 10:03:08; three synthetic files were added and indexed, and playback automatically continued to 10:03:32 without a reload. After explicit pause, six more clips arrived and the clock remained at 10:03:32. Queue extension and preparation-window edge limits also have automated tests.
- Simulated offline state paused playback and preserved the selected moment with a connection message. Connectivity was restored after testing.
- Browser warning/error logs were empty during the checked playback flow. Throttling and viewport overrides were removed after testing.

Screenshots are local handoff artifacts containing generated footage only. They are not evidence of a deployed production website. No private home video was displayed or saved as a fixture.

## Workspace redesign checks

- At 1280×800 the video stage occupies 588 pixels (73.5% of viewport height). Mobile controls and timeline fit in 390×844 and 320×740 viewports without horizontal document overflow.
- Switching focus with twelve paused streams retained every media URL and playback position. The desktop filmstrip scrolls vertically; the mobile filmstrip scrolls horizontally below the full-frame primary image.
- Saved views can be selected independently, explicitly opened, or removed; a twelve-camera preset restored the grid after a reload.
- Direct 24-hour entry, keyboard timeline seeking, an empty day, shared mobile volume, recordings drawer and structured health drawer were checked. Unconfigured notification tests remain disabled.
- Follow latest reaches one shared waiting notice at the upload edge; repeated per-camera wait messages are hidden from both the visual interface and accessibility tree.
- New unit tests cover distinct-camera coverage density, layout bounds, 24-hour parsing and focus changes that retain player state.

## Actual file metadata inspection

Read-only, bounded header inspection of an existing camera object confirmed a fragmented MP4 with zero initial movie duration. The updated parser recovered a 249.959-second H.264 recording using 129,024 header bytes across 126 requests. Stream metadata showed 2880×1616 H.264 at approximately 20 fps and AAC audio. This prompted the fragmented-MP4 regression test; no private object names, credentials or footage were committed.

## Reproduce

1. Follow the README to generate a fresh local demo and sign in.
2. Select both cameras and jump to 10:00:10. Play through adjacent files; both views represent the same recording time despite different clip offsets.
3. Jump to 10:00:23 and play. At 10:00:24 the primary camera has a gap while the comparison continues until 10:00:28. Missing footage must not show a stale frame as current.
4. Test date navigation, a day without footage, timeline slider/zoom/pan, quality switching and all layouts. Confirm keyboard names and mobile fit.
5. Throttle the network, then simulate offline/recovery. Confirm visible preparation, bounded retry, a preserved time and shared buffering. Restore the network settings.
6. Run `pytest -q`, `npm test`, `npm run build` and `node --check camera_control/static/app.js`.

## Installability, authentication and performance

See [performance results](performance.md) for before/after mobile Lighthouse measurements and [Google setup](install-and-sign-in.md) for the sign-in boundary. Manifest/icons, generic offline fallback/recovery and lazy-loaded login were checked locally. Authentication tests include actual signed JWT verification as well as mocked provider failure and session/access-control cases. Google client provisioning and a live owner-account sign-in have since been verified. Deployment identities and credentials remain outside this public repository.

## Production validation

The approved deployment now serves the app through a TLS reverse proxy, with the original file viewer preserved on its existing alternate address. Google login, unauthenticated API rejection, authenticated clip-download headers, range reads and original-quality HLS preparation have passed on a real recording. Certificate-renewal simulation and trusted FTPS login passed after the routing change. New completed camera uploads were observed after cutover. The initial archive scan publishes each recording as its metadata is read, with at most four remote probes in flight; health checks run independently of that scan. The app uses a dedicated read-only storage credential.

A camera MP4 declared about 0.67 seconds more video than its remuxed packets. Playback now uses emitted duration for discrepancies up to one second; larger mismatches still fail validation. This preserves an honest media endpoint instead of inventing coverage.

Cold original-quality preparation of one real 2880×1616 recording took approximately 18 seconds. A production economy-mode check was interrupted by a replacement playback session and is not counted as passed.

An ended HLS element can drop its ready state before the shared clock reaches the clip endpoint. The player now holds the final frame briefly while the clock crosses that endpoint, rather than waiting indefinitely or replaying the finished element. A regression test covers this state. A fresh browser check reached the upload edge at 10:05:08, then automatically resumed after three new generated clips were indexed, without reloading.

Remaining checks: Actual iPhone Safari/native HLS, real camera clock alignment, sustained cache turnover, sustained VPS resource headroom and uninterrupted FTP uploads under prolonged playback load remain unverified. Window handoff can briefly rebuffer; the client supports twelve cameras maximum. The small server's resource ceilings may reject expensive conversions rather than provide immediate playback. Existing retention and upload services remain authoritative.


## Follow latest and intermittent loading follow-up

Removed the extra duration-plus-90-second reserve: initial Follow latest starts twelve seconds behind the newest completed indexed footage, and clicking it again returns to that edge. Upload completion/indexing still imposes delay; no partial camera file is treated as playable.

Playback replacement is scoped to a random per-page client identity. Two tabs may retain current/prefetch sessions, with four windows total, one preparation worker and unchanged memory/cache limits. Background follow polls no longer prepare streams. Page exit releases preparation/cache pins using keepalive requests. Regression tests verify that replacing one tab's stream preserves another and that extra clients/work are rejected without cancelling existing playback.

Preparation exposes safe stage/percentage metadata (queued, downloading, remuxing/converting), not object names or credentials. A fresh production latest-file request completed in 19.2 seconds; its HLS manifest and final segment passed. No footage was displayed or exported by that check. The initial production index was complete. Failures now log their safe reason and quality for subsequent diagnosis.

A compact storage-used/limit control is visible below the timeline and opens the existing health/storage drawer. It distinguishes indexed estimates and stale authoritative measurements. Browser-tested at 390px width with no horizontal overflow; shared-storage details and the near-edge start were verified using generated footage. Inspection of the reported Chrome CSP source showed an injected wrapper whose inner try block was empty, rather than application playback code. CSP remains unchanged. The install-banner console message accompanies the custom Install button and is unrelated to video loading.

## Operations and account views

The branded README was checked on GitHub, using generated twelve-camera footage. Python tests cover unfinished-upload capacity, stale-part cancellation, notification transitions, the restricted independent-monitor token, persistent automatic clip expiry/capacity, authenticated range downloads, and per-account saved-view isolation/limits. The local suite now has 113 Python cases and 22 JavaScript cases; builds and syntax checks pass on Python 3.13 / Node 22. GitHub additionally checks Python 3.12.

The independent workflow ran successfully outside the camera server. The on-server notification worker has taken over from the legacy notification timer. Recent uploads, retention freshness and receiver liveness passed after deployment. A service accepting a notification or a synthetic SMTP test does not establish phone delivery or real camera motion timing; both remain human/device verification steps.

Generated-demo browser checks confirmed a saved account view survives reload. Older browser views have an explicit import action; server names are preserved during imports. Automatic event exports were tested across source boundaries and survive disposable export cleanup; original cloud objects are not modified.
