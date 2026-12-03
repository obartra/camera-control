# Verification record

## Automated suite

31 tests passed locally on Python 3.15, including:

- MP4 duration/codec reads with front and tail metadata; skips a large media payload; bounded parsing and malformed files.
- Actual filename pattern, DST fold inference/refusal and 23/25-hour days.
- Coverage merging, real gaps and no future missing interval.
- Idempotent indexing, external retention deletion, late/incomplete files, failed-page restart and corrupt metadata.
- Exact camera prefix isolation and local symlink escape rejection.
- Authentication, strict Origin/Host, session cookies, logout, password-change revocation and restart persistence.
- Correct streamed bytes, suffix/HEAD/range handling, unchanged original downloads, missing object 410 and transient error 503.
- B2 SDK stub verifies scoped listing and If-Match ranged reads, and redacted SDK error mapping.
- Per-camera freshness independence, alert dedup/recovery/retry and all-version report distinction.
- Two cameras in different timezones return the same UTC playback window and recording time.

JavaScript syntax validation passed. CI runs the same backend tests and JavaScript check on Python 3.12 and 3.13. CI status is separate from these local results.

## Browser verification with generated footage

The local app was exercised in the supported in-app browser, at mobile width and a 1440px desktop viewport. This is not a claim of actual iPhone Safari compatibility.

Verified sign-in/sign-out, decoded H.264 sample MP4 (readyState=4, duration=8), keyboard timeline seek, playback speed, camera switching, and automatic continuation across three adjacent clips. At the next 24-second gap playback stopped and displayed its exact interval with a deliberate jump button. Both desktop and mobile layouts were visually inspected. No private home footage was viewed, downloaded or included in fixtures.

Verified synchronized two-camera sample playback, pause, different clip-relative seek offsets (2 seconds vs 6 seconds representing the same 10:00:10 recording time), and an explicit missing-footage overlay when only one camera has a recording. Both streams reached readyState=4. Decoder frame-drop counters were unavailable in the test browser. The synchronized comparison uses two bounded native video streams; timestamps and per-camera gap behavior must also be verified on real camera clocks before production use. Synthetic clips are 640×360 at 12 fps, far lighter than real camera video. Local playback success does not establish VPS throughput, actual mobile decode headroom or WAN cost.

## Reproduce browser checks

1. Generate a fresh local demo, start the app and log in with the documented demo-only credentials.
2. Check the persistent generated-sample label at desktop and mobile widths.
3. Play the first clip; choose 4× to reach adjacent clip boundaries quickly. Verify the playhead advances through three clips, then pauses at the explicit gap.
4. Seek with the slider's arrow keys and pointer/touch. Choose a different date, no-footage day and camera. Try the refresh control.
5. Enable Sync cameras. At 10:00:00 the second camera has no footage. At 10:00:10 both have footage but different clip-relative offsets; their displayed recording time should agree. At 10:00:48 the second camera again has no footage. Toggle sync off and confirm its stream stops.
6. Check keyboard operation, large touch controls, non-overflowing date selection, health drawer, disabled unconfigured test-alert action and logout.

## Production gates still open

No server application deployment, public routing change, new B2 key, notification subscription, benchmark of actual recordings, actual iPhone test, storage deletion, or camera setting change was performed. Existing production services remain authoritative. Use the deployment runbook and explicit owner approval before connecting or replacing the live viewer.
