// Poll indexed metadata, not object storage. The archive remains the only source.
export class FollowLatest {
  constructor({
    player,
    api,
    cameraIds,
    metadata,
    changed,
    message,
    canPlay = () => true,
  }) {
    Object.assign(this, {
      player,
      api,
      cameraIds,
      metadata,
      changed,
      message,
      canPlay,
    });
    this.enabled = false;
    this.wanted = false;
    this.version = 0;
  }
  async start({ play = true } = {}) {
    this.enabled = true;
    this.wanted = play;
    this.player.follow = true;
    this.player.autoplayBlocked = false;
    this.revision = null;
    this.initialized = false;
    this.version++;
    this.changed();
    clearInterval(this.timer);
    this.timer = setInterval(() => this.poll(), 10000);
    await this.poll();
  }
  stop() {
    this.enabled = this.wanted = false;
    this.player.follow = this.player.edgeWaiting = false;
    this.version++;
    clearInterval(this.timer);
    this.changed();
  }
  async poll() {
    if (!this.enabled || this.busy || !this.canPlay()) return;
    this.busy = true;
    const version = this.version;
    try {
      const snapshot = await this.api(
        `/api/follow?cameras=${this.cameraIds().map(encodeURIComponent).join(",")}`,
      );
      if (!this.enabled || version !== this.version) return;
      this.hasFootage = snapshot.end !== null;
      if (snapshot.end === null) {
        this.player.reset();
        this.player.panes
          .filter((p) => p.cid)
          .forEach((p) =>
            this.player.overlay(p, "Waiting for the first completed upload…"),
          );
        this.player.playing = this.wanted;
        this.player.edgeWaiting = true;
        this.player.emit();
        this.message(
          "Waiting for the first completed upload. This view updates automatically.",
        );
        return;
      }
      const previousEnd = this.player.end;
      this.end = snapshot.end;
      const first = !this.initialized;
      const target = first ? snapshot.start : this.player.time;
      await this.metadata(snapshot, target);
      if (!this.enabled || version !== this.version) return;
      this.player.end = snapshot.end;
      const changed = this.revision !== snapshot.revision;
      const retry =
        !this.player.window || this.player.panes.some((p) => p.failed);
      const expired =
        this.player.window &&
        performance.now() - this.player.window.received > 450000;
      const play =
        this.wanted && this.canPlay() && !this.player.autoplayBlocked;
      const refresh =
        changed && (this.player.edgeWaiting || snapshot.end <= previousEnd);
      if (first || refresh || retry || (expired && !this.player.edgeWaiting)) {
        // Rebuild at a held edge or for late changes within existing coverage.
        // Ordinary appended uploads extend the queue; the player prefetches them.
        // Keep the shared UTC position rather than jumping over unseen footage.
        this.player.reset();
        this.player.follow = true;
        this.player.time = target;
        await this.player.seek(target, play);
      } else if (play !== this.player.playing) {
        await this.player.setPlaying(play);
      }
      if (!this.enabled || version !== this.version) return;
      this.initialized = true;
      this.revision = snapshot.revision;
      this.changed();
    } catch {
      if (this.enabled && version === this.version)
        this.message(
          "Cannot check for new uploads. Retrying automatically; your playback position is preserved.",
        );
    } finally {
      this.busy = false;
    }
  }
}
