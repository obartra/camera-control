# Storage and compression evaluation

The optional low-bandwidth playback mode creates disposable, locally cached 480p/12 fps H.264 streams. This reduces viewer bandwidth after an initial conversion; it does not change cloud storage costs. The original camera uploads remain untouched. Modern inter-frame video coding already compresses static scenes; an empty apartment does not imply a predictable additional saving.

With a shared 100 GB rolling ceiling, smaller clips usually mean longer retained history rather than a lower steady-state storage bill. To lower stored capacity charges, lower the shared cap through a separately approved change. Extra server CPU, derived copies, downloads and requests must be included in any savings estimate; do not assume a VPS upgrade pays for itself.

Before adding an archival transcoder, use owner-approved local copies of daytime, nighttime and movement clips. Compare H.264 CRF/preset settings for output size, encoding time, peak RSS, audio sync, duration, clock overlay/detail preservation and playback seeking on the actual phone. H.264/yuv420p in MP4 with faststart is a useful compatibility candidate, not a guarantee of instant seek across all browsers and files. HEVC/AV1 should not be selected solely for theoretical size savings on a 1-vCPU host.

Any archival experiment should retain originals and store experiments separately with strict CPU/temp-space limits. Count both cloud copies toward the shared budget. Playback derivatives stay on server disk under their own 512 MB cache ceiling. Do not replace originals until quality, compatibility, rollback and economics have been explicitly accepted. Removing supposedly empty intervals would discard continuous evidence and requires a different recording policy, not just a codec change.
