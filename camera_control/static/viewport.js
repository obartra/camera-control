// App-owned immersive view works even when browser fullscreen is unavailable.
// Keep the same video elements mounted so entering/leaving never restarts media.
export class ViewerFullscreen {
  constructor(element, changed, doc = document) {
    Object.assign(this, { element, changed, doc });
    this.active = false;
    doc.addEventListener("keydown", event => {
      if (event.key === "Escape" && this.active) this.close();
    });
  }
  update() {
    this.element.classList.toggle("viewer-expanded", this.active);
    this.element.classList.toggle("window-fullscreen", this.active);
    this.changed(this.active);
  }
  async close() { this.active = false; this.update(); }
  async toggle() { this.active = !this.active; this.update(); }
}
