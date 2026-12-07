import "/assets/components.js";
import { initializeIcons, setIcon } from "/assets/icons.js";
initializeIcons();
import { ArchivePlayer } from "/assets/player.js";
import {
  coverageBands,
  gridColumns,
  normalizeTime,
  recordingTime,
} from "/assets/view-model.js";
import { FollowLatest } from "/assets/follow.js";
import { initializeClips } from "/assets/clips.js";
import { initializeQuickReview } from "/assets/quick-review.js";
import { ViewerFullscreen } from "/assets/viewport.js";
import { parseRecordingLink } from "/assets/recording-link.js";
import { eventWindows, reviewStep, markerGroups } from "/assets/event-review.js";
let pendingLinkedTime = null, eventResult = null, eventKey = '', eventSequence = 0;
let eventReview = null, reviewBusy = false, reviewGeneration = 0, markerCache = null;
const $ = (id) => document.getElementById(id);
let cameras = [],
  camera = null,
  report = null,
  data = null,
  active = null,
  selection = 0,
  viewStart = 0,
  viewEnd = 0,
  nextGap = null,
  loadSequence = 0,
  refreshTimer = null;
let selectionChange = Promise.resolve();
const changeSelection = (action) => {
  selectionChange = selectionChange.catch(() => {}).then(action);
  return selectionChange;
};
let selectedIds = [],
  timelines = new Map(),
  presets = [],
  legacyPresets = [],
  presetKey = "";
let densityCache = null;
let expandedLanes = false,
  focusGeneration = 0;
const selectedClips = () => [...timelines.values()].flatMap((d) => d.clips);
const timeFormatters = new Map();
const formatTime = (t, seconds = true) => {
  const zone = camera?.timezone || "UTC",
    key = `${zone}:${seconds}`;
  if (!timeFormatters.has(key))
    timeFormatters.set(
      key,
      new Intl.DateTimeFormat(undefined, {
        timeZone: zone,
        hour: "2-digit",
        minute: "2-digit",
        ...(seconds ? { second: "2-digit" } : {}),
        hour12: false,
        timeZoneName: "short",
      }),
    );
  return timeFormatters.get(key).format(new Date(t * 1000));
};
const duration = (t) =>
  t >= 3600
    ? `${(t / 3600).toFixed(1)} hr`
    : t >= 60
      ? `${Math.round(t / 60)} min`
      : `${Math.round(t)} sec`;
const bytes = (n) =>
  n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : `${(n / 1e6).toFixed(1)} MB`;
