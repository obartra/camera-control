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
    player.liveTracking = true;
    player.liveSeekPending = true;
    player.liveSeekForce = false;
    player.liveStallSince = player.liveReadySince = null;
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
  if (jump || (play && player.liveTracking !== false &&
      snapshot.target - player.time > 6 && performance.now()-(player.lastLiveSeek ?? -Infinity)>6000)) {
    player.time = snapshot.target;
    player.liveSeekPending = true;
    if (jump) player.liveTracking = true;
  }
  const oldest = Math.max(...Object.values(snapshot.cameras).map(c=>c.start ?? -Infinity));
  if (play && player.time < oldest) {
    player.time = snapshot.target; player.liveTracking = true; player.liveSeekPending = true;
  }
  player.emit();
}

// Read the actual media clock instead of repeatedly seeking a wall clock into it.
export function liveUtc(fragments, position) {
  const f = (fragments || []).find(f => f.start <= position && position < f.start + f.duration);
  return f && Number.isFinite(f.programDateTime) ? f.programDateTime / 1000 + position - f.start : null;
}
function fragments(p) {
  return (p.hls?.latestLevelDetails || p.hls?.levels?.[p.hls.currentLevel]?.details)?.fragments;
}
function positionAt(player, p, utc) {
  if (p.hls) return livePosition(fragments(p), utc);
  const date = p.video.getStartDate?.();
  if (Number.isFinite(date?.getTime())) return utc - date.getTime() / 1000;
  const ranges = p.video.seekable;
  if (ranges?.length) {
    player.liveEstimated = true;
    return Math.max(ranges.start(0), ranges.end(ranges.length-1) - (player.live.end-utc));
  }
  return null;
}
function buffered(v, position) {
  // Mocks/older native engines can omit buffered; readyState still gates seeking.
  if (!v.buffered) return true;
  for (let i=0;i<v.buffered.length;i++)
    if (v.buffered.start(i) <= position && position < v.buffered.end(i)-.1) return true;
  return false;
}
export function tickLive(player) {
  if (!player.live) return;
  const now = performance.now(), panes = player.panes.filter(p=>p.cid);
  const main = panes[0];
  if (!main) return;
  // A catch-up is one coordinated seek to downloaded media, not one seek/tick.
  if (player.liveSeekPending) {
    const positions = panes.map(p=>positionAt(player,p,player.time));
    if (panes.every((p,i)=>positions[i] !== null && p.video.readyState >= 2 &&
        !p.video.seeking && (player.liveSeekForce || buffered(p.video, positions[i])))) {
      panes.forEach((p,i)=>{p.video.currentTime=positions[i];p.liveSeekAt=now;});
      player.liveSeekPending=false;
      player.liveSeekForce=false;
      player.lastLiveSeek=now;
    }
  } else if (player.playing && !main.video.seeking) {
    let utc = main.hls ? liveUtc(fragments(main), main.video.currentTime) : null;
    if (!main.hls) {
      const pos=positionAt(player,main,player.time);
      if (pos !== null) utc=player.time+main.video.currentTime-pos;
    }
    if (utc !== null) player.time=Math.min(player.live.end-.05,utc);
  }
  let ready = !player.liveSeekPending;
  for (const p of panes) {
    const v=p.video;
    v.playbackRate=player.speed;
    if (p.failed && now-(p.retryAt || 0)>4000) {
      p.retryAt=now;
      player.attach(p,{url:player.live.cameras[p.cid].url,live:true},-1);
      player.liveSeekPending=true;
    }
    const position=positionAt(player,p,player.time);
    // Correct only substantial inter-camera drift, with a cooldown after seeks.
    if (p!==main && !player.liveSeekPending && position!==null && v.readyState>=3 &&
        !v.seeking && Math.abs(v.currentTime-position)>1.25 &&
        now-(p.liveSeekAt ?? -Infinity)>3000 && buffered(v,position)) {
      v.currentTime=position;p.liveSeekAt=now;
    }
    const good=!p.failed && v.readyState>=3 && !v.seeking && position!==null &&
      player.live.end-player.time>.15 && now-player.lastLiveUpdate<15000;
    ready &&= good;
    if (good) {
      player.clearStill(p);p.wrap?.classList.add('has-picture');
      p.lastFrameUtc=player.time;player.overlay(p,'');
    }
    // Let media buffering recover itself. Pausing on every readyState change
    // creates a pause/seek feedback loop, especially on mobile decoders.
    if (player.playing && v.paused && !p.failed && !p.playPromise) {
      p.playPromise=v.play().catch(err=>{
        if(err.name==='NotAllowedError') {
          player.playing=false;player.autoplayBlocked=true;
          player.message('Press Play to start preview.');
        }
      }).finally(()=>{p.playPromise=null;});
    } else if (!player.playing) v.pause();
  }
  if (ready) {
    player.liveStallSince=null;
    player.liveReadySince ??= now;
    if (now-player.liveReadySince>300 || !player.waiting) player.waiting=false;
    if (player.liveRecovering) {player.liveRecovering=false;player.message('');}
  } else {
    player.liveReadySince=null;
    player.liveStallSince ??= now;
    if(now-player.liveStallSince>1500) {
      player.waiting=true;
      // A real time gap has no frame to wait for. Seek the next buffered fragment.
      if (!player.liveSeekPending && player.playing) {
        const next=fragments(main)?.find(f=>f.programDateTime/1000>player.time+.2);
        if(next && buffered(main.video,next.start)) {
          player.time=next.programDateTime/1000;player.liveSeekPending=true;
        }
      }
    }
  }
  player.edgeWaiting=player.waiting && player.live.end-player.time<.5;
  player.emit();
}
