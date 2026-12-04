import test from 'node:test';
import assert from 'node:assert/strict';
import {eventWindows, reviewStep, markerGroups} from '../camera_control/static/event-review.js';
const event=(start,end,state='available')=>({start,end,first_at:start+5,state});
test('review skips quiet time, merges overlapping pre-roll, excludes incomplete footage, and ends',()=>{
  const events=[event(200,265),event(100,165),event(164,190,'available_with_gaps'),event(300,365,'collecting'),event(400,465,'waiting_for_recordings')];
  const windows=eventWindows(events);
  assert.deepEqual(windows,[{start:100,end:190},{start:200,end:265}]);
  assert.deepEqual(reviewStep(windows,100),{index:0,jump:null});
  assert.deepEqual(reviewStep(windows,189.9),{index:0,jump:null});
  assert.deepEqual(reviewStep(windows,190),{index:1,jump:200});
  assert.deepEqual(reviewStep(windows,210),{index:1,jump:null});
  assert.deepEqual(reviewStep(windows,265),{done:true,time:265});
  assert.equal(events[0].start,200); // Do not reorder the newest-first list.
});
test('timeline flags cluster at wide zoom while retaining every event',()=>{
  const events=[event(10,75),event(20,85),event(500,565),event(2000,2065)];
  const grouped=markerGroups(events,0,1000,500);
  assert.equal(grouped.length,2);
  assert.equal(grouped[0].events.length,2);
  assert.equal(grouped[1].events[0],events[2]);
  assert.equal(markerGroups(events,0,0,500).length,0);
  assert.equal(markerGroups(events,0,100,1000).length,2);
});