const localDay = (t) =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: camera.timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(t * 1000));
function notice(text, next = null) {
  $("notice-text").textContent = text;
  $("notice").hidden = !text;
  nextGap = next;
  $("jump").hidden = !next;
}
function clearPlayer() {
  player.reset();
  active = null;
  $("stage-status").hidden = true;
  $("preparation").hidden = true;
  document.querySelector(".stage").classList.remove("waiting-edge");
  player.panes.forEach((p) =>
    player.overlay(p, "Choose a moment on the timeline."),
  );
  if ($("player-placeholder")) {
    $("player-placeholder").hidden = false;
    $("player-placeholder").textContent = "Choose a moment on the timeline.";
  }
  $("download").removeAttribute("href");
  $("download").setAttribute("aria-disabled", "true");
  $("clip-clock").textContent = "—";
  $("playback-state").textContent = "Paused";
  setIcon($("play"), "Play", "Play all cameras");
}
async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  const body = await response.json();
  if (!response.ok) {
    if (response.status === 401 && path != "/api/auth/login") signOutUI();
    throw new Error(body.error || "request_failed");
  }
  return body;
}
function signOutUI() {
  quickReview.reset();
  stopEventReview();
  clipTools.reset();
  captureGeneration++;
  viewerFullscreen.close().catch(() => {});
  clearInterval(refreshTimer);
  refreshTimer = null;
  follower.stop();
  clearPlayer();
  for (const id of [
    "health-dialog",
    "recordings-dialog",
    "events-dialog",
    "snapshot-dialog",
    "views-dialog",
    "preset-dialog",
    "volume-dialog",
  ])
    $(id).open = false;
  $("app").hidden = true;
  $("login").hidden = false;
}
$("logout").onclick = async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
    signOutUI();
  } catch {
    notice("Could not sign out. Please try again.");
  }
};
let archiveInitialized = false;
export async function boot({ startAtLatest = true, startInReview = true } = {}) {
  const me = await api("/api/auth/me");
  $("login").hidden = true;
  $("app").hidden = false;
  $("demo").hidden = !me.demo;
  $("demo-banner").hidden = !me.demo;
  presetKey = `camera-views:${me.username}`;
  try {
    legacyPresets = JSON.parse(localStorage.getItem(presetKey) || "[]");
  } catch {
    legacyPresets = [];
  }
  if (!Array.isArray(legacyPresets)) legacyPresets = [];
  try { presets = (await api("/api/views")).views; }
  catch { presets = []; notice("Saved views are temporarily unavailable."); }
  $("import-presets").hidden = !legacyPresets.length;
  await refreshStatus();
  const target = parseRecordingLink(location.hash);
  const validTarget = target && cameras.some(c => c.id === target.camera);
  archiveInitialized = false;
  if (startInReview && !target) quickReview.open();
  else await selectCamera(validTarget ? target.camera : cameras[0]?.id,
    { latest: target ? false : startAtLatest, at: validTarget ? target.at : null });
  if (target && !validTarget) notice("The camera in this recording link is not available.");
  renderPresets();
  quickReview.refreshSummary();
  clearInterval(refreshTimer);
  refreshTimer = setInterval(async () => {
    try {
      await refreshStatus();
      quickReview.refreshSummary();
      if (follower.enabled) { await follower.poll(); await loadMotionEvents(); }
      else if(archiveInitialized) await refreshTimeline();
    } catch {}
  }, 60000);
}
async function refreshStatus() {
  report = await api("/api/status");
  cameras = report.cameras;
  $("camera-count").textContent = cameras.length;
  renderCameras();

  const s = report.storage,
    known = s.all_version_bytes !== null,
    used = known ? s.all_version_bytes : s.indexed_current_bytes;
  $("storage-value").textContent = `${bytes(used)} / ${bytes(s.limit_bytes)}`;
  $("storage-meter").value = (used / s.limit_bytes) * 100;
  const staleStorage = known && Date.now() / 1000 - s.measured_at > 600;
  $("storage-summary-value").textContent = `${known ? "" : "~"}${(used / 1e9).toFixed(1)} / ${(s.limit_bytes / 1e9).toFixed(0)} GB${staleStorage ? " · stale" : ""}`;
  $("storage-summary").title = `${known ? "Shared camera storage" : "Indexed estimate"}: ${bytes(used)} of ${bytes(s.limit_bytes)}${staleStorage ? " · measurement is stale" : ""}. Open storage details.`;
  $("storage-summary").setAttribute("aria-label", $("storage-summary").title);
  $("storage-detail").textContent = known
    ? s.unfinished_bytes != null
      ? `All cameras and versions · ${bytes(s.unfinished_bytes)} in ${s.unfinished_uploads} unfinished upload(s) included · cleanup above 100 GB to 95 GB`
      : "All stored versions · shared across cameras"
    : report.demo
      ? "Sample data · production pool is shared"
      : "Indexed current files only. Total storage not verified.";
  const healthLabel = report.demo
    ? "Sample archive"
    : report.issues.length
      ? "Needs attention"
      : !report.notifications.configured ||
          !report.notifications.heartbeat_configured
        ? "Archive checks passing · monitoring incomplete"
        : "Archive healthy";
  setIcon($("health-button"), "Activity", healthLabel);
  $("health-button").classList.toggle(
    "problem",
    !report.demo && report.issues.length > 0,
  );
}
function renderCameras() {
  $("cameras").replaceChildren();
  for (const [index, c] of cameras.entries()) {
    const row = document.createElement("div");
    row.className = `camera-row${selectedIds.includes(c.id) ? " included" : ""}${camera?.id === c.id ? " focused" : ""}`;
    row.dataset.camera = c.id;
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = selectedIds.includes(c.id);
    check.setAttribute("aria-label", `Include ${c.name}`);
    check.onchange = () =>
      changeSelection(() => toggleCamera(c.id)).catch(showFailure);
    const b = document.createElement("button");
    b.className = "camera-choice";
    b.title = `Focus ${c.name}`;
    b.setAttribute("aria-label", `Focus ${c.name}`);
    const initial = document.createElement("span");
    initial.className = "camera-initial";
    initial.textContent = String(index + 1).padStart(2, "0");
    const title = document.createElement("strong");
    title.textContent = c.name;
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = c.count;
    const dot = document.createElement("span");
    dot.className = "coverage-dot";
    dot.setAttribute("aria-hidden", "true");
    b.append(initial, title, count, dot);
    b.onclick = () =>
      changeSelection(async () => {
        if (!selectedIds.includes(c.id)) await toggleCamera(c.id);
        if (selectedIds.includes(c.id)) await focusCamera(c.id);
      }).catch(showFailure);
    row.append(check, b);
    $("cameras").append(row);
  }
}
function updateTimezone() {
  const zone = camera?.timezone || "UTC";
  $("timezone").textContent = new Intl.DateTimeFormat("en", {
    timeZone: zone,
    timeZoneName: "short",
  })
    .formatToParts(new Date((selection || Date.now() / 1000) * 1000))
    .find((p) => p.type === "timeZoneName").value;
  $("timezone").title = zone;
}
function showFailure() {
  notice(
    "Could not load recordings. Check the connection and try selecting the date again.",
  );
}
async function selectCamera(id, { latest = true, at = null } = {}) {
  archiveInitialized = true;
  stopEventReview();
  clearEvents();
  follower.stop();
  camera = cameras.find((c) => c.id === id);
  if (!camera) {
    notice("No cameras are configured.");
    return;
  }
  clearPlayer();
  selectedIds = [id];
  buildPanes();
  renderCameras();
  $("camera-name").textContent = camera.name;
  updateTimezone();
  pendingLinkedTime = at;
  $("date").value = localDay(at ?? camera.newest ?? Date.now() / 1000);
  // Start directly at the newest completed edge. Preparing the day's first
  // recording here wastes a cold download before Follow latest can begin.
  data = null;
  timelines = new Map();
  notice("");
  $("coverage").textContent = "Finding latest recordings…";
  if (latest) await follower.start();
  else await loadDay(at);
}
async function loadDay(target = null) {
  stopEventReview();
  clearEvents();
  pendingLinkedTime = target;
  const sequence = ++loadSequence;
  clearPlayer();
  data = null;
  notice("");
  $("coverage").textContent = "Loading recordings…";
  try {
    const result = await api(
      `/api/cameras/${encodeURIComponent(camera.id)}/timeline?date=${encodeURIComponent($("date").value)}`,
    );
    if (sequence !== loadSequence) return;
    data = result;
    selection = target ?? data.clips[0]?.start ?? data.start;
    await loadSyncDay();
    if (sequence !== loadSequence) return;
    setView(selection);
    renderClips();
    $("coverage").textContent =
      `${duration(data.covered_seconds)} recorded · ${data.mode === "motion" ? "event recording" : "continuous recording"}`;
    if (target !== null) {
      await openLinkedTime(target);
    } else if (selectedClips().length) {
      const first = selectedClips().sort((a, b) => a.start - b.start)[0];
      selection = first.start;
      setView(selection);
      await choose(first, selection, false);
    } else {
      player.time = selection;
      $("playback-state").textContent = "No recordings";
      notice("No recordings are available for this date.");
    }
  } catch {
    if (sequence === loadSequence) {
      data = null;
      renderClips();
      draw();
      showFailure();
    }
  }
}
$("date").onchange = () => {
  follower.stop();
  loadDay();
};
function changeDay(days) {
  follower.stop();
  const date = new Date($("date").value + "T12:00:00Z");
  date.setUTCDate(date.getUTCDate() + days);
  $("date").value = date.toISOString().slice(0, 10);
  loadDay();
}
$("day-back").onclick = () => changeDay(-1);
$("day-next").onclick = () => changeDay(1);
$("go-time").onclick = async () => {
  const time = normalizeTime($("time-jump").value);
  if (!time) {
    notice("Enter a 24-hour time, such as 14:30:00.");
    $("time-jump").focus();
    return;
  }
  $("time-jump").value = time;
  try {
    const result = await api(
      `/api/cameras/${encodeURIComponent(camera.id)}/moment?date=${encodeURIComponent($("date").value)}&time=${encodeURIComponent($("time-jump").value)}`,
    );
    if (result.times.length > 1) {
      notice(
        "This time occurs twice because of daylight saving. Choose the occurrence on the timeline.",
      );
      return;
    }
    setView(result.times[0]);
    selectTime(result.times[0]);
  } catch {
    notice("That time is not available on this date. Check the date and time.");
  }
};
$("time-jump").onkeydown = (e) => {
  if (e.key === "Enter") $("go-time").click();
};
function setView(center) {
  if (!data) return;
  const span = Number($("zoom").value) || data.end - data.start;
  viewStart = Math.max(
    data.start,
    Math.min(center - span / 2, data.end - span),
  );
  viewEnd = Math.min(data.end, viewStart + span);
  $("scrub").min = String(viewStart);
  $("scrub").max = String(viewEnd);
  $("scrub").value = String(Math.max(viewStart, Math.min(selection, viewEnd)));
  draw();
}
$("zoom").onchange = () => setView(selection);
function clearEvents() {
  eventSequence++; eventResult = null; eventKey = ''; markerCache = null;
  $("event-markers").replaceChildren();
  $("motion-legend").hidden = true;
  setIcon($("events-button"), "Activity", "Motion events");
}
async function loadMotionEvents() {
  if (!camera || !data) return null;
  const key = `${camera.id}:${$("date").value}`, sequence = ++eventSequence;
  if (eventKey !== key) { eventResult = null; markerCache = null; }
  eventKey = key;
  try {
    const result = await api(`/api/cameras/${encodeURIComponent(camera.id)}/events?date=${encodeURIComponent($("date").value)}`);
    if (sequence !== eventSequence || key !== `${camera.id}:${$("date").value}`) return null;
    eventResult = result;
    setIcon($("events-button"), "Activity", `Motion events (${result.events.length})`, String(result.events.length));
    $("motion-legend").hidden = !result.events.length;
    draw();
    return result;
  } catch (error) {
    if (sequence === eventSequence) {
      clearEvents();
      setIcon($("events-button"), "Activity", "Motion events unavailable — retry");
    }
    throw error;
  }
}
function renderEventMarkers(width) {
  const events = eventResult?.events || [];
  if (markerCache?.events === events && markerCache.start === viewStart && markerCache.end === viewEnd && markerCache.width === width) return;
  markerCache = {events,start:viewStart,end:viewEnd,width};
  $("event-markers").replaceChildren();
  for (const group of markerGroups(events,viewStart,viewEnd,width)) {
    const button = document.createElement('button'), first = group.events[0];
    button.className = 'event-marker'; button.type = 'button';
    button.style.left = `${Math.max(12,Math.min(width-12,group.x))}px`;
    button.textContent = group.events.length > 1 ? String(group.events.length) : '◆';
    button.title = button.ariaLabel = group.events.length > 1
      ? `${group.events.length} motion events near ${formatTime(first.first_at)}. Open events.`
      : `Motion at ${formatTime(first.first_at)} · ${camera.name}`;
    button.onclick = () => group.events.length > 1 ? $("events-dialog").open = true : watchMotion(first);
    $("event-markers").append(button);
  }
}
function stopEventReview() {
  eventReview = null; reviewBusy = false; reviewGeneration++;
  $("events-button").setAttribute('aria-pressed','false');
  $("browse-mode").setAttribute('aria-pressed',String(!follower.enabled));
  setIcon($("previous"),'SkipBack','Previous recording');
  setIcon($("next"),'SkipForward','Next recording');
}
async function watchMotion(event) {
  stopEventReview(); follower.stop(); pendingLinkedTime = null;
  if (eventWindows([event]).length) startEventReview([event]);
  else {
    clearPlayer(); pendingLinkedTime = event.start;
    await openLinkedTime(event.start);
  }
}
function startEventReview(events) {
  const windows = eventWindows(events);
  if (!windows.length) { notice('No complete event recordings are available yet.'); return; }
  stopEventReview(); follower.stop(); pendingLinkedTime = null;
  eventReview = windows;
  $("events-button").setAttribute('aria-pressed','true');
  $("browse-mode").setAttribute('aria-pressed','false');
  setIcon($("previous"),'SkipBack','Previous event');
  setIcon($("next"),'SkipForward','Next event');
  notice(''); setView(windows[0].start);
  player.seek(windows[0].start,true).catch(showFailure);
}
function advanceEventReview(time) {
  if (reviewBusy || !eventReview) return;
  const step = reviewStep(eventReview,time), generation = reviewGeneration;
  if (!step.done && step.jump === null) return;
  reviewBusy = true;
  queueMicrotask(async () => {
    if (generation !== reviewGeneration) return;
    try {
      if (step.done) {
        player.setPlaying(false);
        await player.seek(Math.max(0,step.time-.05),false);
        if (generation === reviewGeneration) notice('End of events. Press Play to replay, or choose another date.');
      } else {
        setView(step.jump); await player.seek(step.jump,true);
      }
    } catch { showFailure(); }
    finally { if (generation === reviewGeneration) reviewBusy = false; }
  });
}
function pan(direction) {
  if (!data) return;
  const width = viewEnd - viewStart;
  setView((viewStart + viewEnd) / 2 + direction * width * 0.75);
}
$("pan-back").onclick = () => pan(-1);
$("pan-next").onclick = () => pan(1);
function draw() {
  const canvas = $("timeline"),
    box = canvas.getBoundingClientRect(),
    ratio = window.devicePixelRatio || 1;
  const compact = matchMedia("(orientation: landscape) and (max-height: 600px) and (max-width: 1100px)").matches;
  const expanded = expandedLanes && !compact;
  const laneCount = expanded
    ? selectedIds.length
    : Math.min(2, selectedIds.length);
  const height = compact ? 40 : expanded ? 26 + laneCount * 18 : 64;
  canvas.parentElement.style.height = `${height}px`;
  const pixelWidth = Math.max(1, Math.round(box.width * ratio)),
    pixelHeight = Math.round(height * ratio);
  if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
  if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, box.width, height);
  const w = box.width;
  if (!data || !w) return;
  const x = (t) => ((t - viewStart) / (viewEnd - viewStart)) * w;
  const lane = (clips, y, h, color, gaps = []) => {
    ctx.fillStyle = "#141d28";
    ctx.fillRect(0, y, w, h);
    for (const gap of gaps) {
      const a = Math.max(0, x(gap.start)),
        b = Math.min(w, x(gap.end));
      if (b <= a) continue;
      ctx.save();
      ctx.beginPath();
      ctx.rect(a, y, b - a, h);
      ctx.clip();
      ctx.strokeStyle = "#43536755";
      for (let j = a - h; j < b + h; j += 7) {
        ctx.beginPath();
        ctx.moveTo(j, y + h);
        ctx.lineTo(j + h, y);
        ctx.stroke();
      }
      ctx.restore();
    }
    ctx.fillStyle = color;
    for (const c of clips) {
      const a = Math.max(0, x(c.start)),
        b = Math.min(w, x(c.end));
      if (b > a) ctx.fillRect(a, y, Math.max(1, b - a), h);
    }
  };
  ctx.font = "10px ui-monospace, monospace";
  for (let i = 0; i <= 4; i++) {
    const t = viewStart + ((viewEnd - viewStart) * i) / 4,
      px = x(t);
    ctx.fillStyle = "#7e8fa4";
    ctx.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
    ctx.fillText(formatTime(t, false).split(" ")[0], px, 11);
    ctx.strokeStyle = "#ffffff08";
    ctx.beginPath();
    ctx.moveTo(px, 16);
    ctx.lineTo(px, height);
    ctx.stroke();
  }
  const previewLane = (id,y,h) => {
    const range=player.live?.cameras[id];
    if(!range) return;
    for(const part of range.ranges || [range]) {
      const a=Math.max(0,x(part.start)),b=Math.min(w,x(part.end));
      if(b>a) {ctx.fillStyle="#67e8f9";ctx.fillRect(a,y,Math.max(2,b-a),h);}
    }
  };
  $("preview-legend").hidden=!player.live;
  if (expanded) {
    selectedIds.forEach((id, i) => {
      const d = timelines.get(id);
      lane(
        d?.clips || [],
        22 + i * 18,
        14,
        id === camera.id ? "#34d399" : "#60a5fa",
        d?.gaps || [],
      );
      previewLane(id,22+i*18,14);
      ctx.fillStyle = "#e7f3ff";
      ctx.font = "9px system-ui";
      ctx.textAlign = "left";
      ctx.fillText(cameras.find((c) => c.id === id).name, 5, 32 + i * 18);
    });
  } else {
    lane(data.clips, compact ? 18 : 22, compact ? 11 : 21, "#34d399", data.gaps);
    previewLane(camera.id,compact ? 18 : 22,compact ? 11 : 21);
    const others = selectedIds.filter((id) => id !== camera.id);
    if (others.length) {
      lane([], compact ? 32 : 47, compact ? 6 : 13, "#60a5fa");
      if (
        !densityCache ||
        densityCache.timelines !== timelines ||
        densityCache.focus !== camera.id ||
        densityCache.start !== viewStart ||
        densityCache.end !== viewEnd
      )
        densityCache = {
          timelines,
          focus: camera.id,
          start: viewStart,
          end: viewEnd,
          bands: coverageBands(others, timelines, viewStart, viewEnd),
        };
      for (const band of densityCache.bands) {
        if (!band.count) continue;
        ctx.fillStyle = `rgba(96,165,250,${0.2 + (0.8 * band.count) / others.length})`;
        ctx.fillRect(
          x(band.start),
          compact ? 32 : 47,
          Math.max(1, x(band.end) - x(band.start)),
          compact ? 6 : 13,
        );
      }
    }
  }
  if (eventResult) {
    ctx.fillStyle = '#fbbf2455';
    for (const event of eventResult.events) {
      const a = Math.max(0,x(event.start)), b = Math.min(w,x(event.end));
      if (b>a) ctx.fillRect(a,compact ? 27 : 39,b-a,4);
    }
  }
  renderEventMarkers(w);
  const px = x(selection);
  if (px >= 0 && px <= w) {
    ctx.fillStyle = "#ecfff7";
    ctx.fillRect(px - 1, 16, 2, height - 16);
    ctx.beginPath();
    ctx.moveTo(px - 4, 15);
    ctx.lineTo(px + 4, 15);
    ctx.lineTo(px, 20);
    ctx.fill();
  }
  $("timeline-position").textContent =
    `${formatTime(viewStart, false)} – ${formatTime(viewEnd, false)}`;
  $("selected-time").textContent = formatTime(selection);
  $("scrub").max=String(Math.max(viewStart,Math.min(viewEnd,recordingTime(Infinity,availableRanges()) ?? viewStart)));
  $("scrub").setAttribute("aria-valuetext", formatTime(selection));
  for (const row of $("cameras").children) {
    const present = timelines
      .get(row.dataset.camera)
      ?.clips.some((c) => c.start <= selection && c.end > selection);
    row.querySelector(".coverage-dot")?.classList.toggle("recorded", !!present);
  }
}
new ResizeObserver(draw).observe($("timeline"));
$("timeline").addEventListener(
  "wheel",
  (e) => {
    if (!data) return;
    e.preventDefault();
    if (!e.shiftKey && !e.deltaX) {
      const values = [300, 900, 3600, 21600, 0];
      const i = values.indexOf(Number($("zoom").value));
      $("zoom").value = String(
        values[
          Math.max(0, Math.min(values.length - 1, i + Math.sign(e.deltaY)))
        ],
      );
      setView(selection);
    } else {
      const delta = e.deltaX || e.deltaY;
      setView(
        (viewStart + viewEnd) / 2 + (delta * (viewEnd - viewStart)) / 600,
      );
    }
  },
  { passive: false },
);
function availableRanges() {
  const archive = selectedIds.flatMap(id=>timelines.get(id)?.clips || []);
  return [...archive, ...(player.live?.ranges || Object.values(player.live?.cameras || {}).flatMap(c=>c.ranges || [c]))];
}
function updateSeekControls() {
  const ranges=availableRanges(), end=recordingTime(Infinity,ranges);
  const tracking=follower.enabled && (!player.live || player.liveTracking !== false);
  $("forward").disabled=tracking || end===null || selection+10>end;
  $("next").disabled=tracking || !(data?.clips || []).some(c=>c.start>selection+.1);
  if (eventReview) {
    const index = reviewStep(eventReview, selection).index ?? eventReview.length-1;
    $("previous").disabled = index <= 0;
    $("next").disabled = index >= eventReview.length-1;
  } else $("previous").disabled = false;
}
function selectTime(t, play = player.playing) {
  stopEventReview();
  pendingLinkedTime = null;
  if (!data) return;
  const bounded=recordingTime(t,availableRanges());
  if(bounded===null) return;
  const live=player.live;
  const start=live && Math.max(...Object.values(live.cameras).map(c=>c.start));
  if(live && bounded>=start && bounded<live.end) {
    selection=Math.min(bounded,live.target);
    player.time=selection;
    player.liveTracking=selection>=live.target-.5;
    player.liveSeekPending=true;
    player.liveSeekForce=true;
    player.playing=play;
    follower.wanted=play;
    player.emit();
  } else {
    follower.stop();
    selection=bounded;
    player.seek(selection, play);
  }
  notice("");
  updateSeekControls();
}
$("scrub").oninput = (e) => {
  selection = Number(e.target.value);
  draw();
};
$("scrub").onchange = (e) => selectTime(Number(e.target.value));
let dragging = false,
  resumeAfterDrag = false;
