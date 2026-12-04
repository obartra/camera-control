// Authenticated export and motion views; no access to the camera configuration.
export function initializeClips({ api, getCamera, getTime, getDate, getEnd, selectTime, formatTime, loadEvents, watchEvent, playEvents }) {
  const $ = (id) => document.getElementById(id);
  let selectedCamera = null, jobCamera = null, job = null, poll = null, generation = 0;
  const message = (text) => { $('export-message').textContent = text; };
  const localInput = (stamp, zone) => {
    const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
      timeZone: zone, year:'numeric', month:'2-digit', day:'2-digit',
      hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23',
    }).formatToParts(new Date(stamp * 1000)).map(p => [p.type,p.value]));
    return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:${parts.second}`;
  };
  function open(start = getTime()-5, end = Math.min(getTime()+60,getEnd(),Date.now()/1000)) {
    selectedCamera = getCamera();
    if (job && (arguments.length === 0 || !['ready','failed'].includes(job.state))) {
      selectedCamera = jobCamera;
      start = job.start; end = job.end;
    } else if (job) {
      job = null;
      $('export-download').hidden = true;
    }
    if (!selectedCamera) return;
    $('recordings-dialog').open = false;
    $('events-dialog').open = false;
    $('export-dialog').open = true;
    $('export-camera').textContent = `${selectedCamera.name} · ${selectedCamera.timezone}`;
    $('export-start').value = localInput(start, selectedCamera.timezone);
    $('export-end').value = localInput(end, selectedCamera.timezone);
    if (!job) message('Choose a range of up to 30 minutes. Recordings must cover the whole range.');
  }
  async function resolve(value) {
    const [date,time] = value.split('T');
    if (!date || !time) throw Error('Choose a start and end time.');
    const result = await api(`/api/cameras/${selectedCamera.id}/moment?date=${encodeURIComponent(date)}&time=${encodeURIComponent(time)}`);
    if (result.times.length !== 1) throw Error('This time occurs twice during a clock change. Choose an unambiguous time.');
    return result.times[0];
  }
  async function updateJob() {
    const current = job, version = generation;
    if (!current) return;
    try {
      const result = await api(`/api/exports/${current.id}`);
      if (version !== generation || current.id !== job?.id) return;
      job = result;
      const labels = {queued:'Queued',fetching:'Reading recordings',trimming:'Preparing clip',stitching:'Joining recordings'};
      message(result.state === 'ready' ? `Ready · ${(result.bytes/1e6).toFixed(1)} MB${result.gaps?.length ? ` · ${result.gaps.length} marked gap(s)` : ''}. Download to keep a copy.` : result.state === 'failed' ? result.error.replaceAll('_',' ') : `${labels[result.state] || result.state} · ${result.progress}%`);
      $('export-download').hidden = result.state !== 'ready';
      if (result.state === 'ready') $('export-download').href = `/api/exports/${result.id}/download`;
      const pending = !['ready','failed'].includes(result.state);
      $('create-export').disabled = pending;
      if (pending) poll = setTimeout(updateJob,2000);
    } catch (error) {
      if (version !== generation) return;
      if (error.message === 'export_expired') {
        job = null;
        $('export-download').hidden = true;
        $('create-export').disabled = false;
        message('This temporary clip expired. Create it again to download.');
        return;
      }
      message(`Connection interrupted: ${error.message.replaceAll('_',' ')}. Checking again…`);
      poll = setTimeout(updateJob,10000);
    }
  }
  $('create-export').onclick = async () => {
    const version = generation;
    $('create-export').disabled = true;
    $('export-download').hidden = true;
    try {
      const [start,end] = await Promise.all([resolve($('export-start').value),resolve($('export-end').value)]);
      const result = await api('/api/exports',{method:'POST',body:JSON.stringify({camera:selectedCamera.id,start,end})});
      if (version !== generation) return;
      job = result;
      jobCamera = selectedCamera;
      clearTimeout(poll);
      await updateJob();
    } catch (error) {
      if (version !== generation) return;
      message(error.message.replaceAll('_',' '));
      $('create-export').disabled = false;
    }
  };
  $('export-range').onclick = () => open();
  async function refreshEvents() {
    const camera = getCamera(), date = getDate(), version = generation;
    if (!camera) return;
    $('event-status').textContent = 'Loading motion events…';
    $('event-list').replaceChildren();
    $('play-events').disabled = true;
    $('events-context').textContent = `${camera.name} · ${date} · ${camera.timezone}`;
    try {
      const result = await loadEvents();
      if (!result) return;
      if (version !== generation || camera.id !== getCamera()?.id || date !== getDate()) return;
      $('events-context').textContent = `${camera.name} · ${date} · ${camera.timezone}`;
      $('event-status').textContent = result.events.length
        ? `${result.events.length} motion event${result.events.length === 1 ? '' : 's'} · newest first`
        : result.source === 'none' ? 'Motion alerts are not connected for this camera.' : 'No motion alerts received for this date.';
      $('play-events').disabled = !result.events.some(e => ['available','available_with_gaps'].includes(e.state));
      $('event-list').replaceChildren();
      for (const event of result.events) {
        const row = document.createElement('div'); row.className = 'event-row';
        const watch = document.createElement('wa-button');
        watch.textContent = `${formatTime(event.first_at)} · ${Math.round(event.end-event.start)} sec`;
        watch.setAttribute('aria-label', `View motion at ${formatTime(event.first_at)}`);
        watch.onclick = () => { $('events-dialog').open = false; watchEvent(event); };
        const state = document.createElement('span'); state.className = 'muted';
        state.textContent = event.state.replaceAll('_',' ');
        const save = document.createElement('wa-button'); save.textContent = 'Export';
        save.disabled = !['available','available_with_gaps'].includes(event.state);
        save.onclick = () => open(event.start,event.end);
        row.append(watch,state,save); $('event-list').append(row);
        if (event.saved_clip?.state === 'ready') {
          state.textContent += ` · copy expires by ${new Date(event.saved_clip.expires*1000).toLocaleDateString(undefined,{month:'short',day:'numeric'})}`;
          const download = document.createElement('a'); download.className='button';
          download.href=`/api/events/${event.id}/download`; download.textContent='Download saved clip';
          download.title=`Automatic copy · expires ${new Date(event.saved_clip.expires*1000).toLocaleString()}`;
          row.append(download);
        } else if (event.saved_clip) {
          state.textContent += ` · clip ${event.saved_clip.state.replaceAll('_',' ')}`;
        }
      }
    } catch {
      if (version === generation && camera.id === getCamera()?.id && date === getDate())
        $('event-status').textContent = 'Could not load events. Try refreshing.';
    }
  }
  $('motion-refresh').onclick = refreshEvents;
  $('events-dialog').addEventListener('wa-show',refreshEvents);
  $('play-events').onclick = () => { $('events-dialog').open = false; playEvents(); };
  return { reset() {
    generation++; clearTimeout(poll); job=null; $('events-dialog').open=false;
    $('export-dialog').open=false; $('export-download').hidden=true;
    $('export-download').removeAttribute('href'); $('create-export').disabled=false;
    $('event-list').replaceChildren();
  }};
}
