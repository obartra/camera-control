# Verification record

## Automated checks

40 Python tests pass locally (Python 3.15), plus five JavaScript player tests and JavaScript syntax validation. CI also runs Python 3.12 and 3.13, installs FFmpeg, runs the player suite and verifies reproducible bundled assets.

Coverage includes authentication/Origin/Host, session revocation, scoped storage and range reads, DST/day boundaries, bounded MP4 parsing, fragmented MP4 timing, parser-upgrade reindexing (including partial scans), restart-safe index scans, health/alert deduplication, real FFmpeg HLS preparation, file discontinuities, per-camera gaps, cache reuse/pins/limits, expired or replaced originals, economy conversion dimensions/frame rate, shared-clock drift mapping, buffering both players together and one selected audio source.

## Browser checks with generated footage

Verified in the in-app Chromium browser at 1280×800, 390×844 and 320×740:

- Web Awesome sign-in/sign-out and health dialog; unavailable notification action stays disabled.
- Compact Lucide controls with accessible names and hover hints; generated-footage notice stays visible; no horizontal document overflow at the tested widths.
- Both HLS videos decode to readyState 4. At recording time 10:00:18 their positions were approximately 18.254 and 14.254 seconds, reflecting the comparison camera's four-second recording offset.
- Shared play/pause and speed, direct local-time seeking, transparent file boundaries inside the stitched playlist, and explicit missing-footage overlay at 10:00:26 for the primary camera while comparison footage is available.
- Split, stacked and focus layouts; switching layouts preserves media state.
- Low-bandwidth mode under simulated 350 ms latency and 32 KB/s download throughput recovered from preparation/buffering and advanced playback. This uses tiny synthetic clips, not a production throughput benchmark.
- Simulated offline state paused playback and preserved the selected moment with a connection message. Connectivity was restored after testing.
- Browser warning/error logs were empty during the checked playback flow. Throttling and viewport overrides were removed after testing.

Screenshots are local handoff artifacts containing generated footage only. They are not evidence of a deployed production website. No private home video was displayed or saved as a fixture.

## Actual file metadata inspection

Read-only, bounded header inspection of an existing camera object confirmed a fragmented MP4 with zero initial movie duration. The updated parser recovered a 249.959-second H.264 recording using 129,024 header bytes across 126 requests. Stream metadata showed 2880×1616 H.264 at approximately 20 fps and AAC audio. This prompted the fragmented-MP4 regression test; no private object names, credentials or footage were committed.

## Reproduce

1. Follow the README to generate a fresh local demo and sign in.
2. Enable comparison and jump to 10:00:10. Play through adjacent files; both views represent the same recording time despite different clip offsets.
3. Jump to 10:00:23 and play. At 10:00:24 the primary camera has a gap while the comparison continues until 10:00:28. Missing footage must not show a stale frame as current.
4. Test date navigation, a day without footage, timeline slider/zoom/pan, quality switching and all layouts. Confirm keyboard names and mobile fit.
5. Throttle the network, then simulate offline/recovery. Confirm visible preparation, bounded retry, a preserved time and shared buffering. Restore the network settings.
6. Run `pytest -q`, `npm test`, `npm run build` and `node --check camera_control/static/app.js`.

## Open production validation

No application deployment or public routing change has been performed. Actual iPhone Safari/native HLS, real camera clock alignment, first-play latency, sustained cache turnover, VPS memory/CPU headroom and uninterrupted FTP uploads under playback load remain unverified. Window handoff can briefly rebuffer; the client currently supports two cameras maximum. The small server's resource ceilings may reject expensive conversions rather than provide immediate playback. A separate read-only storage credential and the reviewed HTTPS/certificate cutover are required before exposing this app publicly. Existing retention and upload services remain authoritative.