function pointer(e, seek = false) {
  const rect = $("timeline").getBoundingClientRect();
  selection =
    viewStart +
    Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) *
      (viewEnd - viewStart);
  $("scrub").value = String(selection);
  draw();
  if (seek) selectTime(selection, resumeAfterDrag);
}
$("timeline").onpointerdown = (e) => {
  if (!data) return;
  dragging = true;
  resumeAfterDrag = player.playing;
  e.currentTarget.setPointerCapture(e.pointerId);
  if(follower.enabled) follower.wanted=false;
  player.setPlaying(false);
  pointer(e);
};
$("timeline").onpointermove = (e) => {
  if (dragging) pointer(e);
  else if (data) {
    const r = $("timeline").getBoundingClientRect(),
      t =
        viewStart +
        Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) *
          (viewEnd - viewStart);
    const names = selectedIds
      .filter((id) =>
        timelines.get(id)?.clips.some((c) => c.start <= t && c.end > t),
      )
      .map((id) => cameras.find((c) => c.id === id).name);
    $("timeline-tooltip").textContent =
      `${formatTime(t)}\n${player.live?.cameras[camera.id]?.start <= t && t < player.live.cameras[camera.id].end ? "Incoming preview · not archived yet" : names.length ? names.join(", ") : "No recording"}`;
    $("timeline-tooltip").hidden = false;
    $("timeline-tooltip").style.left =
      `${Math.max(0, Math.min(r.width - 220, e.clientX - r.left))}px`;
  }
};
$("timeline").onpointerup = (e) => {
  if (dragging) {
    dragging = false;
    pointer(e, true);
  }
};
$("timeline").onpointercancel = () => {
  if (dragging) {
    if(follower.enabled) follower.wanted=resumeAfterDrag;
    player.setPlaying(resumeAfterDrag);
  }
  dragging = false;
};
$("timeline").onpointerleave = () => ($("timeline-tooltip").hidden = true);
$("expand-lanes").onclick = () => {
  expandedLanes = !expandedLanes;
  $("expand-lanes").setAttribute("aria-pressed", String(expandedLanes));
  draw();
};
async function choose(clip, target = clip.start, play = false) {
  if (!clip) return;
  stopEventReview();
  pendingLinkedTime = null;
  follower.stop();
  notice("");
  await player.seek(target, play);
}
function renderClips() {
  $("clip-list").replaceChildren();
  $("clip-count").textContent = data ? `${data.clips.length} clips` : "";
  $("recordings-camera").textContent = camera
    ? `${camera.name} · ${$("date").value} · Original files`
    : "";
  let lastHour = "";
  for (const c of data?.clips || []) {
    const hour = formatTime(c.start, false).slice(0, 2) + ":00";
    if (hour !== lastHour) {
      const heading = document.createElement("h3");
      heading.className = "clip-hour";
      heading.textContent = hour;
      $("clip-list").append(heading);
      lastHour = hour;
    }
    const b = document.createElement("wa-button");
    b.className = `clip${active?.id === c.id ? " active" : ""}`;
    b.setAttribute("aria-pressed", String(active?.id === c.id));
    const title = document.createElement("strong");
    title.textContent = formatTime(c.start);
    const detail = document.createElement("span");
    detail.textContent = `${duration(c.duration)} · ${bytes(c.size)}`;
    b.append(title, detail);
    if (c.timestamp_note) {
      const note = document.createElement("span");
      note.textContent = c.timestamp_note;
      b.append(note);
    }
    b.onclick = () => {
      setView(c.start);
      $("recordings-dialog").open = false;
      choose(c, c.start, true).catch(showFailure);
    };
    const row = document.createElement("div");
    row.className = "clip-item";
    const download = document.createElement("a");
    download.className = "button";
    download.href = `/api/recordings/${c.id}/download`;
    setIcon(
      download,
      "Download",
      `Download clip from ${formatTime(c.start)} (${duration(c.duration)})`,
    );
    row.append(b, download);
    $("clip-list").append(row);
  }
}
$("speed").onchange = (e) => player.setSpeed(Number(e.target.value));
$("back").onclick = () => {
  if (data) selectTime(Math.max(data.start, selection - 10));
};
$("forward").onclick = () => { if (!$("forward").disabled) selectTime(selection + 10); };
$("play").onclick = () => {
  if (!data) return;
  if (eventReview && !player.playing && selection >= eventReview.at(-1).end-.1) {
    notice(''); setView(eventReview[0].start);
    player.seek(eventReview[0].start,true).catch(showFailure);
    return;
  }
  player.autoplayBlocked = false;
  if (follower.enabled) {
    follower.wanted = !player.playing;
    player.setPlaying(follower.wanted);
    return;
  }
  if (!selectedClips().length) {
    notice("No recordings are available for this date.");
    return;
  }
  notice("");
  player.setPlaying(!player.playing);
};
$("volume").oninput = (e) => {
  player.volume = Number(e.target.value);
  player.applyAudio();
};
$("audio-camera").onchange = (e) => {
  player.audio = e.target.value;
  player.applyAudio();
};
function adjacent(direction) {
  if (eventReview) {
    const index = reviewStep(eventReview,selection).index ?? eventReview.length-1;
    const target = eventReview[index+direction];
    if (target) { setView(target.start); player.seek(target.start,true).catch(showFailure); }
    return;
  }
  if (!data || (direction > 0 && $("next").disabled)) return;
  const i = data.clips.findIndex((c) => c.id === active?.id),
    clip = data.clips[i + direction];
  if (clip) {
    setView(clip.start);
    choose(clip, clip.start, true).catch(showFailure);
  }
}
$("previous").onclick = () => adjacent(-1);
$("next").onclick = () => adjacent(1);
$("jump").onclick = () => {
  const clip = nextGap;
  if (clip) {
    setView(clip.start);
    choose(clip, clip.start, true).catch(showFailure);
  }
};
$("health-button").onclick = async () => {
  try {
    await refreshStatus();
    $("health-details").replaceChildren();
    $("monitoring-details").replaceChildren();
    const summary = document.createElement("div");
    summary.className = "health-summary";
    summary.textContent = report.demo
      ? "Generated sample archive · not live health data"
      : report.issues.length
        ? "Archive needs attention"
        : "Archive checks are passing";
    $("health-details").append(summary);
    for (const issue of report.issues) {
      const p = document.createElement("p");
      p.className = "problem";
      p.textContent = issue.message;
      $("health-details").append(p);
    }
    const section = document.createElement("section");
    section.className = "health-section";
    const heading = document.createElement("h3");
    heading.textContent = "Upload recency";
    section.append(heading);
    const row = (parent, label, value, badge = false) => {
      const el = document.createElement("div");
      el.className = "health-row";
      const a = document.createElement("span"),
        b = document.createElement("span");
      a.textContent = label;
      b.textContent = value;
      if (badge) b.className = "badge";
      el.append(a, b);
      parent.append(el);
    };
    for (const c of report.cameras)
      row(
        section,
        c.name,
        c.uploaded
          ? new Date(c.uploaded * 1000).toLocaleString()
          : "Awaiting first recording",
      );
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent =
      "Last completed upload. Upload silence does not establish that a camera is offline.";
    section.append(note);
    $("health-details").append(section);
    row(
      $("monitoring-details"),
      "Phone notifications",
      report.notifications.configured ? "Configured" : "Not connected",
      !report.notifications.configured,
    );
    row(
      $("monitoring-details"),
      "Whole-server monitoring",
      report.notifications.heartbeat_configured
        ? "Configured"
        : "Not connected",
      !report.notifications.heartbeat_configured,
    );
    const hint = document.createElement("p");
    hint.className = "muted";
    hint.textContent =
      "A successful test confirms acceptance by the notification service. Confirm delivery on your phone.";
    $("monitoring-details").append(hint);
    $("test-alert").disabled = !report.notifications.configured;
    $("subscribe-alerts").hidden = !report.notifications.configured;
    $("alert-result").textContent = "";
    $("health-dialog").open = true;
  } catch {
    notice("Could not refresh archive health.");
  }
};
$("close-health").onclick = () => ($("health-dialog").open = false);
$("storage-summary").onclick = () => $("health-button").click();
$("subscribe-alerts").onclick = async () => {
  try {
    const result = await api('/api/health/subscription');
    const url = new URL(result.url);
    const text = `ntfy server: ${url.origin}\nTopic: ${url.pathname.slice(1)}\nKeep this topic private. In ntfy, subscribe to it and enable notifications. Then send a test here.`;
    $("alert-result").textContent = text;
  } catch { $("alert-result").textContent = 'Could not load subscription details.'; }
};
$("test-alert").onclick = async () => {
  $("test-alert").disabled = true;
  try {
    await api("/api/health/test-alert", { method: "POST" });
    $("alert-result").textContent =
      "Accepted by the notification service. Check your phone to confirm delivery.";
  } catch {
    $("alert-result").textContent =
      "The test could not be sent. Check notification configuration and try again in a minute.";
  } finally {
    $("test-alert").disabled = !report?.notifications.configured;
  }
};

