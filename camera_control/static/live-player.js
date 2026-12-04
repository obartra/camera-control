// HLS program-date-time maps the sliding media clock to the shared UTC timeline.
export function livePosition(fragments, utc) {
  for (const fragment of fragments || []) {
    const stamp = fragment.programDateTime / 1000;
    if (Number.isFinite(stamp) && stamp <= utc && utc < stamp + fragment.duration)
      return fragment.start + utc - stamp;
  }
  return null;
}

export function updateLive(player, snapshot, play, { jump = false } = {}) {
  const changed = !player.live || player.live.epoch !== snapshot.epoch;
  if (changed) {
    player.reset({ hold: true });
    player.live = snapshot;
    player.time = snapshot.target;
    player.waiting = true;
    player.window = { id: null, live: true, received: performance.now(), cameras: {} };
    for (const p of player.panes) {
      if (!p.cid) continue;
      player.attach(p, { url: snapshot.cameras[p.cid].url, live: true }, -1);
    }
  }
  player.live = snapshot;
  player.end = snapshot.end;
  player.playing = play;
  player.window.end = snapshot.end;
  player.window.received = performance.now();
  player.lastLiveUpdate = performance.now();
  // Following is a current preview. Recover accumulated buffering delay instead
  // of preserving minutes of backlog; explicit pause is never overridden.
  if (jump || (play && (snapshot.target - player.time > 4 || player.time > snapshot.end)))
    player.time = snapshot.target;
  player.emit();
}

export function tickLive(player, elapsed) {
  if (!player.live) return;
  const edge = player.live.end;
  let waiting = false;
  if (player.playing && !player.waiting) player.time = Math.min(edge - .15, player.time + elapsed * player.speed);
  for (const p of player.panes) {
    if (!p.cid) continue;
    const v = p.video;
    v.playbackRate = player.speed;
    let position = null;
    if (p.hls) {
      const details = p.hls.latestLevelDetails || p.hls.levels?.[p.hls.currentLevel]?.details;
      position = livePosition(details?.fragments, player.time);
      if (position === null && player.playing) {
        const next = details?.fragments.find(f => f.programDateTime / 1000 > player.time);
        if (next && next.programDateTime / 1000 < edge - .5) {
          // Real gaps between camera files have no frames to buffer. Move to
          // available footage rather than deadlocking forever inside the gap.
          player.time = next.programDateTime / 1000;
          position = livePosition(details.fragments, player.time);
        }
      }
    } else if (typeof v.getStartDate === 'function') {
      const date = v.getStartDate();
      if (Number.isFinite(date?.getTime())) position = player.time - date.getTime() / 1000;
    }
    if (!p.hls && position === null && v.seekable.length) {
      // Older native HLS exposes no program-date-time. Its seekable edge maps
      // approximately to the latest playlist edge; mark that clock as estimated.
      const mediaEdge = v.seekable.end(v.seekable.length - 1);
      position = Math.max(v.seekable.start(0), mediaEdge - (edge - player.time));
      player.liveEstimated = true;
    }
    if (p.failed) {
      // Retry the same live endpoint. A temporary outage must not require reload.
      if (performance.now() - (p.retryAt || 0) > 4000) {
        p.retryAt = performance.now();
        player.attach(p, { url: player.live.cameras[p.cid].url, live: true }, -1);
      }
      waiting = true;
      continue;
    }
    if (position !== null && v.readyState >= 1 && !v.seeking && Math.abs(v.currentTime - position) > .6)
      v.currentTime = position;
    const atEdge = edge - player.time < .4;
    const stale = performance.now() - player.lastLiveUpdate > 15000;
    const ready = position !== null && v.readyState >= 3 && !v.seeking && !atEdge && !stale;
    waiting ||= !ready;
    if (ready) {
      player.clearStill(p);
      p.wrap?.classList.add('has-picture');
      p.lastFrameUtc = player.time;
      player.overlay(p, '');
    } else {
      if (!p.still || p.still.hidden) player.holdFrame(p);
      player.overlay(p, atEdge || stale ? 'Waiting for camera data…' : 'Connecting to preview…', 'held');
    }
  }
  player.waiting = waiting;
  if (!waiting && player.liveRecovering) {
    player.liveRecovering = false;
    player.message('');
  }
  player.edgeWaiting = edge - player.time < .4;
  for (const p of player.panes.filter(p => p.cid)) {
    if (player.playing && !waiting && p.video.paused && !p.playPromise) {
      p.playPromise = p.video.play().catch(err => {
        if (err.name === 'NotAllowedError') {
          player.playing = false;
          player.autoplayBlocked = true;
          player.message('Press Play to start preview.');
        }
      }).finally(() => { p.playPromise = null; });
    } else if (player.playing && !p.hls && !p.video.seekable.length && p.video.readyState >= 2 && !p.playPromise) {
      p.playPromise = p.video.play().catch(err => {
        if (err.name === 'NotAllowedError') { player.playing=false; player.autoplayBlocked=true; }
      }).finally(() => { p.playPromise=null; });
    } else if (!player.playing || (waiting && (p.hls || p.video.seekable.length))) p.video.pause();
  }
  player.emit();
}
