import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
let source = await readFile(
  new URL("../camera_control/static/player.js", import.meta.url),
  "utf8",
);
source = source.replace('/assets/live-player.js', new URL('../camera_control/static/live-player.js', import.meta.url).href);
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

test("follow mode waits at the archive edge without losing play intent", () => {
  const { player, panes } = fixture();
  player.follow = true;
  player.end = 120;
  player.time = 119.99;
  player.playing = true;
  player.lastTick -= 100;
  player.tick();
  assert.equal(player.time, 120);
  assert.equal(player.playing, true);
  assert.equal(player.edgeWaiting, true);
  assert.ok(panes.every((p) => p.video.paused));
  player.setPlaying(false);
  player.tick();
  assert.equal(player.playing, false);
});

const { FollowLatest } = await import("../camera_control/static/follow.js");
function followFixture() {
  let snapshot = { start: 100, end: 120, revision: "a" };
  let failure = false;
  const calls = [];
  const player = {
    time: 0,
    end: 0,
    panes: [],
    playing: false,
    edgeWaiting: false,
    reset() {
      this.window = null;
      this.playing = false;
      this.edgeWaiting = false;
    },
    async seek(time, play) {
      calls.push([time, play]);
      this.time = time;
      this.playing = play;
      this.window = { received: performance.now() };
    },
    async setPlaying(play) {
      this.playing = play;
    },
    emit() {},
  };
  const follow = new FollowLatest({
    player,
    api: async () => {
      if (failure) throw Error("offline");
      return snapshot;
    },
    cameraIds: () => ["one"],
    metadata: async () => {},
    changed() {},
    message() {},
  });
  return {
    follow,
    player,
    calls,
    setSnapshot(value) {
      snapshot = value;
    },
    setFailure(value) {
      failure = value;
    },
  };
}
test("new uploads rebuild the playlist and resume from the held UTC position", async () => {
  const { follow, player, calls, setSnapshot } = followFixture();
  try {
    await follow.start();
    assert.deepEqual(calls, [[100, true]]);
    player.time = 120;
    player.edgeWaiting = true;
    await follow.poll();
    assert.equal(calls.length, 1, "Unchanged state must not restart media");
    setSnapshot({ start: 130, end: 140, revision: "b" });
    await follow.poll();
    assert.deepEqual(calls[1], [120, true], "Do not jump over unseen footage");
    assert.equal(player.end, 140);
  } finally {
    follow.stop();
  }
});
test("following respects explicit pause and retries connection failures automatically", async () => {
  const { follow, player, calls, setSnapshot, setFailure } = followFixture();
  try {
    await follow.start();
    follow.wanted = false;
    player.playing = false;
    player.time = 112;
    setSnapshot({ start: 120, end: 150, revision: "b" });
    await follow.poll();
    assert.equal(calls.length, 1);
    assert.equal(player.time, 112);
    assert.equal(player.playing, false);
    follow.wanted = true;
    setFailure(true);
    await follow.poll();
    assert.equal(player.time, 112);
    setFailure(false);
    await follow.poll();
    assert.equal(player.playing, true);
  } finally {
    follow.stop();
  }
});
test("following waits for the first upload and starts without user reload", async () => {
  const { follow, player, calls, setSnapshot } = followFixture();
  try {
    setSnapshot({ start: null, end: null, revision: "empty" });
    await follow.start();
    assert.equal(player.edgeWaiting, true);
    assert.equal(calls.length, 0);
    setSnapshot({ start: 300, end: 330, revision: "first" });
    await follow.poll();
    assert.deepEqual(calls, [[300, true]]);
  } finally {
    follow.stop();
  }
});

test("uploads arriving during playback extend the queue without interrupting the current file", async () => {
  const { follow, player, calls, setSnapshot } = followFixture();
  try {
    await follow.start();
    player.time = 110;
    setSnapshot({ start: 130, end: 150, revision: "b" });
    await follow.poll();
    assert.equal(player.end, 150);
    assert.equal(
      calls.length,
      1,
      "Current media must not be restarted on every upload",
    );
    assert.equal(player.time, 110);
    assert.equal(player.playing, true);
  } finally {
    follow.stop();
  }
});