async function openLinkedTime(target) {
  selection = target;
  setView(target);
  const clip = data?.clips.find(c => c.start <= target && c.end > target);
  if (clip) {
    pendingLinkedTime = null;
    await choose(clip, target, false);
  } else {
    player.time = target;
    $("clip-clock").textContent = formatTime(target);
    $("playback-state").textContent = "Recording unavailable";
    player.panes.forEach(p => player.overlay(p, "No archived recording at this time yet."));
    notice("This recording has not arrived, is in a gap, or has expired. The timeline will check for arriving footage automatically.");
  }
}
window.addEventListener("hashchange", () => {
  const target = parseRecordingLink(location.hash);
  if (!target || $("app").hidden) return;
  changeSelection(async () => {
    if (!cameras.some(c => c.id === target.camera)) {
      notice("The camera in this recording link is not available."); return;
    }
    await selectCamera(target.camera, {latest:false, at:target.at});
  }).catch(showFailure);
});

async function refreshTimeline() {
  if (!camera || !data) return;
  const cid = camera.id,
    date = $("date").value,
    result = await api(
      `/api/cameras/${encodeURIComponent(cid)}/timeline?date=${encodeURIComponent(date)}`,
    );
  if (camera.id !== cid || $("date").value !== date) return;
  data = result;
  await loadSyncDay();
  renderClips();
  if (pendingLinkedTime !== null) await openLinkedTime(pendingLinkedTime);
  draw();
  $("coverage").textContent =
    `${duration(data.covered_seconds)} recorded · ${data.mode === "motion" ? "event recording" : "continuous recording"}`;
}
$("refresh").onclick = async () => {
  try {
    await refreshStatus();
    await refreshTimeline();
    notice("Recording list updated.");
  } catch {
    showFailure();
  }
};

