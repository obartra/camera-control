import { ArchivePlayer } from '/assets/player.js';
import { ReviewCache } from '/assets/review-cache.js';
import { setIcon } from '/assets/icons.js';

export function initializeQuickReview({api, onOpen, onClose, openEvent, isDemo, clientId}) {
  const $ = id => document.getElementById(id);
  let items = [], index = -1, cursor = null, player = null, generation = 0, loading = false;
  const cache = new ReviewCache();
  let dismissed = null, dismissBusy = false, exitMode = 'browse';
  let finished = false, finishPending = false, summaryVersion = 0;
  const current = () => items[index];
  const stamp = item => new Intl.DateTimeFormat(undefined,{timeZone:item.timezone,
    month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false,timeZoneName:'short'}).format(new Date(item.at*1000));
  function reviewButton(count) {
    const button=$('quick-review-button');
    const label=count == null ? 'Quick review' : `Quick review · ${count} new`;
    setIcon(button,'ListVideo',label,count ? String(Math.min(count,99))+(count>99 ? '+' : '') : '');
    if (!button.querySelector('.quick-label')) {
      const text=document.createElement('span'); text.className='quick-label'; text.textContent='Quick review'; button.append(text);
    }
  }
  reviewButton();
  const summaryText = (count,days) => `${count} unreviewed ${isDemo() ? 'sample ' : ''}alert${count===1 ? '' : 's'}${isDemo() ? '' : ` in the past ${days} days`} · oldest first`;
  async function refreshSummary() {
    const version = ++summaryVersion;
    try {
      const report = await api('/api/review?summary=1');
      if (version !== summaryVersion) return;
      reviewButton(report.new_count);
      if ($('quick-dialog').open && items.length) $('quick-summary').textContent = summaryText(report.new_count,report.days);
      items.forEach((item,i)=>{ if ($('quick-jump').options[i]) $('quick-jump').options[i].textContent=`${item.name} · ${stamp(item)}${item.reviewed ? ' · reviewed' : ''}`; });
    } catch { if (version === summaryVersion) reviewButton(); }
  }
  function controls() {
    $('quick-previous').disabled = loading || index <= 0;
    $('quick-next').disabled = loading || !current();
    $('quick-dismiss').disabled = loading || dismissBusy || !current();
    setIcon($('quick-next'), 'SkipForward', index >= items.length-1 && !cursor ? 'Finish review' : 'Next alert');
    $('quick-jump').disabled = loading;
    $('quick-play').disabled = !current() || current().state !== 'available';
    $('quick-progress').textContent = `${index+1} / ${items.length}${cursor ? '+' : ''}`;
  }
  async function save(item, version) {
    if (item.reviewed) return true;
    if (item.saving) return item.saving;
    const promise = persist(item,version); item.saving = promise; return promise;
  }
  async function persist(item,version) {
    try {
      await api('/api/review',{method:'POST',body:JSON.stringify({camera:item.camera,signal_id:item.signal_id})});
      item.reviewed = true;
      refreshSummary();
      if (version === generation) { $('quick-state').textContent = 'Reviewed · next when ready'; $('quick-save').hidden = true; }
      return true;
    } catch {
      if (version === generation) { $('quick-state').textContent = 'Could not save your progress. Try again.'; $('quick-save').hidden = false; }
      return false;
    } finally { item.saving = false; }
  }
  function update({time,playing,waiting,atEnd,preparationText}) {
    if (!$('quick-dialog').open || !current()) return;
    setIcon($('quick-play'), playing ? 'Pause' : finished ? 'RotateCcw' : 'Play', playing ? 'Pause preview' : finished ? 'Replay preview' : 'Play preview');
    if (finishPending || finished) return;
    $('quick-state').textContent = waiting ? preparationText || 'Buffering…' : playing ? 'Playing preview' : 'Paused';
    const pane = player?.panes[0];
    if (atEnd && time >= current().end && pane?.wrap.classList.contains('has-picture') && !pane.failed) {
      // Seek back inside the final valid frame, then persist this individual alert.
      finishPending = true;
      const item = current(), version = generation, activePlayer = player;
      queueMicrotask(async () => {
        if (version !== generation || activePlayer !== player) return;
        finished = true;
        await player.seek(item.end-.05,false);
        if (version !== generation) return;
        finishPending = false;
        $('quick-state').textContent = item.reviewed ? 'Reviewed · next when ready' : 'Preview finished';
        save(item,version);
      });
    }
  }
  function makePlayer() {
    if (player) return;
    player = new ArchivePlayer({api, panes:[{video:$('quick-video'),still:$('quick-still'),
      overlay:$('quick-overlay'),wrap:$('quick-stage')}], update,
      message:message => { $('quick-state').textContent = message; }});
    player.windowSeconds = 3;
    player.clientId = clientId;
    // Reuse the main viewer's tab identity: the server's two-tab allowance still applies.
    // onOpen releases its sessions before a quick-review session is prepared.
  }
  async function show(next, play=true) {
    if (loading || !items[next]) return;
    const version = ++generation;
    index = next; finished = finishPending = false;
    const item = current();
    const ahead=items[index+1];
    cache.keep([item.preview_url,ahead?.preview_url]);
    $('quick-empty').hidden=true;
    makePlayer();
    // Reuse a prepared window for replay; otherwise cancel the previous tiny request.
    if (player.ids?.[0] !== item.camera || !player.window || item.start < player.window.start || item.end > player.window.end) player.reset();
    player.configure([item.camera],item.end);
    $('quick-content').hidden = false; $('quick-jump').value = String(index);
    $('quick-time').textContent = `${item.name} · ${stamp(item)}`;
    $('quick-download').hidden = !item.saved_clip;
    if (item.saved_clip) $('quick-download').href = `/api/events/${item.event_id}/download`;
    else $('quick-download').removeAttribute('href');
    $('quick-save').hidden = true;
    controls();
    if (item.state !== 'available') {
      player.reset();
      setIcon($('quick-play'),'Play','Play preview');
      player.overlay(player.panes[0],'Preview unavailable. The recording may still be uploading or may have expired.','gap');
      $('quick-state').textContent = 'Not marked reviewed · refresh to retry';
      return;
    }
    if (item.preview_url && !player.window) {
      $('quick-state').textContent='Loading preview…';
      player.overlay(player.panes[0],'Loading preview…');
      try {
        const url=await cache.load(item.preview_url);
        if(version !== generation)return;
        player.window={start:item.start,end:item.end,received:performance.now(),cameras:{[item.camera]:[{
          type:'mp4',url,start:item.start,end:item.end,parts:[{start:item.start,end:item.end,media_start:0,media_end:3}]
        }]}};
      } catch { if(version!==generation)return; } // Fall back to the full archive if a proxy expired.
    }
    await player.seek(item.start,play);
    if(version===generation && ahead?.preview_url) cache.load(ahead.preview_url).catch(()=>{});
    if (version !== generation) return;
  }
  async function load(append = false) {
    if (loading) return;
    loading = true;
    const version = generation;
    controls();
    $('quick-summary').textContent = 'Loading motion alerts…';
    try {
      const result = await api(`/api/review?scope=${$('quick-scope').value}${append && cursor ? '&cursor='+encodeURIComponent(cursor) : ''}`);
      if (version !== generation || !$('quick-dialog').open) return;
      items = append ? [...items,...result.items] : result.items; cursor = result.next_cursor;
      $('quick-summary').textContent = items.length ? summaryText(result.new_count,result.days) : $('quick-scope').value === 'new' ? 'You’re caught up. No unreviewed alerts in the past seven days.' : 'No motion alerts received in the past seven days.';
      $('quick-jump').replaceChildren();
      items.forEach((item,i) => { const option = document.createElement('option'); option.value=String(i); option.textContent=`${item.name} · ${stamp(item)}${item.reviewed ? ' · reviewed' : ''}`; $('quick-jump').append(option); });
      $('quick-content').hidden = !items.length;
      $('quick-empty').hidden=Boolean(items.length);
    } catch {
      if (version === generation) $('quick-summary').textContent = 'Could not load alerts. Use Refresh to try again.';
    } finally { if (version === generation) { loading = false; controls(); } }
  }
  async function restart() {
    const version = ++generation; loading=false; player?.reset(); items=[]; index=-1; cursor=null; finished=finishPending=false;
    $('quick-content').hidden=true; $('quick-empty').hidden=true;
    await load();
    if (version === generation && $('quick-dialog').open && items.length) await show(0);
  }
  async function next() {
    if (loading) return;
    const wanted = index+1, version=generation;
    if (wanted >= items.length && cursor) await load(true);
    if (version === generation && $('quick-dialog').open) {
      if (items[wanted]) await show(wanted);
      else { player?.reset(); cache.clear(); $('quick-content').hidden=true; $('quick-empty').hidden=false;
        $('quick-empty').querySelector('strong').textContent=items.some(i=>!i.reviewed) ? 'End of this queue' : 'You’re all caught up';
        $('quick-summary').textContent='Review complete. Skipped alerts remain in Unreviewed.'; refreshSummary(); }
    }
  }
  function stop() {
    generation++; summaryVersion++; loading=false; cache.clear();
    if (player) { player.reset(); clearInterval(player.timer); player=null; }
    items=[]; index=-1; cursor=null; finished=finishPending=false;
    $('quick-content').hidden=true; $('quick-jump').replaceChildren();
  }
  function open() { exitMode='browse'; $('quick-dialog').open=true; }
  function close(mode='browse') { exitMode=mode; $('quick-dialog').open=false; }
  $('quick-review-button').onclick = open;
  $('quick-browse').onclick=()=>close('browse');
  $('quick-latest').onclick=()=>close('latest');
  $('quick-dismiss').onclick=async()=>{
    const item=current(), version=generation; if(!item || dismissBusy)return;
    dismissBusy=true; controls();
    const wasReviewed=item.reviewed;
    const saved=await save(item,version);
    dismissBusy=false; controls();
    if(saved && version===generation) {
      if(!wasReviewed) { dismissed=item; $('quick-undo').hidden=false; }
      await next();
    }
  };
  $('quick-undo').onclick=async()=>{
    const item=dismissed; if(!item)return;
    try {
      await api('/api/review',{method:'DELETE',body:JSON.stringify({camera:item.camera,signal_id:item.signal_id})});
      item.reviewed=false; dismissed=null; $('quick-undo').hidden=true;
      refreshSummary(); const i=items.indexOf(item); if(i>=0)await show(i,false); else await restart();
    } catch { $('quick-summary').textContent='Could not undo. Try again.'; }
  };
  $('quick-dialog').addEventListener('wa-show',async () => {
    await onOpen(); if (!$('quick-dialog').open) return; $('quick-demo').hidden=!isDemo(); await restart();
  });
  $('quick-dialog').addEventListener('wa-hide',()=>{stop(); if(exitMode!=='event' && exitMode!=='reset')onClose?.(exitMode);});
  $('quick-dialog').addEventListener('keydown',e => {
    if (e.composedPath().some(el => ['INPUT','SELECT','TEXTAREA'].includes(el.tagName))) return;
    if (e.key.toLowerCase()==='d') {e.preventDefault(); $('quick-dismiss').click();}
    if (e.key==='ArrowRight') {e.preventDefault(); next();}
    if (e.key==='ArrowLeft') {e.preventDefault(); show(index-1);}
  });
  $('quick-scope').onchange=restart; $('quick-refresh').onclick=restart;
  $('quick-next').onclick=next; $('quick-previous').onclick=()=>show(index-1);
  $('quick-jump').onchange=()=>show(Number($('quick-jump').value));
  $('quick-play').onclick=()=> {
    if (!player || !current()) return;
    if (finished) show(index);
    else { player.autoplayBlocked=false; player.setPlaying(!player.playing); }
  };
  $('quick-save').onclick=()=>{ if (current()) save(current(),generation); };
  $('quick-full').onclick=()=>{ const item=current(); close('event'); if (item) openEvent(item); };
  for (const [id,icon,label] of [['quick-previous','SkipBack','Previous alert'],['quick-next','SkipForward','Next alert'],['quick-play','Play','Play preview'],['quick-refresh','RefreshCw','Refresh alerts']]) setIcon($(id),icon,label);
  return {open,refreshSummary,reset(){exitMode='reset';stop();dismissed=null;$('quick-undo').hidden=true;$('quick-dialog').open=false;}};
}