test("follow preparation caps the current window at its known upload edge", async () => {
  const { player } = fixture();
  player.follow = true;
  player.end = 120;
  player.api = async () => ({
    id: "prepared",
    state: "ready",
    start: 100,
    end: 220,
    cameras: {},
  });
  const result = await player.prepare(100, true, new AbortController().signal);
  assert.equal(result.end, 120);
});

test("a slow twelfth camera holds the shared clock and only one selected source is audible", () => {
  const { player, panes } = fixture();
  const base = panes[0];
  player.panes = Array.from({ length: 12 }, (_, i) => ({
    video: { ...base.video },
    overlay: { hidden: true, textContent: "" },
    run: { ...base.run, url: `camera-${i}` },
  }));
  const ids = player.panes.map((_, i) => `camera-${i}`);
  player.configure(ids, 200);
  player.window.cameras = Object.fromEntries(
    player.panes.map((p) => [p.cid, [p.run]]),
  );
  player.time = 106;
  player.playing = true;
  player.panes[11].video.readyState = 2;
  player.sync();
  assert.equal(player.waiting, true);
  assert.ok(player.panes.every((p) => p.video.paused));
  player.lastTick -= 300;
  player.tick();
  assert.equal(player.time, 106);
  player.panes[11].video.readyState = 4;
  player.sync();
  assert.ok(player.panes.every((p) => !p.video.paused));
  player.audio = ids[11];
  player.applyAudio();
  assert.deepEqual(
    player.panes.filter((p) => !p.video.muted).map((p) => p.cid),
    [ids[11]],
  );
});

test("changing focus reorders existing panes without releasing media or changing time", () => {
  const { player, panes } = fixture();
  player.time = 106;
  player.playing = true;
  player.audio = "one";
  const originalWindow = player.window;
  const originalPanes = [...panes];
  player.release = () => {
    throw new Error("Focus must not release streams");
  };
  assert.equal(player.reorder(["two", "one"]), true);
  assert.equal(player.panes[0], originalPanes[1]);
  assert.equal(player.panes[1], originalPanes[0]);
  assert.equal(player.window, originalWindow);
  assert.equal(player.time, 106);
  assert.equal(player.playing, true);
  assert.equal(player.audio, "one");
  assert.equal(player.reorder(["one", "missing"]), false);
  assert.deepEqual(player.ids, ["two", "one"]);
});
const { coverageBands, gridColumns, normalizeTime } = await import(
  "../camera_control/static/view-model.js"
);
test("coverage density counts cameras once across overlapping clips and exact boundaries", () => {
  const map = new Map([
    [
      "a",
      {
        clips: [
          { start: 0, end: 10 },
          { start: 5, end: 15 },
        ],
      },
    ],
    ["b", { clips: [{ start: 10, end: 20 }] }],
  ]);
  assert.deepEqual(coverageBands(["a", "b"], map, 0, 25), [
    { start: 0, end: 10, count: 1 },
    { start: 10, end: 15, count: 2 },
    { start: 15, end: 20, count: 1 },
    { start: 20, end: 25, count: 0 },
  ]);
  assert.deepEqual(coverageBands(["a"], map, 7, 12), [
    { start: 7, end: 12, count: 1 },
  ]);
});
test("grid geometry remains bounded for one to twelve feeds on desktop and mobile", () => {
  for (const n of [1, 2, 4, 9, 12])
    for (const [w, h] of [
      [1100, 588],
      [390, 547],
    ]) {
      const cols = gridColumns(n, w, h);
      assert.ok(cols >= 1 && cols <= Math.min(n, 4));
    }
  assert.equal(gridColumns(12, 1100, 588), 4);
  assert.equal(gridColumns(12, 390, 547), 2);
});
test("direct time entry uses unambiguous 24-hour input and rejects invalid values", () => {
  assert.equal(normalizeTime("9:30"), "09:30:00");
  assert.equal(normalizeTime("23:59:59"), "23:59:59");
  for (const text of ["24:00:00", "12:60", "10:00 AM", "00:01:60", "abc"])
    assert.equal(normalizeTime(text), null);
});