let syncGeneration = 0;
const player = new ArchivePlayer({
  api,
  panes: [],
  message: (message) => notice(message),
  update: ({ time, playing, waiting, edgeWaiting, atEnd, preparationText }) => {
    if (!data) return;
    if (eventReview && (playing || atEnd) && !waiting) advanceEventReview(time);
    if (!dragging) selection = time;
    setIcon(
      $("play"),
      playing ? "Pause" : "Play",
      playing ? "Pause all cameras" : "Play all cameras",
    );
    $("play").setAttribute(
      "aria-label",
      playing ? "Pause all cameras" : "Play all cameras",
    );
    if (
      !waiting &&
      $("notice-text").textContent.startsWith("Preparing a smaller stream.")
    )
      notice("");
    $("playback-hint").textContent = follower.enabled
      ? follower.hasFootage
        ? `${player.live ? (player.liveTracking === false ? "Replay · " : "Preview · ") : ""}${player.liveEstimated ? "~" : ""}${duration(Math.max(0, Date.now() / 1000 - time))} behind`
        : "Waiting for first upload"
      : eventReview ? "Events only · quiet time skipped" : "";
    if (follower.enabled && time > viewEnd - 10) setView(time);
    updateSeekControls();
    document.querySelector(".stage").classList.toggle("live-preview", Boolean(player.live));
    const atEdge = edgeWaiting || Boolean(player.live && waiting &&
      performance.now()-(player.liveStallSince ?? performance.now())>1500);
    $("stage-status").hidden = !atEdge && !atEnd;
    $("stage-status").classList.toggle("is-checking", atEdge && playing);
    $("stage-status").textContent = atEnd
      ? "End of recordings · last frame held"
      : playing ? "Waiting for next upload · resumes automatically"
        : "Latest available frame · paused";
    document.querySelector(".stage").classList.toggle("waiting-edge", atEdge);
    $("preparation").hidden = Boolean(player.live) || !waiting || edgeWaiting;
    for (const p of player.panes)
      p.overlay.setAttribute("aria-hidden", String(atEdge));
    $("playback-state").textContent =
      atEnd ? "End of recordings" : edgeWaiting && playing
        ? "Waiting for next upload"
        : waiting
          ? (player.live ? "Waiting for camera…" : preparationText || "Buffering…")
          : playing
            ? "Playing"
            : "Paused";
    $("clip-clock").textContent = formatTime(selection);
    $("scrub").value = String(selection);

    const clip =
      data.clips.find((c) => c.start <= time && c.end > time) || null;
    if (clip?.id !== active?.id) {
      active = clip;
      if (clip) {
        $("download").href = `/api/recordings/${clip.id}/download`;
        $("download").removeAttribute("aria-disabled");
      } else {
        $("download").removeAttribute("href");
        $("download").setAttribute("aria-disabled", "true");
      }
      renderClips();
    }
    draw();
  },
});
const follower = new FollowLatest({
  player,
  api,
  cameraIds: () => [...selectedIds],
  canPlay: () => !document.hidden && navigator.onLine,
  message: notice,
  changed: () => {
    $("follow-latest").setAttribute("aria-pressed", String(follower.enabled));
    $("browse-mode").setAttribute("aria-pressed", String(!follower.enabled));
    if (!follower.enabled) {
      $("playback-hint").textContent = "";
      $("stage-status").hidden = true;
      document.querySelector(".stage").classList.remove("waiting-edge");
    }
  },
  metadata: async (snapshot, target) => {
    const day = localDay(target),
      cid = camera.id;
    if (snapshot.revision === follower.revision && $("date").value === day)
      return;
    const result = await api(
      `/api/cameras/${encodeURIComponent(cid)}/timeline?date=${day}`,
    );
    if (!follower.enabled || cid !== camera.id) return;
    $("date").value = day;
    data = result;
    selection = target;
    await loadSyncDay();
    if (!follower.enabled || cid !== camera.id) return;
    setView(target);
    renderClips();
    $("coverage").textContent = `${duration(data.covered_seconds)} recorded`;
    notice("");
  },
});
$("browse-mode").onclick = () => {
  stopEventReview();
  follower.stop();
  player.setPlaying(false);
};
$("follow-latest").onclick = async () => {
  stopEventReview();
  pendingLinkedTime = null;
  if (follower.busy) return;
  notice("");
  $("speed").value = "1";
  player.setSpeed(1);
  await follower.start();
};
$("volume-button").onclick = () => ($("volume-dialog").open = true);
$("views-button").onclick = async () => {
  $("views-dialog").open = true;
  try {
    presets = (await api("/api/views")).views;
    renderPresets();
  } catch { notice("Could not refresh saved views. Check your connection."); }
};
$("recordings-button").onclick = () => {
  $("recordings-dialog").open = true;
};
$("events-button").onclick = () => { $("events-dialog").open = true; };
setIcon($("events-button"), "Activity", "Motion events");
setIcon($("motion-refresh"), "RefreshCw", "Refresh events");
const clipTools = initializeClips({ api, getCamera: () => camera, getTime: () => selection, getDate: () => $("date").value, getEnd: () => Math.max(0,...(data?.clips || []).map(c => c.end)), selectTime, formatTime,
  loadEvents: loadMotionEvents, watchEvent: (event) => watchMotion(event),
  playEvents: () => startEventReview(eventResult?.events || []),
});
const quickReview = initializeQuickReview({api, clientId:player.clientId,
  isDemo:()=>!$("demo-banner").hidden,
  onOpen:async()=>{
    await viewerFullscreen.close();
    stopEventReview(); follower.stop(); player.reset({hold:true});
  },
  onClose:mode=>{
    if(mode==='latest' || !archiveInitialized) selectCamera(camera?.id || cameras[0]?.id,{latest:mode==='latest'}).catch(showFailure);
  },
  openEvent:item=>changeSelection(async()=>{
    await selectCamera(item.camera,{latest:false,at:item.event_start});
    const result=await loadMotionEvents();
    const event=result?.events.find(e=>e.id===item.event_id);
    if(event) await watchMotion(event);
    else notice('The full event is no longer available.');
  }).catch(showFailure),
});
let capturedImage = null, captureGeneration = 0;
$("capture-image").onclick = async () => {
  const pane = player.panes.find((p) => p.cid === camera?.id);
  if (!pane || pane.wrap.dataset.state === "gap" || !pane.wrap.classList.contains("has-picture")) {
    notice("Play a recording before capturing an image.");
    return;
  }
  const version = ++captureGeneration;
  const frameTime = pane.lastFrameUtc || selection, cameraName = camera.name;
  const held = !pane.still.hidden;
  const source = held ? pane.still : pane.video;
  const width = held ? source.width : source.videoWidth;
  const height = held ? source.height : source.videoHeight;
  if (!width || !height) return;
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, 3840 / width, 2160 / height);
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  try {
    canvas.getContext("2d").drawImage(source, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", .92));
    if (!blob) throw Error("No image");
    if (version !== captureGeneration) return;
    const time = frameTime;
    const name = `camera-${pane.cid}-${new Date(time * 1000).toISOString().replaceAll(":", "-")}.jpg`;
    if (capturedImage) URL.revokeObjectURL(capturedImage.url);
    capturedImage = { file: new File([blob], name, { type: "image/jpeg" }), url: URL.createObjectURL(blob) };
    // Data URL is confined to this dialog; no footage or image is uploaded.
    $("snapshot-preview").src = canvas.toDataURL("image/jpeg", .92);
    $("snapshot-detail").textContent = `${cameraName} · ${formatTime(time)} · ${canvas.width} × ${canvas.height}${held ? " · held-frame preview" : ""}`;
    $("snapshot-download").href = capturedImage.url;
    $("snapshot-download").download = name;
    $("snapshot-message").textContent = "";
    $("snapshot-share").hidden = !navigator.canShare?.({ files: [capturedImage.file] });
    $("snapshot-dialog").open = true;
  } catch { notice("This frame could not be captured. Try again once video has loaded."); }
  finally { canvas.width = canvas.height = 0; }
};
$("snapshot-share").onclick = async () => {
  if (!capturedImage) return;
  try { await navigator.share({ files: [capturedImage.file], title: "Camera Control image" }); }
  catch (error) {
    if (error.name !== "AbortError") $("snapshot-message").textContent = "Sharing is unavailable here. Use Download JPEG, or save the preview image.";
  }
};
$("snapshot-dialog").addEventListener("wa-after-hide", () => {
  if (capturedImage) URL.revokeObjectURL(capturedImage.url);
  capturedImage = null;
  $("snapshot-preview").removeAttribute("src");
  $("snapshot-download").removeAttribute("href");
});
$("dismiss-notice").onclick = () => notice("");
$("rail-toggle").onclick = () => {
  const drawer = innerWidth <= 760 || $("app").classList.contains("viewer-expanded") ||
    matchMedia("(orientation: landscape) and (max-height: 600px) and (max-width: 1100px)").matches;
  if (drawer) $("app").classList.toggle("rail-open");
  else $("app").classList.toggle("rail-collapsed");
  $("rail-toggle").setAttribute(
    "aria-expanded",
    String(
      drawer
        ? $("app").classList.contains("rail-open")
        : !$("app").classList.contains("rail-collapsed"),
    ),
  );
};

