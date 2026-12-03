import "/assets/components.js";
import { initializeIcons, setIcon } from "/assets/icons.js";
initializeIcons();
import { ArchivePlayer } from "/assets/player.js";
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
const video = $("video");
const formatTime = (t, seconds = true) =>
  new Intl.DateTimeFormat(undefined, {
    timeZone: camera?.timezone || "UTC",
    hour: "2-digit",
    minute: "2-digit",
    ...(seconds ? { second: "2-digit" } : {}),
    hour12: false,
    timeZoneName: "short",
  }).format(new Date(t * 1000));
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
  $("player-placeholder").hidden = false;
  $("player-placeholder").textContent = "Choose a moment on the timeline.";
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
  clearInterval(refreshTimer);
  refreshTimer = null;
  clearPlayer();
  $("health-dialog").open = false;
  $("app").hidden = true;
  $("login").hidden = false;
}
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const loginForm = e.currentTarget;
  const form = new FormData(loginForm);
  $("login-error").textContent = "";
  const button = loginForm.querySelector("wa-button");
  button.disabled = true;
  try {
    await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(Object.fromEntries(form)),
    });
    loginForm.reset();
    await boot();
  } catch (err) {
    $("login-error").textContent =
      err.message === "rate_limited"
        ? "Too many attempts. Please try again in 15 minutes."
        : "Could not sign in. Check your username and password.";
  } finally {
    button.disabled = false;
  }
});
$("logout").onclick = async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
    signOutUI();
  } catch {
    notice("Could not sign out. Please try again.");
  }
};
async function boot() {
  const me = await api("/api/auth/me");
  $("login").hidden = true;
  $("app").hidden = false;
  $("demo").hidden = !me.demo;
  $("demo-banner").hidden = !me.demo;
  await refreshStatus();
  await selectCamera(cameras[0]?.id);
  clearInterval(refreshTimer);
  refreshTimer = setInterval(async () => {
    try {
      await refreshStatus();
      await refreshTimeline();
    } catch {}
  }, 60000);
}
async function refreshStatus() {
  report = await api("/api/status");
  cameras = report.cameras;
  $("camera-count").textContent = cameras.length;
  renderCameras();
  $("sync-toggle").disabled = cameras.length < 2;
  const s = report.storage,
    known = s.all_version_bytes !== null,
    used = known ? s.all_version_bytes : s.indexed_current_bytes;
  $("storage-value").textContent = `${bytes(used)} / ${bytes(s.limit_bytes)}`;
  $("storage-meter").value = (used / s.limit_bytes) * 100;
  $("storage-detail").textContent = known
    ? "All stored versions · shared across cameras"
    : report.demo
      ? "Sample data · production pool is shared"
      : "Indexed current files only. Total storage not verified.";
  const healthLabel = report.demo
    ? "Sample archive"
    : report.issues.length
      ? "Needs attention"
      : "Archive healthy";
  setIcon($("health-button"), "Activity", healthLabel);
  $("health-button").classList.toggle(
    "problem",
    !report.demo && report.issues.length > 0,
  );
}
function renderCameras() {
  $("cameras").replaceChildren();
  for (const c of cameras) {
    const b = document.createElement("wa-button");
    b.className = `camera-choice${camera?.id === c.id ? " active" : ""}`;
    b.setAttribute("aria-pressed", String(camera?.id === c.id));
    const title = document.createElement("strong");
    title.textContent = c.name;
    const meta = document.createElement("span");
    meta.textContent = `${c.count} recording${c.count === 1 ? "" : "s"}`;
    b.append(title, meta);
    b.onclick = () => selectCamera(c.id).catch(showFailure);
    $("cameras").append(b);
  }
}
function showFailure() {
  notice(
    "Could not load recordings. Check the connection and try selecting the date again.",
  );
}
async function selectCamera(id) {
  camera = cameras.find((c) => c.id === id);
  if (!camera) {
    notice("No cameras are configured.");
    return;
  }
  clearPlayer();
  renderCameras();
  $("camera-name").textContent = camera.name;
  $("timezone").textContent = camera.timezone;
  $("date").value = localDay(camera.newest || Date.now() / 1000);
  await loadDay();
}
async function loadDay() {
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
    selection = data.clips[0]?.start || data.start;
    await loadSyncDay();
    if (sequence !== loadSequence) return;
    setView(selection);
    renderClips();
    $("coverage").textContent =
      `${duration(data.covered_seconds)} recorded · ${data.mode === "motion" ? "event recording" : "continuous recording"}`;
    if (data.clips.length || syncData?.clips.length) {
      const first = [
        ...data.clips,
        ...(syncEnabled ? syncData?.clips || [] : []),
      ].sort((a, b) => a.start - b.start)[0];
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
$("date").onchange = () => loadDay();
function changeDay(days) {
  const date = new Date($("date").value + "T12:00:00Z");
  date.setUTCDate(date.getUTCDate() + days);
  $("date").value = date.toISOString().slice(0, 10);
  loadDay();
}
$("day-back").onclick = () => changeDay(-1);
$("day-next").onclick = () => changeDay(1);
$("go-time").onclick = async () => {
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
  canvas.width = Math.max(1, box.width * ratio);
  canvas.height = 116 * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const w = box.width;
  if (!data || !w) return;
  const x = (t) => ((t - viewStart) / (viewEnd - viewStart)) * w;
  ctx.fillStyle = "#111a14";
  ctx.fillRect(0, 36, w, 44);
  ctx.strokeStyle = "#2e3c32";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const t = viewStart + ((viewEnd - viewStart) * i) / 4,
      px = x(t);
    ctx.beginPath();
    ctx.moveTo(px, 30);
    ctx.lineTo(px, 87);
    ctx.stroke();
    ctx.fillStyle = "#a3aea6";
    ctx.font = "12px system-ui";
    ctx.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
    ctx.fillText(formatTime(t, false).split(" ")[0], px, 106);
  }
  for (const gap of data.gaps) {
    const a = Math.max(0, x(gap.start)),
      b = Math.min(w, x(gap.end));
    if (b < a) continue;
    ctx.save();
    ctx.beginPath();
    ctx.rect(a, 36, b - a, 44);
    ctx.clip();
    ctx.strokeStyle = "#354439";
    for (let p = a - 44; p < b + 44; p += 8) {
      ctx.beginPath();
      ctx.moveTo(p, 80);
      ctx.lineTo(p + 44, 36);
      ctx.stroke();
    }
    ctx.restore();
  }
  for (const c of data.clips) {
    const a = Math.max(0, x(c.start)),
      b = Math.min(w, x(c.end));
    if (b < a) continue;
    ctx.fillStyle = c.id === active?.id ? "#b0e8bf" : "#709a7b";
    ctx.fillRect(a, 36, Math.max(2, b - a), syncEnabled ? 26 : 44);
  }
  if (syncEnabled && syncData) {
    ctx.fillStyle = "#76adcb";
    for (const c of syncData.clips) {
      const a = Math.max(0, x(c.start)),
        b = Math.min(w, x(c.end));
      if (b > a) ctx.fillRect(a, 66, Math.max(2, b - a), 14);
    }
  }
  const selected = x(selection);
  if (selected >= 0 && selected <= w) {
    ctx.strokeStyle = "#e2fbe9";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(selected, 22);
    ctx.lineTo(selected, 87);
    ctx.stroke();
    ctx.fillStyle = "#e2fbe9";
    ctx.beginPath();
    ctx.arc(selected, 22, 4, 0, Math.PI * 2);
    ctx.fill();
  }
  $("timeline-position").textContent =
    `${formatTime(viewStart, false)} – ${formatTime(viewEnd, false)}`;
  $("selected-time").textContent = formatTime(selection);
  $("scrub").setAttribute("aria-valuetext", formatTime(selection));
}
new ResizeObserver(draw).observe($("timeline"));
$("timeline").addEventListener(
  "wheel",
  (e) => {
    if (!data) return;
    e.preventDefault();
    if (e.ctrlKey || e.metaKey) {
      const values = [600, 1800, 7200, 21600, 0];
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
function selectTime(t) {
  if (!data) return;
  selection = Math.max(data.start, Math.min(t, data.end, Date.now() / 1000));
  notice("");
  player.seek(selection, player.playing);
}
$("scrub").oninput = (e) => {
  selection = Number(e.target.value);
  draw();
};
$("scrub").onchange = (e) => selectTime(Number(e.target.value));
let dragging = false;
function pointer(e, seek = false) {
  const rect = $("timeline").getBoundingClientRect();
  selection =
    viewStart +
    Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) *
      (viewEnd - viewStart);
  $("scrub").value = String(selection);
  draw();
  if (seek) selectTime(selection);
}
$("timeline").onpointerdown = (e) => {
  if (!data) return;
  dragging = true;
  e.currentTarget.setPointerCapture(e.pointerId);
  player.setPlaying(false);
  pointer(e);
};
$("timeline").onpointermove = (e) => {
  if (dragging) pointer(e);
};
$("timeline").onpointerup = (e) => {
  if (dragging) {
    dragging = false;
    pointer(e, true);
  }
};
$("timeline").onpointercancel = () => {
  dragging = false;
};
async function choose(clip, target = clip.start, play = false) {
  if (!clip) return;
  notice("");
  await player.seek(target, play);
}
function renderClips() {
  $("clip-list").replaceChildren();
  $("clip-count").textContent = data ? `${data.clips.length} clips` : "";
  for (const c of data?.clips || []) {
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
      choose(c, c.start, true).catch(showFailure);
    };
    $("clip-list").append(b);
  }
}
$("speed").onchange = (e) => player.setSpeed(Number(e.target.value));
$("back").onclick = () => {
  if (data) selectTime(Math.max(data.start, selection - 10));
};
$("forward").onclick = () => selectTime(selection + 10);
$("play").onclick = () => {
  if (!data) return;
  if (!data.clips.length && !(syncEnabled && syncData?.clips.length)) {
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
  if (!data) return;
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
    const line = (text, problem = false) => {
      const p = document.createElement("p");
      p.textContent = text;
      if (problem) p.className = "problem";
      $("health-details").append(p);
    };
    if (report.demo)
      line(
        "Generated sample footage. These are not live camera health readings.",
      );
    else if (!report.issues.length) line("Archive checks are healthy.");
    for (const issue of report.issues) line(issue.message, true);
    for (const c of report.cameras)
      line(
        `${c.name}: ${c.uploaded ? "last completed upload " + new Date(c.uploaded * 1000).toLocaleString() : "awaiting first recording"}.`,
      );
    line(
      report.notifications.configured
        ? "Notifications configured. A successful send means the notification service accepted it; confirm receipt on your phone."
        : "Phone notifications are not connected.",
    );
    line(
      report.notifications.heartbeat_configured
        ? "External heartbeat configured. Test whole-server failure separately."
        : "Independent whole-server monitoring is not connected.",
    );
    $("test-alert").disabled = !report.notifications.configured;
    $("alert-result").textContent = "";
    $("health-dialog").open = true;
  } catch {
    notice("Could not refresh archive health.");
  }
};
$("close-health").onclick = () => ($("health-dialog").open = false);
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
    $("test-alert").disabled = false;
  }
};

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

