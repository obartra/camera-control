// Pure view calculations. Media time remains owned by ArchivePlayer.
export function coverageBands(ids, timelines, start, end) {
  const events = [];
  for (const id of ids) {
    const merged = [];
    for (const clip of [...(timelines.get(id)?.clips || [])].sort(
      (a, b) => a.start - b.start,
    )) {
      const a = Math.max(start, clip.start),
        b = Math.min(end, clip.end);
      if (b <= a) continue;
      const last = merged.at(-1);
      if (last && a <= last.end) last.end = Math.max(last.end, b);
      else merged.push({ start: a, end: b });
    }
    for (const span of merged) events.push([span.start, 1], [span.end, -1]);
  }
  events.sort((a, b) => a[0] - b[0]);
  const result = [];
  let count = 0,
    previous = start;
  for (let i = 0; i < events.length; ) {
    const at = events[i][0];
    if (at > previous) result.push({ start: previous, end: at, count });
    while (i < events.length && events[i][0] === at) count += events[i++][1];
    previous = at;
  }
  if (previous < end) result.push({ start: previous, end, count });
  return result;
}
export function gridColumns(count, width, height) {
  if (count < 2) return 1;
  let best = 1,
    score = 0;
  for (let cols = 1; cols <= Math.min(count, 4); cols++) {
    const rows = Math.ceil(count / cols),
      w = (width - (cols - 1) * 2) / cols,
      h = (height - (rows - 1) * 2) / rows;
    const area = Math.min(w, (h * 16) / 9) * Math.min(h, (w * 9) / 16) * count;
    if (area > score) {
      score = area;
      best = cols;
    }
  }
  return best;
}
export function normalizeTime(value) {
  const match = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/.exec(value.trim());
  if (!match || +match[1] > 23 || +match[2] > 59 || +(match[3] || 0) > 59)
    return null;
  return `${match[1].padStart(2, "0")}:${match[2]}:${match[3] || "00"}`;
}

// Clamp navigation to actual coverage, including holes and the final frame.
export function recordingTime(target, ranges, now=Date.now()/1000) {
  let best=null, distance=Infinity;
  for (const r of ranges) {
    const end=Math.min(r.end-.05, now);
    if (end<r.start) continue;
    const value=Math.max(r.start,Math.min(target,end));
    if(best===null || (target===Infinity ? value>best : Math.abs(value-target)<distance)) {best=value;distance=Math.abs(value-target);}
  }
  return best;
}
