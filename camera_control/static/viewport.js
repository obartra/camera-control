// Preserve the synchronized viewer and its controls on browsers without element
// fullscreen (notably iPhone Safari). Native video fullscreen replaces that UI.
export class ViewerFullscreen {
  constructor(element, changed, doc = document) {
    Object.assign(this, { element, changed, doc });
    this.fallback = false;
    this.busy = false;
    for (const event of ["fullscreenchange", "webkitfullscreenchange"])
      doc.addEventListener(event, () => this.update());
    doc.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && this.fallback) this.close();
    });
  }
  get nativeElement() {
    return this.doc.fullscreenElement || this.doc.webkitFullscreenElement;
  }
  update() {
    this.active = this.fallback || this.nativeElement === this.element;
    this.element.classList.toggle("viewer-expanded", this.active);
    this.element.classList.toggle("window-fullscreen", this.fallback);
    this.changed(this.active, this.fallback);
  }
  async close() {
    this.fallback = false;
    if (this.nativeElement === this.element) {
      const exit = this.doc.exitFullscreen || this.doc.webkitExitFullscreen;
      if (exit) await exit.call(this.doc);
    }
    this.update();
  }
  async toggle() {
    if (this.busy) return;
    this.busy = true;
    try {
      if (this.active) await this.close();
      else {
        const request = this.element.requestFullscreen || this.element.webkitRequestFullscreen;
        if (request) {
          try { await request.call(this.element); }
          catch { this.fallback = true; }
        } else this.fallback = true;
        this.update();
      }
    } finally { this.busy = false; }
  }
}
