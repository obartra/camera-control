// Review complete archived windows only. Overlapping padding plays once.
export function eventWindows(events) {
  const windows = [];
  for (const event of events.filter(e => ['available', 'available_with_gaps'].includes(e.state))
    .sort((a, b) => a.start - b.start)) {
    const last = windows.at(-1);
    if (last && event.start <= last.end) last.end = Math.max(last.end, event.end);
    else windows.push({start:event.start, end:event.end});
  }
  return windows;
}
export function reviewStep(windows, time) {
  const index = windows.findIndex(w => time < w.end);
  if (index < 0) return {done:true, time:windows.at(-1)?.end};
  return {index, jump:time < windows[index].start ? windows[index].start : null};
}
// Group nearby flags into a single accessible button at wide zoom levels.
export function markerGroups(events, start, end, width) {
  const groups = [];
  for (const event of [...events].sort((a,b) => a.first_at-b.first_at)) {
    if (event.first_at < start || event.first_at > end || end <= start) continue;
    const x = (event.first_at-start)/(end-start)*width;
    const last = groups.at(-1);
    if (last && x-last.x < 24) last.events.push(event);
    else groups.push({x,events:[event]});
  }
  return groups;
}