function configurePlayer() {
  const ids = selectedIds;
  const ends = selectedClips().map((c) => c.end);
  player.configure(
    ids,
    follower.enabled && follower.end
      ? follower.end
      : Math.min(data?.end || Infinity, Math.max(data?.start || 0, ...ends)),
  );
  const previous = $("audio-camera").value || "muted";
  $("audio-camera").replaceChildren();
  for (const [value, text] of [
    ["muted", "Muted"],
    ...ids.map((id) => [id, cameras.find((c) => c.id === id).name]),
  ]) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = text;
    $("audio-camera").append(option);
  }
  $("audio-camera").value = ids.includes(previous) ? previous : "muted";
  player.audio = $("audio-camera").value;
  player.applyAudio();
}
async function loadSyncDay() {
  const seq = ++syncGeneration;
  const ids = [...selectedIds];
  const results = await Promise.all(
    ids.map((id) =>
      id === camera.id
        ? data
        : api(
            `/api/cameras/${encodeURIComponent(id)}/timeline?date=${encodeURIComponent($("date").value)}&tz=${encodeURIComponent(camera.timezone)}`,
          ),
    ),
  );
  if (seq !== syncGeneration) return;
  timelines = new Map(ids.map((id, i) => [id, results[i]]));
  loadMotionEvents().catch(() => {});
  configurePlayer();
}
function buildPanes() {
  player.reset();
  $("media-grid").replaceChildren();
  player.panes = selectedIds.map((id, i) => {
    const wrap = document.createElement("div");
    wrap.className = "video-wrap";
    wrap.dataset.camera = id;
    const frame = document.createElement("div");
    frame.className = "video-frame";
    const video = document.createElement("video");
    video.playsInline = true;
    video.muted = true;
    video.preload = "metadata";
    const still = document.createElement("canvas");
    still.className = "held-frame";
    still.hidden = true;
    still.setAttribute("aria-hidden", "true");
    const frameNote = document.createElement("span");
    frameNote.className = "frame-note";
    frameNote.textContent = "Last recorded frame";
    const overlay = document.createElement("div");
    overlay.className = "placeholder";
    if (i === 0) overlay.id = "player-placeholder";
    const label = document.createElement("button");
    label.className = "tile-label";
    label.textContent = cameras.find((c) => c.id === id).name;
    label.title = "Focus this camera and show its recordings";
    label.onclick = () =>
      changeSelection(() => focusCamera(id)).catch(showFailure);
    frame.append(video, still, overlay, label, frameNote);
    wrap.append(frame);
    $("media-grid").append(wrap);
    video.onloadedmetadata = () => fitFrame(wrap);
    return { video, still, overlay, cid: id, wrap };
  });
  $("selected-count").textContent = `${selectedIds.length} / 12`;
  $("comparison-legend").hidden = selectedIds.length < 2;
  $("camera-name").textContent = camera.name;
  updateLayout();
}
$("select-all").onclick = () =>
  changeSelection(() =>
    applySelection(cameras.slice(0, 12).map((c) => c.id)),
  ).catch(showFailure);
