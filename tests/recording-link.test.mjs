import test from 'node:test';
import assert from 'node:assert/strict';
import {parseRecordingLink, recordingHash, rememberRecordingLink, restoreRecordingLink} from '../camera_control/static/recording-link.js';
const now = 1800000000000;
const target = {camera:'e330',at:1796363247};
const hash = recordingHash(target);
const store = () => { const data=new Map(); return {getItem:k=>data.get(k),setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)}; };
test('recording links keep an absolute UTC timestamp independent of viewer timezone',()=>{
  assert.deepEqual(parseRecordingLink(hash,now/1000),target);
  for (const invalid of ['#camera=../secret&at=1000','#camera=e330&at=NaN','#camera=e330&at=0','#camera=e330&at=999999999999','#camera=e330&at=100&at=200','#camera=e330&camera=entry&at=100'])
    assert.equal(parseRecordingLink(invalid,now/1000),null);
});
test('Google round-trip restores one expiring bookmark without granting authentication',()=>{
  const storage=store();
  rememberRecordingLink(storage,hash,now);
  assert.deepEqual(restoreRecordingLink(storage,now+30000),target);
  assert.equal(restoreRecordingLink(storage,now+30001),null);
  rememberRecordingLink(storage,hash,now);
  assert.equal(restoreRecordingLink(storage,now+600001),null);
  rememberRecordingLink(storage,hash,now);
  rememberRecordingLink(storage,'#bad',now);
  assert.equal(restoreRecordingLink(storage,now),null);
  assert.doesNotThrow(()=>rememberRecordingLink(undefined,hash,now));
  assert.equal(restoreRecordingLink(undefined,now),null);
});