test("settled paused players do not redraw; buffering still recovers", () => {
  const { player, panes } = fixture();
  player.time = 105;
  player.playing = false;
  player.waiting = false;
  let updates = 0;
  player.update = () => updates++;
  for (let i = 0; i < 100; i++) player.tick();
  assert.equal(updates, 0);
  assert.equal(player.time, 105);
  player.waiting = true;
  panes[0].video.currentTime = 5;
  panes[1].video.currentTime = 1;
  player.tick();
  assert.equal(player.waiting, false);
  assert.equal(updates, 1);
});


test("ended media with no future data cannot freeze or replay at a file boundary", () => {
  const { player, panes } = fixture();
  player.time = 109.9;
  player.playing = true;
  Object.assign(panes[0].video, { currentTime: 10, ended: true, readyState: 2, paused: true });
  panes[0].video.play = () => { throw Error("Must not replay an ended clip"); };
  panes[1].video.currentTime = 5.9;
  player.sync();
  assert.equal(player.waiting, false);
  assert.equal(panes[0].video.currentTime, 10);
  player.lastTick -= 200;
  player.tick();
  assert.ok(player.time >= 110);
  assert.equal(player.playing, true);
  assert.equal(player.waiting, false);
});

test("hidden following tabs do not prepare or replace playback", async () => {
  const { follow, player, calls, setSnapshot } = followFixture();
  try {
    await follow.start();
    player.time = 120;
    player.edgeWaiting = true;
    follow.canPlay = () => false;
    setSnapshot({ start: 130, end: 140, revision: "new" });
    await follow.poll();
    assert.equal(calls.length, 1);
    follow.canPlay = () => true;
    await follow.poll();
    assert.deepEqual(calls[1], [120, true]);
  } finally { follow.stop(); }
});

test("each player has a distinct tab identity and sends it for preparation", async () => {
  const { player } = fixture();
  const { player: other } = fixture();
  assert.notEqual(player.clientId, other.clientId);
  let request;
  player.api = async (path, options) => {
    request = JSON.parse(options.body);
    return { id: "new", state: "ready", cameras: {}, start: 100, end: 120 };
  };
  await player.prepare(100, true, new AbortController().signal);
  assert.equal(request.client, player.clientId);
});

const { ViewerFullscreen } = await import('../camera_control/static/viewport.js');
test('immersive viewer never requests native fullscreen and exits with Escape or toggle', async () => {
  const classes=new Set(), listeners={};let nativeCalls=0;
  const element={addEventListener(){},classList:{toggle:(key,on)=>on?classes.add(key):classes.delete(key)},requestFullscreen:()=>{nativeCalls++;return new Promise(()=>{});}};
  const viewer=new ViewerFullscreen(element,()=>{},{addEventListener:(name,fn)=>listeners[name]=fn});
  await viewer.toggle();assert.ok(viewer.active && classes.has('window-fullscreen'));
  assert.equal(nativeCalls,0);
  listeners.keydown({key:'Escape'});assert.equal(viewer.active,false);
  await viewer.toggle();await viewer.toggle();assert.equal(viewer.active,false);
});
test('end of archive holds the last frame and never synchronizes into the empty interval', () => {
  const {player,panes}=fixture();
  let captured=0;
  for(const p of panes){
    p.video.videoWidth=1920;p.video.videoHeight=1080;
    p.still={hidden:true,getContext:()=>({drawImage:()=>captured++})};
    p.wrap={dataset:{state:'ready'},classList:{add(){},remove(){}}};
  }
  player.end=110;player.time=110;player.playing=true;
  player.tick();
  assert.equal(player.atEnd,true);
  assert.equal(player.playing,false);
  assert.equal(captured,2);
  assert.equal(panes[0].still.hidden,false);
  assert.equal(panes[0].wrap.dataset.state,'held');
  player.setPlaying(false);
  assert.equal(panes[0].still.hidden,false);
  player.reset();
  assert.equal(panes[0].still.hidden,true);
});

