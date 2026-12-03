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
  clearSync();
  video.pause();
  video.removeAttribute("src");
  video.load();
  active = null;
  $("player-placeholder").hidden = false;
  $("download").removeAttribute("href");
  $("download").setAttribute("aria-disabled", "true");
  $("clip-clock").textContent = "—";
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
  $("health-dialog").close();
  $("app").hidden = true;
  $("login").hidden = false;
}
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const loginForm = e.currentTarget;
  const form = new FormData(loginForm);
  $("login-error").textContent = "";
  const button = loginForm.querySelector("button");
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
  $("health-button").textContent = report.demo
    ? "Sample archive"
    : report.issues.length
      ? "Needs attention"
      : "Archive healthy";
}
function renderCameras() {
  $("cameras").replaceChildren();
  for (const c of cameras) {
    const b = document.createElement("button");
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
    if (data.clips.length) {
      await choose(data.clips[0], selection, false);
    } else {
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
    ctx.fillRect(a, 36, Math.max(2, b - a), 44);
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
function selectTime(t) {
  if (!data) return;
  selection = t;
  const clip = data.clips.find((c) => c.start <= t && c.end > t);
  if (clip) {
    choose(clip, t, true).catch(showFailure);
  } else {
    video.pause();
    updateSync(t, false);
    const next = data.clips.find((c) => c.start > t);
    notice(
      data.mode === "motion"
        ? "No event recording at this time."
        : "No footage at this time.",
      next || null,
    );
    draw();
  }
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
  video.pause();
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
  selection = target;
  updateSync(target, play);
  $("player-placeholder").hidden = true;
  $("download").href = `/api/recordings/${clip.id}/download`;
  $("download").removeAttribute("aria-disabled");
  if (active?.id === clip.id && video.readyState >= 1) {
    video.currentTime = Math.min(
      clip.duration - 0.05,
      Math.max(0, target - clip.start),
    );
    if (play)
      await video.play().catch((err) => {
        if (video.paused && err.name !== "AbortError")
          notice("Press play to continue.");
      });
  } else {
    active = clip;
    video.onloadedmetadata = () => {
      if (active?.id !== clip.id) return;
      video.currentTime = Math.max(
        0,
        Math.min(video.duration - 0.05, target - clip.start),
      );
      video.playbackRate = Number($("speed").value);
      if (play)
        video.play().catch((err) => {
          if (video.paused && err.name !== "AbortError")
            notice("Press play to continue.");
        });
    };
    video.src = `/api/recordings/${clip.id}/stream`;
    video.load();
  }
  renderClips();
  draw();
}
function renderClips() {
  $("clip-list").replaceChildren();
  $("clip-count").textContent = data ? `${data.clips.length} clips` : "";
  for (const c of data?.clips || []) {
    const b = document.createElement("button");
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
video.ontimeupdate = () => {
  if (!active || dragging) return;
  selection = active.start + video.currentTime;
  updateSync(selection, !video.paused);
  $("clip-clock").textContent = formatTime(selection);
  $("scrub").value = String(selection);
  draw();
};
video.onended = () => {
  const next = data?.clips.find((c) => c.start > active.start);
  if (!next) {
    notice("End of available recordings.");
    return;
  }
  if (next.start - active.end > 3) {
    notice(
      `No footage for ${duration(next.start - active.end)} (${formatTime(active.end)} – ${formatTime(next.start)}).`,
      next,
    );
    return;
  }
  setView(next.start);
  choose(next, next.start, true).catch(showFailure);
};
video.onerror = () => {
  if (active)
    notice(
      "This clip could not play. It may have expired or use an unsupported format. Try another clip or download the original.",
    );
};
$("speed").onchange = (e) => (video.playbackRate = Number(e.target.value));
$("back").onclick = () => {
  if (active)
    selectTime(Math.max(data.start, active.start + video.currentTime - 10));
};
$("forward").onclick = () => {
  if (active) selectTime(active.start + video.currentTime + 10);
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
    $("health-dialog").showModal();
  } catch {
    notice("Could not refresh archive health.");
  }
};
$("close-health").onclick = () => $("health-dialog").close();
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
  syncActive = null,
  syncGeneration = 0;
const syncVideo = $("sync-video");
function clearSync() {
  syncGeneration++;
  syncVideo.pause();
  syncVideo.removeAttribute("src");
  syncVideo.load();
  syncActive = null;
  syncData = null;
  $("sync-empty").hidden = false;
}
async function loadSyncDay() {
  if (!syncEnabled || !camera) return;
  const seq = ++syncGeneration,
    previous = $("sync-camera").value,
    others = cameras.filter((c) => c.id !== camera.id);
  $("sync-camera").replaceChildren();
  for (const c of others) {
    const option = document.createElement("option");
    option.value = c.id;
    option.textContent = c.name;
    $("sync-camera").append(option);
  }
  if (others.some((c) => c.id === previous)) $("sync-camera").value = previous;
  if (!others.length) return;
  const cid = $("sync-camera").value,
    day = $("date").value,
    tz = camera.timezone;
  try {
    const result = await api(
      `/api/cameras/${encodeURIComponent(cid)}/timeline?date=${encodeURIComponent(day)}&tz=${encodeURIComponent(tz)}`,
    );
    if (seq !== syncGeneration) return;
    syncData = result;
    updateSync(selection, !video.paused);
  } catch {
    if (seq === syncGeneration) {
      syncData = null;
      $("sync-empty").hidden = false;
      $("sync-empty").textContent = "Could not load this camera’s recordings.";
    }
  }
}
function updateSync(t, playing) {
  if (!syncEnabled || !syncData) return;
  const clip = syncData.clips.find((c) => c.start <= t && c.end > t);
  if (!clip) {
    syncVideo.pause();
    syncActive = null;
    $("sync-empty").hidden = false;
    $("sync-empty").textContent = "No footage at this time.";
    $("sync-status").textContent = formatTime(t);
    return;
  }
  const offset = Math.max(0, t - clip.start);
  $("sync-empty").hidden = true;
  $("sync-status").textContent = `${formatTime(t)} · audio off`;
  const align = () => {
    if (syncActive?.id !== clip.id) return;
    if (Math.abs(syncVideo.currentTime - offset) > 0.35)
      syncVideo.currentTime = Math.min(
        Math.max(0, syncVideo.duration - 0.05),
        offset,
      );
    syncVideo.playbackRate = video.playbackRate;
    if (playing && syncVideo.paused)
      syncVideo.play().catch(() => {
        $("sync-status").textContent =
          "Playback blocked. Press play on the main camera.";
      });
    else if (!playing) syncVideo.pause();
  };
  if (syncActive?.id !== clip.id) {
    syncActive = clip;
    syncVideo.onloadedmetadata = () => updateSync(selection, !video.paused);
    syncVideo.src = `/api/recordings/${clip.id}/stream`;
    syncVideo.load();
  } else if (syncVideo.readyState >= 1) align();
}
$("sync-toggle").onclick = async () => {
  syncEnabled = !syncEnabled;
  $("sync-toggle").setAttribute("aria-pressed", String(syncEnabled));
  $("sync-toggle").textContent = syncEnabled ? "Sync on" : "Sync cameras";
  $("media-grid").classList.toggle("sync-on", syncEnabled);
  $("sync-panel").hidden = !syncEnabled;
  if (syncEnabled) await loadSyncDay();
  else clearSync();
};
$("sync-camera").onchange = async () => {
  clearSync();
  await loadSyncDay();
};
video.addEventListener("play", () => {
  if ($("notice-text").textContent === "Press play to continue.") notice("");
  updateSync(selection, true);
});
video.addEventListener("pause", () => syncVideo.pause());
video.addEventListener("ratechange", () => {
  syncVideo.playbackRate = video.playbackRate;
});
syncVideo.onerror = () => {
  if (syncEnabled && syncActive) {
    $("sync-empty").hidden = false;
    $("sync-empty").textContent = "This recording could not play.";
  }
};
boot().catch(() => signOutUI());
