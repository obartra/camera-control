# Local performance audit

Lighthouse 13.7.0, mobile defaults (simulated throttling), headless Chrome, local Flask demo on the developer's computer. Navigation audits cover the unauthenticated login page and the authenticated default one-camera viewer. These are individual before/after runs, not production measurements or a statistical benchmark. The server's generated-video derivative cache was warm; browser profiles were fresh. The numbers include synthetic footage only.

| Metric | Login before | Login after | Viewer before | Viewer after |
|---|---:|---:|---:|---:|
| Performance | 91 | 100 | 80 | 99 |
| Accessibility | 98 | 100 | 100 | 100 |
| Best practices | 92 | 100 | 92 | 100 |
| Largest contentful paint | 2.8 s | 0.8 s | 5.3 s | 1.5 s |
| Transfer | 715 KiB | 18 KiB | 986 KiB | 280 KiB |
| Total blocking time | — | 0 ms | 0 ms | 10 ms |
| Layout shift | — | 0.055 | 0.017 | 0.067 |

## Changes

- Load UI components and video libraries after authentication. Native HLS browsers skip the HLS.js download.
- Compress public text assets and revalidate them with representation-specific ETags. Private API and video responses remain no-store. Compression is memoized with a bounded 16-entry cache.
- Reuse time formatters and canvas backing buffers. Settled paused players stop synchronizing/redrawing on each timer tick; buffering continues to be checked so a paused seek can finish.
- Serve the component library's close icon from this origin, eliminating its blocked data-URL fetch without widening connect-src.
- Add document landmarks, manifest, phone icons, standalone safe-area spacing and generic offline launch.

## Reproduce

Start the generated local demo with the public demo account. Then:

```sh
npm ci --ignore-scripts
node scripts/audit-ui.mjs login var/audits/login
node scripts/audit-ui.mjs viewer var/audits/viewer
```

The script uses an isolated headless Chrome profile, restricts the target to loopback, and uses the public generated-demo login. It redacts and revokes its disposable session before finishing. Run audits one at a time without another active viewer: playback intentionally allows only two prepared sessions for one concurrent user. Reports can include generated video screenshots and should stay out of source control.

Twelve generated feeds played from 10:03:10 through the preparation-window transition to 10:03:56. At the end all twelve had readyState 4 and their final media positions spanned less than 0.03 seconds. This is a functional local synchronization check, not a twelve-camera production throughput benchmark.

Installation metadata was parsed without manifest errors in Chromium. A local server stop produced the generic offline notice; restarting and retrying restored authenticated playback. This does not constitute a physical iPhone installation test. Lighthouse no longer provides a PWA score, and the navigation score does not benchmark sustained decoding, server memory or twelve real cameras.

## Remaining production checks

Measure first uncached playback, seek and window-transition latency using actual recording sizes/codecs on the VPS; inspect peak process RSS, FFmpeg CPU and upload continuity. Test physical iPhone Safari/standalone install, safe-area orientation changes, Google return-to-app, authentication expiry and thermal/battery behavior. The current single-core server has bounded processing and may need a lower camera count or pre-generated derivatives for sustained high-resolution multi-camera playback. No server resources or production routing were changed for this audit.

## Latest-first startup and bounded downloads

A signed-in page now starts in Follow latest with muted autoplay. Startup requests
only the newest completed edge; it no longer prepares the oldest recording first.
Browse/date navigation remains explicit. An empty archive waits for its first upload.

Sources of at least 8 MB download through four disjoint, ETag-guarded ranges into
a private temporary file. Each reader holds at most 64 KiB, and the existing 256 MB
source limit, one preparation worker and 512 MB derivative-cache limit remain.
FFmpeg starts only after every range finishes. Truncation, object changes or
cancellation abort preparation and close every read. No archive object is written.

A same-object production comparison on a 100.4 MB recording measured 5.80 seconds
sequential versus 1.95 seconds with four ranges; SHA-256 contents matched. These
are download-stage timings, not guaranteed end-to-end startup times. Audio encoding
is retained: copying this camera's AAC changed the HLS duration beyond the existing
tolerance. Cold preparation still includes remuxing and can vary with server load.
