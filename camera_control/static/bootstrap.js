import "/assets/install.js";
import { parseRecordingLink, rememberRecordingLink, restoreRecordingLink, recordingHash } from "/assets/recording-link.js";
const $ = (id) => document.getElementById(id);
let viewer;
async function openViewer() {
  if (!viewer) {
    const css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = "/assets/components.css";
    document.head.append(css);
    // Prefer HLS.js when media extensions exist. Some browsers advertise native
    // HLS without reliably playing every stream; HLS.js also exposes UTC timing.
    if (
      globalThis.MediaSource || globalThis.ManagedMediaSource || !document
        .createElement("video")
        .canPlayType("application/vnd.apple.mpegurl")
    )
      await new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "/assets/hls.light.min.js";
        script.onload = resolve;
        script.onerror = reject;
        document.head.append(script);
      });
    viewer = import("/assets/app.js");
  }
  await (await viewer).boot();
}
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.currentTarget,
    button = form.querySelector("button[type=submit]");
  button.disabled = true;
  $("login-error").textContent = "";
  try {
    const r = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    if (!r.ok)
      throw new Error(
        r.status === 429
          ? "Too many attempts. Try again in 15 minutes."
          : "Could not sign in. Check your username and password.",
      );
    form.reset();
    await openViewer();
  } catch (e) {
    $("login-error").textContent =
      e.message || "Could not load the viewer. Please retry.";
    viewer = null;
  } finally {
    button.disabled = false;
  }
});
async function start() {
  const response = await fetch("/auth/config");
  if (!response.ok)
    throw new Error("Sign-in is temporarily unavailable. Reload to retry.");
  const config = await response.json();
  $("login-form").hidden = config.mode !== "password";
  $("google-login").hidden = config.mode !== "google";
  if (new URLSearchParams(location.search).has("signin")) {
    $("login-error").textContent =
      "Sign-in was not completed. Use an authorized Google account and try again.";
    history.replaceState(null, "", "/");
  }
  let bookmarkStore;
  try { bookmarkStore = sessionStorage; } catch {}
  const pending = restoreRecordingLink(bookmarkStore);
  if (!location.hash && pending) history.replaceState(null, "", "/" + recordingHash(pending));
  if (config.signed_in) {
    await openViewer();
  } else {
    // Capture only when leaving for Google. Normal visits must not resume an old bookmark.
    $("google-login").addEventListener("click", () => {
      rememberRecordingLink(bookmarkStore, location.hash);
    });
    if (parseRecordingLink(location.hash))
      $("login-error").textContent = "Sign in to open the selected recording.";
  }
}
start().catch((e) => {
  $("login-error").textContent = e.message;
});
