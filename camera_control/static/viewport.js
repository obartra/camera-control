// App-owned immersive view: never replace/remount the synchronized video grid.
export class ViewerFullscreen {
  constructor(element, changed, doc = document, options = {}) {
    Object.assign(this, { element, changed, doc });
    this.isPlaying = options.isPlaying || (() => true);
    this.schedule = options.schedule || ((fn, delay) => setTimeout(fn, delay));
    this.cancel = options.cancel || (timer => clearTimeout(timer));
    this.active = this.hidden = this.keyboard = false;
    element.addEventListener("pointermove", event => {
      if (event.pointerType !== "touch") this.reveal();
    });
    element.addEventListener("pointerdown", event => {
      if (!this.active) return;
      this.keyboard = false;
      // The first tap wakes the interface; it must not also select a camera.
      this.wakeOnly = this.hidden;
      this.reveal();
      if (this.wakeOnly) { event.preventDefault(); event.stopPropagation(); }
    }, true);
    element.addEventListener("click", event => {
      if (this.active && this.wakeOnly) {
        this.wakeOnly = false;
        event.preventDefault(); event.stopPropagation();
      }
    }, true);
    element.addEventListener("pointerleave", event => {
      if (this.active && event.pointerType !== "touch") this.arm(700);
    });
    element.addEventListener("focusin", () => this.reveal());
    element.addEventListener("focusout", () => this.arm());
    doc.addEventListener("keydown", event => {
      if (!this.active) return;
      if (event.key === "Escape") this.close();
      else { this.keyboard = true; this.reveal(); }
    });
  }
  arm(delay = 3000) {
    this.cancel(this.timer);
    if (!this.active) return;
    this.timer = this.schedule(() => {
      this.timer = null;
      // Keyboard users must retain a visible focused control. Mouse/touch focus
      // from the last button press should not pin the controls on screen.
      if (!this.isPlaying() || (this.keyboard && this.element.contains(this.doc.activeElement))) return;
      this.hidden = true;
      this.element.classList.toggle("viewer-controls-hidden", true);
    }, delay);
  }
  reveal() {
    if (!this.active) return;
    this.hidden = false;
    this.element.classList.toggle("viewer-controls-hidden", false);
    this.arm();
  }
  update() {
    this.element.classList.toggle("viewer-expanded", this.active);
    this.element.classList.toggle("window-fullscreen", this.active);
    this.changed(this.active);
    if (this.active) this.reveal();
    else {
      this.cancel(this.timer);
      this.hidden = this.wakeOnly = this.keyboard = false;
      this.element.classList.toggle("viewer-controls-hidden", false);
    }
  }
  async close() { this.active = false; this.update(); }
  async toggle() { this.active = !this.active; this.update(); }
}
