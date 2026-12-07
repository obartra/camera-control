import test from 'node:test';
import assert from 'node:assert/strict';
import { createDemoApi } from '../demo/api.js';
const data = {
  date: '2026-01-15', status: { cameras: [{id:'a'}, {id:'b'}] },
  timelines: { a: { start: 100, end: 1000, clips: [{start:100,end:124}], covered_seconds:24 } },
  runs: { a: [{start:100,end:124,parts:[],url:'media/a.m3u8'}, {start:150,end:174,parts:[],url:'media/a-1.m3u8'}], b: [] },
};
const api = createDemoApi(data, { base: 'https://example.test/project/' });
test('demo returns playable static HLS runs and preserves recording gaps', async () => {
  const r = await api('/api/playback', {method:'POST',body:JSON.stringify({cameras:['a','b'],start:110})});
  const session = await r.json();
  assert.equal(session.state, 'ready');
  assert.equal(session.cameras.a.length, 2);
  assert.equal(session.cameras.a[0].url, 'https://example.test/project/media/a.m3u8');
  assert.equal(session.cameras.a[1].start, 150);
  assert.deepEqual(session.cameras.b, []);
});
test('other dates return empty timelines, not sample recordings on the wrong day', async () => {
  const t = await (await api('/api/cameras/a/timeline?date=2026-01-16')).json();
  assert.deepEqual(t.clips, []);
  assert.equal(t.covered_seconds, 0);
  assert.equal(t.end-t.start, 86400);
  assert.equal((await api('/api/cameras/missing/timeline?date=2026-01-15')).status, 404);
});
test('demo views survive reload without a server or account', async () => {
  const values = new Map(), storage = {getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)};
  const save = createDemoApi(data, {storage});
  const view = {name:'Split',ids:['a','b'],layout:'side',quality:'original'};
  await save('/api/views', {method:'PUT',body:JSON.stringify(view)});
  const reload = createDemoApi(data, {storage});
  assert.deepEqual((await (await reload('/api/views')).json()).views, [view]);
  await reload('/api/views', {method:'DELETE',body:JSON.stringify({name:'Split'})});
  assert.deepEqual((await (await reload('/api/views')).json()).views, []);
});
test('unsupported server actions and unknown cameras fail explicitly', async () => {
  for (const endpoint of ['/api/exports','/api/health/test-alert','/api/follow','https://server.invalid/api/private'])
    assert.equal((await api(endpoint,{method:'POST'})).status,409);
  assert.equal((await api('/api/playback', {method:'POST', body:JSON.stringify({cameras:['private'],start:110})})).status,400);
});
test('demo quick review persists receipts and limits preview windows', async () => {
  const values = new Map(), storage = {getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)};
  const demo=createDemoApi(data,{storage,base:'https://demo.invalid/'});
  const alerts=await (await demo('/api/review')).json();
  assert.equal(alerts.new_count,2);
  assert.equal(alerts.items[0].end-alerts.items[0].start,3);
  await demo('/api/review',{method:'POST',body:JSON.stringify({camera:'a',signal_id:alerts.items[0].signal_id})});
  const reload=createDemoApi(data,{storage});
  assert.equal((await (await reload('/api/review?summary=1')).json()).new_count,1);
  assert.equal((await (await reload('/api/review?scope=all')).json()).items.length,2);
  const window=await (await demo('/api/playback',{method:'POST',body:JSON.stringify({cameras:['a'],start:101,seconds:3})})).json();
  assert.equal(window.end-window.start,3);
});