let syncEnabled = false,
  syncData = null,
  syncGeneration = 0;
const player = new ArchivePlayer({
  api,
  panes: [
    { video, overlay: $("player-placeholder") },
    { video: $("sync-video"), overlay: $("sync-empty") },
  ],
  message: (message) => notice(message),
  update: ({ time, playing, waiting }) => {
    if (!data) return;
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
    $("playback-state").textContent = waiting
      ? "Preparing / buffering"
      : playing
        ? "Playing"
        : "Paused";
    $("clip-clock").textContent = formatTime(selection);
    $("scrub").value = String(selection);
    $("sync-status").textContent = `${formatTime(selection)} · shared timeline`;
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
function configurePlayer() {
  const ids = [
    camera.id,
    ...(syncEnabled && syncData ? [$("sync-camera").value] : []),
  ];
  const ends = [
    ...(data?.clips || []),
    ...(syncEnabled ? syncData?.clips || [] : []),
  ].map((c) => c.end);
  player.configure(
    ids,
    Math.min(data?.end || Infinity, Math.max(data?.start || 0, ...ends)),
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
  if (!syncEnabled || !camera) {
    syncData = null;
    configurePlayer();
    return;
  }
  const previous = $("sync-camera").value;
  const others = cameras.filter((c) => c.id !== camera.id);
  $("sync-camera").replaceChildren();
  for (const c of others) {
    const option = document.createElement("option");
    option.value = c.id;
    option.textContent = c.name;
    $("sync-camera").append(option);
  }
  if (others.some((c) => c.id === previous)) $("sync-camera").value = previous;
  if (!others.length) return;
  syncData = await api(
    `/api/cameras/${encodeURIComponent($("sync-camera").value)}/timeline?date=${encodeURIComponent($("date").value)}&tz=${encodeURIComponent(camera.timezone)}`,
  );
  if (seq === syncGeneration) configurePlayer();
}
$("sync-toggle").onclick = async () => {
  const play = player.playing;
  player.reset();
  syncEnabled = !syncEnabled;
  $("sync-toggle").setAttribute("aria-pressed", String(syncEnabled));
  setIcon(
    $("sync-toggle"),
    "PanelsTopLeft",
    syncEnabled ? "Stop comparing cameras" : "Compare cameras",
  );
  $("media-grid").classList.toggle("sync-on", syncEnabled);
  $("sync-panel").hidden = !syncEnabled;
  $("comparison-legend").hidden = !syncEnabled;
  try {
    await loadSyncDay();
    await player.seek(selection, play);
  } catch {
    showFailure();
  }
};
$("sync-camera").onchange = async () => {
  const play = player.playing;
  player.reset();
  try {
    await loadSyncDay();
    await player.seek(selection, play);
  } catch {
    showFailure();
  }
};
$("quality").onchange = async (e) => {
  const play = player.playing;
  player.quality = e.target.value;
  player.reset();
  notice(
    player.quality === "economy"
      ? "Preparing a smaller stream. The first conversion can take a moment; originals stay available."
      : "",
  );
  await player.seek(selection, play);
};
$("layouts").addEventListener("click", (event) => {
  const button = event.target.closest("[data-layout]");
  if (!button) return;
  const layout = button.dataset.layout;
  $("media-grid").dataset.layout = layout;
  $("layouts")
    .querySelectorAll("[data-layout]")
    .forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
});
$("fullscreen").onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await $("app").requestFullscreen();
  } catch {
    notice("Fullscreen is unavailable in this browser.");
  }
};
document.addEventListener("visibilitychange", () => {
  // Avoid silently skipping time while background tabs throttle timers/decoders.
  if (document.hidden) player.setPlaying(false);
});
window.addEventListener("offline", () => {
  player.setPlaying(false);
  notice(
    "Connection lost. Your position is saved here. Press Play when you’re back online.",
  );
});
window.addEventListener("online", () =>
  notice("Connection restored. Press Play to continue."),
);
await customElements.whenDefined("wa-button");
boot().catch(() => signOutUI());
