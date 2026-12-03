let promptEvent;
const installed = () =>
  matchMedia("(display-mode: standalone)").matches || navigator.standalone;
const buttons = [...document.querySelectorAll("[data-install]")];
const dialog = document.getElementById("install-dialog");
function refresh() {
  for (const b of buttons) b.hidden = !!installed();
}
addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  promptEvent = event;
  refresh();
});
addEventListener("appinstalled", () => {
  promptEvent = null;
  refresh();
  dialog.close();
});
for (const button of buttons)
  button.addEventListener("click", async () => {
    if (promptEvent) {
      await promptEvent.prompt();
      await promptEvent.userChoice;
      promptEvent = null;
    } else dialog.showModal();
  });
document.getElementById("install-close").onclick = () => dialog.close();
refresh();
if ("serviceWorker" in navigator)
  addEventListener("load", () => {
    navigator.serviceWorker
      .register("/sw.js", { updateViaCache: "none" })
      .catch(() => {});
  });