const liveModule = await import('../camera_control/static/live-player.js');
test('live clock mapping follows program date time across upload discontinuities', () => {
  const parts=[{programDateTime:100000,start:30,duration:2},{programDateTime:104000,start:32,duration:2}];
  assert.equal(liveModule.livePosition(parts,101),31);
  assert.equal(liveModule.livePosition(parts,103),null);
  assert.equal(liveModule.livePosition(parts,105),33);
});
test('live snapshots extend one playlist without reattaching and respect pause', () => {
  const {player}=fixture();
  let attached=0;player.attach=()=>attached++;
  player.ids=['e330'];player.panes.forEach((p,i)=>p.cid=i?null:'e330');
  const snap={epoch:'one',target:100,end:104,cameras:{e330:{url:'/live.m3u8'}}};
  player.updateLive(snap,true);assert.equal(attached,1);
  player.time=101;
  player.updateLive({...snap,target:102,end:106},true);
  assert.equal(attached,1);assert.equal(player.time,101);
  player.updateLive({...snap,target:140,end:144},true);
  assert.equal(player.time,140);
  player.updateLive({...snap,target:150,end:154},false);
  assert.equal(player.time,140);assert.equal(player.playing,false);
  player.reset();clearInterval(player.timer);
});
function liveFixture() {
  const {player}=fixture();player.ids=['e330'];player.panes.forEach((p,i)=>p.cid=i?null:'e330');
  player.attach=()=>{};
  player.updateLive({epoch:'one',target:100,end:110,cameras:{e330:{start:90,end:110,url:'/live.m3u8'}}},true);
  const pane=player.panes[0];
  pane.hls={latestLevelDetails:{fragments:[{programDateTime:90000,start:0,duration:20}]},destroy(){}};
  pane.video.currentTime=10;player.liveSeekPending=false;player.waiting=false;
  return {player,pane};
}
test('live media drives the clock without repeated corrective seeks', () => {
  const {player,pane}=liveFixture();let seeks=0,position=10;
  Object.defineProperty(pane.video,'currentTime',{get:()=>position,set:v=>{seeks++;position=v;}});
  for(let i=0;i<100;i++){position+=.1;liveModule.tickLive(player);}
  assert.equal(seeks,0);assert.ok(player.time>109.8);
});
test('brief buffer dips do not pause media or flicker the waiting indicator', () => {
  const {player,pane}=liveFixture();pane.video.paused=false;
  pane.video.readyState=2;liveModule.tickLive(player);
  assert.equal(player.waiting,false);assert.equal(pane.video.paused,false);
  player.liveStallSince=performance.now()-1600;liveModule.tickLive(player);
  assert.equal(player.waiting,true);
  pane.video.readyState=4;liveModule.tickLive(player);
  player.liveReadySince=performance.now()-400;liveModule.tickLive(player);
  assert.equal(player.waiting,false);
});
test('catch-up is one seek after target media is buffered, preserving manual replay and pause', () => {
  const {player,pane}=liveFixture();
  pane.hls.latestLevelDetails.fragments[0].duration=80;
  const snapshot={epoch:'one',target:140,end:147,cameras:{e330:{start:100,end:147,url:'/live.m3u8'}}};
  pane.video.buffered={length:1,start:()=>0,end:()=>30};
  player.updateLive(snapshot,true);liveModule.tickLive(player);
  assert.equal(player.liveSeekPending,true);assert.equal(pane.video.currentTime,10);
  pane.video.buffered.end=()=>70;liveModule.tickLive(player);
  assert.equal(player.liveSeekPending,false);assert.equal(pane.video.currentTime,50);
  player.liveTracking=false;player.time=120;
  player.updateLive({...snapshot,target:155,end:162},true);assert.equal(player.time,120);
  player.updateLive({...snapshot,target:160,end:167},false);assert.equal(player.time,120);
});
test('a gap seeks the next buffered frame after a sustained wait', () => {
  const {player,pane}=liveFixture();player.time=103;
  pane.hls.latestLevelDetails.fragments=[{programDateTime:100000,start:0,duration:2},{programDateTime:104000,start:4,duration:6}];
  pane.video.currentTime=3;pane.video.readyState=2;
  liveModule.tickLive(player);player.liveStallSince=performance.now()-1600;liveModule.tickLive(player);
  assert.equal(player.time,104);assert.equal(player.liveSeekPending,true);
  pane.video.readyState=4;liveModule.tickLive(player);
  assert.equal(pane.video.currentTime,4);assert.equal(player.liveSeekPending,false);
});
const {recordingTime}=await import('../camera_control/static/view-model.js');
test('navigation clamps to real coverage, gaps, newest frame and wall time', () => {
  const ranges=[{start:100,end:110},{start:120,end:130}];
  assert.equal(recordingTime(200,ranges,1000),129.95);
  assert.equal(recordingTime(Infinity,ranges,1000),129.95);
  assert.equal(recordingTime(115,ranges,1000),120);
  assert.equal(recordingTime(1,ranges,1000),100);
  assert.equal(recordingTime(130,ranges,125),125);
  assert.equal(recordingTime(200,[],1000),null);
});

