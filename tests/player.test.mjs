import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
const source = await readFile(
  new URL("../camera_control/static/player.js", import.meta.url),
  "utf8",
);
const { mediaTime, runAt } = await import(
  `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`
);
test("UTC mapping crosses file boundaries without resetting the shared clock", () => {
  const run = {
    start: 100,
    end: 116,
    parts: [
      { start: 100, end: 108, media_start: 0, media_end: 8 },
      { start: 108, end: 116, media_start: 8, media_end: 16 },
    ],
  };
  assert.equal(mediaTime(run, 110), 10);
  assert.equal(mediaTime(run, 108), 8);
  assert.equal(mediaTime(run, 116), null);
  assert.equal(runAt([run], 120), null);
  // Different camera/file boundaries still resolve the same UTC instant.
  assert.equal(
    mediaTime(
      { parts: [{ start: 104, end: 112, media_start: 0, media_end: 8 }] },
      110,
    ),
    6,
  );
});

const { ArchivePlayer } = await import(
  `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`
);
function fixture() {
  const video = () => ({
    readyState: 4,
    currentTime: 0,
    seeking: false,
    paused: true,
    playbackRate: 1,
    muted: true,
    volume: 0,
    play() {
      this.paused = false;
      return Promise.resolve();
    },
    pause() {
      this.paused = true;
    },
    removeAttribute() {},
    load() {},
  });
  const panes = [0, 1].map(() => ({
    video: video(),
    overlay: { hidden: true, textContent: "" },
  }));
  const player = new ArchivePlayer({
    api: async () => ({}),
    panes,
    update: () => {},
    message: () => {},
  });
  clearInterval(player.timer);
  player.configure(["one", "two"], 200);
  const run = (start, end, url) => ({
    start,
    end,
    url,
    parts: [{ start, end, media_start: 0, media_end: end - start }],
  });
  const one = run(100, 110, "one");
  const two = run(104, 120, "two");
  player.window = {
    id: "session",
    start: 100,
    end: 200,
    received: performance.now(),
    cameras: { one: [one], two: [two] },
  };
  panes[0].run = one;
  panes[1].run = two;
  return { player, panes };
}
test("main-camera gap does not stop the other camera or the shared clock", () => {
  const { player, panes } = fixture();
  player.time = 112;
  player.playing = true;
  panes[1].video.currentTime = 8;
  player.sync();
  assert.equal(panes[0].overlay.textContent, "No recording at this time");
  assert.equal(panes[1].video.paused, false);
  player.lastTick -= 100;
  player.tick();
  assert.ok(player.time > 112);
  player.setPlaying(false);
  assert.equal(panes[1].video.paused, true);
});
test("slow media freezes both players and resumes together without skipping time", () => {
  const { player, panes } = fixture();
  player.time = 106;
  player.playing = true;
  panes[0].video.currentTime = 6;
  panes[1].video.currentTime = 2;
  panes[1].video.readyState = 2;
  player.sync();
  assert.equal(player.waiting, true);
  assert.ok(panes.every((p) => p.video.paused));
  player.lastTick -= 400;
  player.tick();
  assert.equal(player.time, 106);
  panes[1].video.readyState = 4;
  player.sync();
  assert.equal(player.waiting, false);
  assert.ok(panes.every((p) => !p.video.paused));
});
test("shared volume selects exactly one audio camera", () => {
  const { player, panes } = fixture();
  player.audio = "two";
  player.volume = 0.4;
  player.applyAudio();
  assert.equal(panes[0].video.muted, true);
  assert.equal(panes[1].video.muted, false);
  assert.ok(panes.every((p) => p.video.volume === 0.4));
});

test("seeking after the last recording preserves the requested empty time", async () => {
  const { player } = fixture();
  player.end = 120;
  await player.seek(150, true);
  assert.equal(player.time, 150);
  assert.equal(player.playing, false);
  player.tick();
  assert.equal(player.time, 150);
});
