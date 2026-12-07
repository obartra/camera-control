import { updateLive, tickLive } from "/assets/live-player.js";
// UTC is the playback authority. Neither camera's video element owns the clock.
export function mediaTime(run, utc) {
  const part = run.parts.find((p) => p.start <= utc && utc < p.end);
  if (!part) return null;
  return (
    part.media_start +
    ((utc - part.start) / (part.end - part.start)) *
      (part.media_end - part.media_start)
  );
}
export function runAt(runs, utc) {
  return runs?.find((r) => r.start <= utc && utc < r.end) || null;
}
export class ArchivePlayer {
  constructor({ api, panes, update, message }) {
    Object.assign(this, { api, panes, update, message });
    this.time = 0;
    this.playing = false;
    this.speed = 1;
    this.volume = 0.7;
    this.audio = "muted";
    this.quality = "original";
    this.bufferSince = null;
    this.slowNotified = false;
    this.generation = 0;
    this.lastTick = performance.now();
    this.timer = setInterval(() => this.tick(), 100);
    this.waiting = false;
    this.follow = false;
    this.edgeWaiting = false;
    this.clientId = crypto.randomUUID();
    this.preparationText = "";
  }
  configure(ids, end) {
    this.ids = ids;
    this.end = end;
    this.panes.forEach((p, i) => {
      p.cid = ids[i];
    });
    this.applyAudio();
  }
  reorder(ids) {
    if (
      ids.length !== this.panes.length ||
      new Set(ids).size !== ids.length ||
      ids.some((id) => !this.panes.some((p) => p.cid === id))
    )
      return false;
    this.panes = ids.map((id) => this.panes.find((p) => p.cid === id));
    this.ids = [...ids];
    return true;
  }
  clearStill(p) {
    if (p.still) {
      p.still.hidden = true;
      p.still.width = p.still.height = 0;
    }
    p.wrap?.classList.remove("is-held");
  }
  holdFrame(p) {
    const v = p.video;
    if (!p.still || v.readyState < 2 || !v.videoWidth || !v.videoHeight) return;
    try {
      // One in-memory thumbnail per tile; never persisted or uploaded.
      const scale = Math.min(1, 640 / v.videoWidth, 360 / v.videoHeight);
      p.still.width = Math.max(1, Math.round(v.videoWidth * scale));
      p.still.height = Math.max(1, Math.round(v.videoHeight * scale));
      p.still.getContext("2d").drawImage(v, 0, 0, p.still.width, p.still.height);
      p.still.hidden = false;
      p.wrap?.classList.add("is-held", "has-picture");
    } catch {
      this.clearStill(p);
    }
  }
  release(p, hold = false) {
    p.video.pause();
    if (hold) this.holdFrame(p);
    else {
      this.clearStill(p);
      p.wrap?.classList.remove("has-picture");
    }
    p.video.onerror = null;
    if (p.frameCallback !== undefined) p.video.cancelVideoFrameCallback?.(p.frameCallback);
    p.frameCallback = undefined;
    p.hls?.destroy();
    p.hls = null;
    p.run = null;
    p.failed = false;
    p.video.pause();
    p.video.removeAttribute("src");
    p.video.load();
  }
  reset({ hold = false } = {}) {
    this.live = null;
    this.liveEstimated = false;
    this.generation++;
    this.controller?.abort();
    this.controller = null;
    this.prefetchController?.abort();
    this.prefetchController = null;
    for (const session of [this.window, this.ahead]) {
      if (session) this.cancel(session.id);
    }
    this.window = this.ahead = null;
    this.prefetching = false;
    this.preparing = false;
    this.waiting = false;
    this.edgeWaiting = false;
    this.atEnd = false;
    this.bufferSince = null;
    this.slowNotified = false;
    this.playing = false;
    this.panes.forEach((p) => this.release(p, hold));
  }
  cancel(id) {
    if (!id) return;
    this.api(`/api/playback/${id}`, { method: "DELETE", keepalive: true }).catch(() => {});
  }
  async prepare(start, replace, signal) {
    const knownEnd = this.end;
    let session;
    try {
      session = await this.api("/api/playback", {
        method: "POST",
        signal,
        body: JSON.stringify({
          cameras: this.ids,
          start,
          replace,
          quality: this.quality,
          client: this.clientId,
          ...(this.windowSeconds ? {seconds:this.windowSeconds} : {}),
        }),
      });
      while (["preparing", "processing"].includes(session.state)) {
        if (replace) {
          const progress = session.progress || {};
          const detail = progress.stage === "downloading"
            ? `Loading recording from storage · ${progress.percent || 0}%`
            : progress.stage === "converting"
              ? "Converting video · the first play can take longer"
              : progress.stage === "remuxing"
                ? "Preparing video for your browser…"
                : "Waiting for playback preparation…";
          this.preparationText = progress.stage === "downloading"
            ? `Loading · ${progress.percent || 0}%`
            : progress.stage === "converting" ? "Converting video…"
              : progress.stage === "remuxing" ? "Preparing video…" : "Queued for playback…";
          this.panes.filter((p) => p.cid).forEach((p) => this.overlay(p, detail));
          this.emit();
        }
        await new Promise((resolve, reject) => {
          const abort = () => {
            clearTimeout(timer);
            reject(new DOMException("Aborted", "AbortError"));
          };
          const timer = setTimeout(() => {
            signal.removeEventListener("abort", abort);
            resolve();
          }, 250);
          signal.addEventListener("abort", abort, { once: true });
          if (signal.aborted) abort();
        });
        session = await this.api(`/api/playback/${session.id}`, { signal });
      }
      if (session.state !== "ready")
        throw new Error(session.error || "preparation_failed");
      // A follow playlist ends at the index edge known when it was requested.
      // Later uploads can be prefetched as the next window without interrupting it.
      if (this.follow) session.end = Math.min(session.end, knownEnd);
      session.received = performance.now();
      return session;
    } catch (err) {
      if (session) this.cancel(session.id);
      throw err;
    }
  }
  async seek(time, play = this.playing, { hold = false, force = false } = {}) {
    const target = Math.max(0, time);
    // Seeking an empty time must not silently jump back to the last recording.
    play = play && (this.follow || target < this.end);
    this.time = target;
    this.playing = play;
    this.edgeWaiting = this.atEnd = false;
    this.lastTick = performance.now();
    this.panes.forEach((p) => p.video.pause());
    if (
      !force && this.window &&
      target >= this.window.start &&
      target < this.window.end &&
      performance.now() - this.window.received < 500000
    ) {
      this.sync(true);
      this.emit();
      return;
    }
    this.reset({ hold });
    this.time = target;
    this.playing = play;
    this.preparing = true;
    this.preparationText = "Preparing playback…";
    this.waiting = true;
    const generation = this.generation;
    const controller = (this.controller = new AbortController());
    this.emit();
    this.panes
      .filter((p) => p.cid)
      .forEach((p) => this.overlay(p, "Preparing playback…"));
    try {
      const result = await this.prepare(target, true, controller.signal);
      if (generation !== this.generation) {
        this.cancel(result.id);
        return;
      }
      this.window = result;
      this.preparing = false;
      this.lastTick = performance.now();
      this.sync(true);
      this.emit();
    } catch (err) {
      if (generation !== this.generation || err.name === "AbortError") return;
      this.preparing = false;
      this.playing = false;
      this.message(
        `Playback could not be prepared (${err.message.replaceAll("_", " ")}). Press Play to retry.`,
      );
      this.panes
        .filter((p) => p.cid)
        .forEach((p) => this.overlay(p, "Playback unavailable"));
      this.emit();
    }
  }
  updateLive(snapshot, play, options) { updateLive(this, snapshot, play, options); }
  setPlaying(value) {
    if (this.live) {
      this.playing = value;
      if (value && this.liveTracking !== false) { this.time = this.live.target; this.liveSeekPending = true; }
      this.lastTick = performance.now();
      this.emit();
      return;
    }
    if (this.time >= this.end && (this.edgeWaiting || this.atEnd)) {
      this.playing = value && this.follow;
      this.emit();
      return;
    }
    if (
      value &&
      (!this.window ||
        performance.now() - this.window.received > 500000 ||
        this.panes.some((p) => p.failed))
    ) {
      this.window = null;
      return this.seek(this.time, true);
    }
    this.playing = value;
    this.edgeWaiting = false;
    this.lastTick = performance.now();
    this.sync();
    this.emit();
  }
  setSpeed(value) {
    this.speed = value;
    this.lastTick = performance.now();
    this.sync();
  }
  applyAudio() {
    for (const p of this.panes) {
      p.video.muted = this.audio !== p.cid;
      p.video.volume = this.volume;
    }
  }
  overlay(p, text, state = "buffering") {
    p.overlay.hidden = !text;
    p.overlay.textContent = text;
    if (p.wrap) p.wrap.dataset.state = text ? state : "ready";
  }
  attach(p, run, position) {
    this.release(p, true);
    p.run = run;
    p.video.disableRemotePlayback = Boolean(run.live);
    if (run.live && p.video.requestVideoFrameCallback) {
      const started = performance.now();
      p.frameCallback = p.video.requestVideoFrameCallback(() => {
        if (p.run === run && p.wrap) p.wrap.dataset.previewStartupMs = String(Math.round(performance.now()-started));
      });
    }
    this.applyAudio();
    const fail = () => {
      p.failed = true;
      if (!run.live) this.playing = false;
      this.overlay(p, run.live ? "Reconnecting to preview…" : "Stream unavailable. Press Play to retry.");
      if (run.live) this.liveRecovering = true;
      this.message(run.live ? "Preview connection interrupted. Retrying automatically…" :
        "A stream could not play. Press Play to rebuild playback, or download the original.");
      this.emit();
    };
    p.video.onerror = fail;
    if (run.type === 'mp4') {
      p.video.src = run.url;
      p.video.load();
    } else if (globalThis.Hls?.isSupported()) {
      const hls = (p.hls = new globalThis.Hls({
        enableWorker: false,
        lowLatencyMode: Boolean(run.live),
        liveSyncDuration: 7,
        liveMaxLatencyDuration: 60,
        maxLiveSyncPlaybackRate: 1,
        startPosition: position,
        maxBufferLength: this.ids.length > 4 ? 8 : 20,
        maxMaxBufferLength: this.ids.length > 4 ? 12 : 30,
        backBufferLength: this.ids.length > 4 ? 2 : 10,
        maxBufferSize: Math.min(
          16000000,
          Math.floor(96000000 / this.ids.length),
        ),
      }));
      hls.on(globalThis.Hls.Events.ERROR, (_, detail) => {
        if (detail.fatal && p.hls === hls) fail();
      });
      hls.loadSource(run.url);
      hls.attachMedia(p.video);
    } else if (p.video.canPlayType("application/vnd.apple.mpegurl")) {
      p.video.src = run.url;
      p.video.load();
    } else fail();
  }
  sync(force = false) {
    if (this.live) return;
    if (!this.window || this.preparing) return;
    let waiting = false;
    const present = [];
    for (const p of this.panes) {
      if (!p.cid) continue;
      const run = runAt(this.window.cameras[p.cid], this.time);
      const position = run ? mediaTime(run, this.time) : null;
      if (position === null) {
        p.video.pause();
        this.clearStill(p);
        p.wrap?.classList.remove("has-picture");
        this.overlay(p, "No recording at this time", "gap");
        continue;
      }
      present.push(p);
      if (p.run?.url !== run.url) this.attach(p, run, position);
      if (p.failed) {
        waiting = true;
        continue;
      }
      const v = p.video;
      // An ended HLS element can drop to HAVE_CURRENT_DATA just before the
      // shared UTC clock reaches its endpoint. It cannot buffer more data;
      // hold its final frame while the clock crosses into the next run.
      p.endedTail = !force && v.ended && run.end - this.time <= 0.5;
      if (
        !p.endedTail &&
        v.readyState >= 1 &&
        !v.seeking &&
        (force || Math.abs(v.currentTime - position) > 0.35)
      )
        v.currentTime = position;
      v.playbackRate = this.speed;
      const ready = p.endedTail || (v.readyState >= 3 && !v.seeking);
      if (ready) {
        this.clearStill(p);
        p.wrap?.classList.add("has-picture");
        p.lastFrameUtc = this.time;
      }
      waiting ||= !ready;
      this.overlay(p, ready ? "" : "Buffering…");
    }
    this.waiting = waiting;
    if (waiting && this.playing) {
      this.bufferSince ??= performance.now();
      if (!this.slowNotified && performance.now() - this.bufferSince > 8000) {
        this.slowNotified = true;
        this.message(
          this.quality === "original"
            ? "Connection is slow. Try Low bandwidth (480p), or a single-camera view."
            : "Still buffering. Playback will resume together when all selected cameras are ready.",
        );
      }
    } else this.bufferSince = null;
    for (const p of present) {
      if (this.playing && !waiting && !p.failed && !p.endedTail) {
        if (p.video.paused && !p.playPromise) {
          p.playPromise = p.video
            .play()
            .catch((err) => {
              if (err.name === "NotAllowedError") {
                this.playing = false;
                this.autoplayBlocked = true;
                this.message(
                  "Your browser paused playback. Press Play, or select Muted audio.",
                );
              }
            })
            .finally(() => {
              p.playPromise = null;
            });
        }
      } else p.video.pause();
    }
  }
  async prefetch() {
    if (
      this.prefetching ||
      this.ahead ||
      !this.window ||
      this.window.end >= this.end
    )
      return;
    this.prefetching = true;
    const generation = this.generation;
    const controller = (this.prefetchController = new AbortController());
    try {
      const result = await this.prepare(
        this.window.end,
        false,
        controller.signal,
      );
      if (generation !== this.generation) this.cancel(result.id);
      else this.ahead = result;
    } catch {
      /* Current playback continues; boundary retries visibly if necessary. */
    } finally {
      if (generation === this.generation) this.prefetching = false;
    }
  }
  tick() {
    const now = performance.now();
    const elapsed = Math.min((now - this.lastTick) / 1000, 0.5);
    this.lastTick = now;
    if (this.live) { tickLive(this, elapsed); return; }
    if (!this.window || this.preparing || (!this.playing && !this.waiting)) return;
    if (this.playing && !this.waiting) this.time += elapsed * this.speed;
    if (this.time >= this.end) {
      const justReached = !this.edgeWaiting && !this.atEnd;
      this.time = this.end;
      this.edgeWaiting = this.follow;
      this.atEnd = !this.follow;
      this.waiting = false;
      if (!this.follow) this.playing = false;
      this.panes.filter((p) => p.cid).forEach((p) => {
        p.video.pause();
        if (p.wrap?.dataset.state !== "gap") {
          if (justReached) this.holdFrame(p);
          this.overlay(p, this.follow ? "Waiting for the next upload…" : "End of recordings", "held");
        }
      });
      this.emit();
      return;
    } else if (this.time >= this.window.end) {
      if (this.ahead) {
        const previous = this.window;
        this.window = this.ahead;
        this.ahead = null;
        this.cancel(previous.id);
        this.panes.forEach((p) => this.release(p, true));
      } else {
        this.time = this.window.end;
        if (this.prefetching) {
          this.waiting = true;
          this.panes
            .filter((p) => p.cid)
            .forEach((p) => {
              p.video.pause();
              this.overlay(p, "Preparing next moment…");
            });
          this.emit();
          return;
        }
        this.seek(this.time, this.playing, { hold: true });
        return;
      }
    }
    this.sync();
    if (this.playing && this.window.end - this.time < 30) this.prefetch();
    this.emit();
  }
  emit() {
    this.update({
      time: this.time,
      playing: this.playing,
      waiting: this.waiting || this.preparing,
      edgeWaiting: this.edgeWaiting,
      atEnd: this.atEnd,
      preparationText: this.preparing ? this.preparationText : "",
    });
  }
}