test('explicit preview rewind can load evicted browser-buffer data without resuming', () => {
  const {player,pane}=liveFixture();player.playing=false;player.time=94;
  player.liveSeekPending=player.liveSeekForce=true;
  pane.video.buffered={length:1,start:()=>8,end:()=>20};
  liveModule.tickLive(player);
  assert.equal(pane.video.currentTime,4);assert.equal(pane.video.paused,true);
  assert.equal(player.liveSeekPending,false);
});


test('cinema controls hide only when idle, wake on tap, and preserve keyboard access', async () => {
  const listeners={},docListeners={},classes=new Set();let timer,playing=true;
  const element={addEventListener:(name,fn)=>listeners[name]=fn,contains:el=>el==='control',classList:{toggle:(key,on)=>on?classes.add(key):classes.delete(key)}};
  const doc={activeElement:null,addEventListener:(name,fn)=>docListeners[name]=fn};
  const viewer=new ViewerFullscreen(element,()=>{},doc,{isPlaying:()=>playing,schedule:fn=>{timer=fn;return 1;},cancel:()=>{timer=null;}});
  await viewer.toggle();timer();assert.ok(classes.has('viewer-controls-hidden'));
  let suppressed=0;listeners.pointerdown({preventDefault:()=>suppressed++,stopPropagation(){}});
  assert.equal(viewer.hidden,false);listeners.click({preventDefault:()=>suppressed++,stopPropagation(){}});
  assert.equal(suppressed,2);
  playing=false;timer();assert.equal(viewer.hidden,false);
  playing=true;listeners.pointermove({pointerType:'mouse'});timer();assert.equal(viewer.hidden,true);
  doc.activeElement='control';docListeners.keydown({key:'Tab'});timer();assert.equal(viewer.hidden,false);
  docListeners.keydown({key:'Escape'});assert.equal(viewer.active,false);assert.equal(timer,null);
});

test('prepared review MP4 uses native playback with the same timestamp clock', async () => {
  const { player, panes } = fixture();
  player.configure(['one'],103);
  const run={type:'mp4',url:'blob:prepared-preview',start:100,end:103,
    parts:[{start:100,end:103,media_start:0,media_end:3}]};
  player.window={start:100,end:103,received:performance.now(),cameras:{one:[run]}};
  player.api=async()=>{throw Error('Prepared review must not request archive processing');};
  await player.seek(101,true);
  assert.equal(panes[0].video.src,'blob:prepared-preview');
  assert.equal(panes[0].video.currentTime,1);
  assert.equal(panes[0].video.paused,false);
  assert.equal(panes[0].hls,null);
  player.setPlaying(false);
  assert.equal(panes[0].video.paused,true);
});