async function toggleCamera(id) {
  if (selectedIds.includes(id)) {
    if (selectedIds.length === 1) {
      renderCameras();
      return;
    }
    await applySelection(selectedIds.filter((c) => c !== id));
  } else if (selectedIds.length < 12)
    await applySelection([...selectedIds, id]);
  else notice("Select up to 12 cameras. Deselect one to add another.");
}
async function applySelection(ids) {
  stopEventReview();
  clearEvents();
  pendingLinkedTime = null;
  ++focusGeneration;
  const play = player.playing,
    following = follower.enabled,
    followPlay = follower.wanted,
    target = selection;
  follower.stop();
  selectedIds = ids;
  camera = cameras.find((c) => c.id === ids[0]);
  buildPanes();
  renderCameras();
  updateTimezone();
  $("date").value = localDay(target || Date.now() / 1000);
  data = await api(
    `/api/cameras/${encodeURIComponent(camera.id)}/timeline?date=${$("date").value}`,
  );
  await loadSyncDay();
  renderClips();
  setView(target);
  if (following) follower.start({ play: followPlay });
  else player.seek(target, play);
}
function fitFrame(wrap) {
  const video = wrap.querySelector("video"),
    frame = wrap.querySelector(".video-frame");
  const aspect =
    video.videoWidth && video.videoHeight
      ? video.videoWidth / video.videoHeight
      : 16 / 9;
  const width = Math.min(wrap.clientWidth, wrap.clientHeight * aspect);
  frame.style.width = `${width}px`;
  frame.style.height = `${width / aspect}px`;
}
function updateLayout() {
  const grid = $("media-grid"),
    n = selectedIds.length;
  if (!n) return;
  const layout = grid.dataset.layout || "auto",
    cols =
      layout === "stack"
        ? 1
        : layout === "side"
          ? Math.min(2, n)
          : gridColumns(n, grid.clientWidth, grid.clientHeight);
  grid.style.setProperty("--columns", cols);
  grid.style.setProperty("--rows", Math.ceil(n / cols));
  grid.style.setProperty("--stage-height", `${grid.clientHeight}px`);
  grid.style.setProperty("--stage-width", `${grid.clientWidth}px`);
  grid.style.setProperty("--thumbnails", Math.max(1, n - 1));
  grid.classList.toggle("focus-grid", layout === "focus" && n > 1);
  for (const pane of player.panes) {
    const index = selectedIds.indexOf(pane.cid);
    pane.wrap.classList.toggle("focused", pane.cid === camera?.id);
    pane.wrap.style.setProperty("--order", index);
    pane.wrap.style.setProperty("--thumb-row", Math.max(1, index));
  }
  for (const pane of player.panes) fitFrame(pane.wrap);
}
async function focusCamera(id) {
  if (camera?.id === id) return;
  stopEventReview();
  pendingLinkedTime = null;
  clearEvents();
  const next = cameras.find((c) => c.id === id);
  if (!next || !selectedIds.includes(id)) return;
  const version = ++focusGeneration,
    oldZone = camera?.timezone;
  selectedIds = [id, ...selectedIds.filter((cid) => cid !== id)];
  player.reorder(selectedIds);
  camera = next;
  $("camera-name").textContent = camera.name;
  updateTimezone();
  renderCameras();
  updateLayout();
  if (oldZone !== camera.timezone) {
    const date = localDay(player.time);
    $("date").value = date;
    const result = await api(
      `/api/cameras/${encodeURIComponent(id)}/timeline?date=${date}`,
    );
    if (version !== focusGeneration) return;
    data = result;
    await loadSyncDay();
  } else { data = timelines.get(id); loadMotionEvents().catch(() => {}); }
  active = null;
  renderClips();
  setView(player.time);
  player.emit();
  $("coverage").textContent =
    `${duration(data?.covered_seconds || 0)} recorded`;
}
new ResizeObserver(updateLayout).observe($("media-grid"));
function updatePresetActions() {
  const selected = presets.some((p) => p.name === $("presets").value);
  $("load-preset").disabled = !selected;
  $("delete-preset").disabled = !selected;
}
function renderPresets() {
  $("presets").replaceChildren(new Option("Saved views…", ""));
  for (const p of presets)
    if (typeof p.name === "string")
      $("presets").add(new Option(p.name, p.name));
  updatePresetActions();
}
$("save-preset").onclick = () => {
  $("views-dialog").open = false;
  $("preset-name").value = $("presets").value;
  $("preset-dialog").open = true;
};
$("confirm-preset").onclick = async () => {
  const name = $("preset-name").value.trim();
  if (!name) {
    $("preset-name").focus();
    return;
  }
  if (presets.length >= 20 && !presets.some((p) => p.name === name)) {
    notice("You can save up to 20 views. Remove one first.");
    return;
  }
  const view = {
    name,
    ids: [...selectedIds],
    layout: $("media-grid").dataset.layout,
    quality: player.quality,
  };
  $("confirm-preset").disabled = true;
  try {
    presets = (await api("/api/views", {method:"PUT", body:JSON.stringify(view)})).views;
    renderPresets();
    $("presets").value = name;
    updatePresetActions();
    $("preset-dialog").open = false;
  } catch {
    notice(
      "Could not save this view to your account. Check your connection and try again.",
    );
  } finally {
    $("confirm-preset").disabled = false;
  }
};
$("delete-preset").onclick = async () => {
  const name = $("presets").value;
  $("delete-preset").disabled = true;
  try {
    presets = (await api("/api/views", {method:"DELETE", body:JSON.stringify({name})})).views;
    renderPresets();
  } catch {
    notice("Could not remove the saved view. Check your connection and try again.");
  } finally {
    updatePresetActions();
  }
};
$("import-presets").onclick = async () => {
  $("import-presets").disabled = true;
  try {
    for (const old of legacyPresets.slice(0,20)) {
      if (!old || presets.some(p => p.name === old.name)) continue;
      const ids = [...new Set(Array.isArray(old.ids) ? old.ids : [])].filter(id => cameras.some(c => c.id === id)).slice(0,12);
      if (!ids.length) continue;
      const view = {name:old.name, ids, layout:["auto","side","stack","focus"].includes(old.layout) ? old.layout : "auto", quality:old.quality === "economy" ? "economy" : "original"};
      presets = (await api("/api/views", {method:"PUT", body:JSON.stringify(view)})).views;
    }
    localStorage.removeItem(presetKey);
    legacyPresets = [];
    $("import-presets").hidden = true;
  } catch {
    notice("Some browser views could not be imported. Your existing account views are preserved; you can retry.");
  } finally {
    renderPresets();
    $("import-presets").disabled = false;
  }
};
$("presets").onchange = updatePresetActions;
$("load-preset").onclick = async () => {
  const p = presets.find((p) => p.name === $("presets").value);
  if (!p || !Array.isArray(p.ids)) return;
  const ids = [...new Set(p.ids)]
    .filter((id) => cameras.some((c) => c.id === id))
    .slice(0, 12);
  if (!ids.length) {
    notice("The cameras in this saved view are no longer available.");
    return;
  }
  setLayout(
    ["auto", "side", "stack", "focus"].includes(p.layout) ? p.layout : "auto",
  );
  player.quality = p.quality === "economy" ? "economy" : "original";
  $("quality").value = player.quality;
  try {
    $("views-dialog").open = false;
    await changeSelection(() => applySelection(ids));
  } catch {
    showFailure();
  }
};
function setLayout(layout) {
  $("media-grid").dataset.layout = layout;
  $("layouts")
    .querySelectorAll("[data-layout]")
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.layout === layout)),
    );
  updateLayout();
}
$("quality").onchange = async (e) => {
  const play = player.playing;
  player.quality = e.target.value;
  player.reset();
  notice(
    player.quality === "economy"
      ? "Preparing a smaller stream. The first conversion can take a moment; originals stay available."
      : "",
  );
  if (follower.enabled) await follower.start({ play: follower.wanted });
  else await player.seek(selection, play);
};
$("layouts").addEventListener("click", (event) => {
  const button = event.target.closest("[data-layout]");
  if (!button) return;
  setLayout(button.dataset.layout);
});
const viewerFullscreen = new ViewerFullscreen($("app"), (active) => {
  setIcon($("fullscreen"), active ? "ChevronLeft" : "Maximize", active ? "Back to timeline" : "Expand viewer");
  $("fullscreen").setAttribute("aria-pressed", String(active));
  $("app").classList.remove("rail-open");
  requestAnimationFrame(updateLayout);
}, document, { isPlaying: () => player.playing });
$("fullscreen").onclick = () => viewerFullscreen.toggle();
document.addEventListener("visibilitychange", () => {
  // Avoid silently skipping time while background tabs throttle timers/decoders.
  if (document.hidden) player.setPlaying(false);
  else if (follower.enabled) follower.poll();
});
window.addEventListener("pagehide", () => player.reset());
window.addEventListener("offline", () => {
  player.setPlaying(false);
  notice(
    follower.enabled
      ? "Connection lost. Following will resume automatically when reconnected."
      : "Connection lost. Your position is saved here. Press Play when you’re back online.",
  );
});
window.addEventListener("online", () => {
  if (follower.enabled) follower.poll();
  else notice("Connection restored. Press Play to continue.");
});
document.addEventListener("keydown", (event) => {
  if (event.altKey || event.ctrlKey || event.metaKey || $("app").hidden) return;
  const path = event.composedPath();
  if (
    path.some(
      (el) =>
        el instanceof Element &&
        (el.matches("input,select,textarea,[contenteditable=true]") ||
          el.matches("wa-dialog[open]")),
    )
  )
    return;
  const key = event.key.toLowerCase();
  if (
    key === " " &&
    path.some((el) => el instanceof Element && el.matches("button,wa-button"))
  )
    return;
  const actions = {
    " ": () => $("play").click(),
    k: () => {
      if (player.playing) $("play").click();
    },
    l: () => {
      if (!player.playing) $("play").click();
    },
    arrowleft: () => selectTime(selection - 10),
    arrowright: () => $("forward").click(),
    "[": () => adjacent(-1),
    "]": () => adjacent(1),
    f: () => $("fullscreen").click(),
    g: () => setLayout("auto"),
  };
  if (actions[key]) {
    event.preventDefault();
    actions[key]();
  } else if (/^[1-9]$/.test(key) && selectedIds[+key - 1])
    focusCamera(selectedIds[+key - 1]).catch(showFailure);
});
$("scrub").addEventListener("keydown", (e) => {
  if (e.key === "PageUp" || e.key === "PageDown") {
    e.preventDefault();
    selectTime(selection + (e.key === "PageUp" ? 60 : -60));
  }
});
await customElements.whenDefined("wa-button");
