import { ArchivePlayer } from '/assets/player.js';
import { setIcon } from '/assets/icons.js';

export function initializeQuickReview({api, onOpen, openEvent, isDemo, clientId}) {
  const $ = id => document.getElementById(id);
  let items = [], index = -1, cursor = null, player = null, generation = 0, loading = false;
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
    $('quick-next').disabled = loading || (index >= items.length-1 && !cursor);
    $('quick-jump').disabled = loading;
    $('quick-play').disabled = !current() || current().state !== 'available';
    $('quick-progress').textContent = `${index+1} / ${items.length}${cursor ? '+' : ''}`;
  }
  async function save(item, version) {
    if (item.reviewed || item.saving) return;
    item.saving = true;
    try {
      await api('/api/review',{method:'POST',body:JSON.stringify({camera:item.camera,signal_id:item.signal_id})});
      item.reviewed = true;
      refreshSummary();
      if (version === generation) { $('quick-state').textContent = 'Reviewed · next when ready'; $('quick-save').hidden = true; }
    } catch {
      if (version === generation) { $('quick-state').textContent = 'Preview finished · progress not saved'; $('quick-save').hidden = false; }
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
  async function show(next) {
    if (loading || !items[next]) return;
    const version = ++generation;
    index = next; finished = finishPending = false;
    const item = current();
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
    await player.seek(item.start,true);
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
    } catch {
      if (version === generation) $('quick-summary').textContent = 'Could not load alerts. Use Refresh to try again.';
    } finally { if (version === generation) { loading = false; controls(); } }
  }
  async function restart() {
    const version = ++generation; loading=false; player?.reset(); items=[]; index=-1; cursor=null; finished=finishPending=false;
    $('quick-content').hidden=true;
    await load();
    if (version === generation && $('quick-dialog').open && items.length) await show(0);
  }
  async function next() {
    if (loading) return;
    const wanted = index+1, version=generation;
    if (wanted >= items.length && cursor) await load(true);
    if (version === generation && $('quick-dialog').open) await show(wanted);
  }
  function stop() {
    generation++; summaryVersion++; loading=false;
    if (player) { player.reset(); clearInterval(player.timer); player=null; }
    items=[]; index=-1; cursor=null; finished=finishPending=false;
    $('quick-content').hidden=true; $('quick-jump').replaceChildren();
  }
  $('quick-review-button').onclick = () => { $('quick-dialog').open=true; };
  $('quick-dialog').addEventListener('wa-show',async () => {
    await onOpen(); if (!$('quick-dialog').open) return; $('quick-demo').hidden=!isDemo(); await restart();
  });
  $('quick-dialog').addEventListener('wa-hide',stop);
  $('quick-dialog').addEventListener('keydown',e => {
    if (e.composedPath().some(el => ['INPUT','SELECT','TEXTAREA'].includes(el.tagName))) return;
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
  $('quick-save').onclick=()=>{ if (finished && current()) save(current(),generation); };
  $('quick-full').onclick=()=>{ const item=current(); $('quick-dialog').open=false; if (item) openEvent(item); };
  for (const [id,icon,label] of [['quick-previous','SkipBack','Previous alert'],['quick-next','SkipForward','Next alert'],['quick-play','Play','Play preview'],['quick-refresh','RefreshCw','Refresh alerts']]) setIcon($(id),icon,label);
  return {refreshSummary,reset(){stop();$('quick-dialog').open=false;}};
}
