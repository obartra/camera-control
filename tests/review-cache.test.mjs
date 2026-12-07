import test from 'node:test';
import assert from 'node:assert/strict';
import {ReviewCache} from '../camera_control/static/review-cache.js';
const response = () => new Response(new Uint8Array(64),{headers:{'Content-Type':'video/mp4'}});
test('current and next preview are fetched once, capped at two, revoked on exit',async()=>{
 let calls=0, revoked=[], sequence=0;
 const cache=new ReviewCache(async()=>{calls++;return response();},{createObjectURL:()=>`blob:${++sequence}`,revokeObjectURL:u=>revoked.push(u)});
 const current=await cache.load('a'); const next=await cache.load('b');
 assert.equal(await cache.load('b'),next); assert.equal(calls,2);
 assert.throws(()=>cache.load('c'),/full/);
 cache.keep(['b','c']); assert.deepEqual(revoked,[current]);
 await cache.load('c');cache.clear();assert.equal(cache.entries.size,0); assert.equal(revoked.length,3);
});
test('closing aborts a pending preload and does not create leaked object URLs',async()=>{
 let resolve, signal, made=0;
 const cache=new ReviewCache((_,options)=>{signal=options.signal;return new Promise(r=>resolve=r);},{createObjectURL:()=>made++,revokeObjectURL:()=>{}});
 const pending=cache.load('a');cache.clear();assert.equal(signal.aborted,true);
 resolve(response());await assert.rejects(pending,{name:'AbortError'});assert.equal(made,0);
});
test('oversized and invalid preview responses fail without retaining the entry',async()=>{
 for(const body of [new Response('bad'),new Response(new Uint8Array(2000001),{headers:{'Content-Type':'video/mp4'}})]) {
  const cache=new ReviewCache(async()=>body); await assert.rejects(cache.load('a'));assert.equal(cache.entries.size,0);
 }
});

test('stalled preview fetch aborts so the caller can fall back',async()=>{
 const cache=new ReviewCache((_,{signal})=>new Promise((resolve,reject)=>{
  signal.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')));
 }),URL,5);
 await assert.rejects(cache.load('slow'),{name:'AbortError'});assert.equal(cache.entries.size,0);
});

test('native fetch receiver is not rebound to the cache',async()=>{
 const cache=new ReviewCache(function(){assert.equal(this,undefined);return Promise.resolve(response());});
 await cache.load('a');cache.clear();
});
