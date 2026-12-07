// A browser-only data adapter. Never imported by the authenticated application.
export function createDemoApi(data, { storage, base = './' } = {}) {
  const key = 'camera-control-public-demo-views-v1';
  let views = [];
  try { views = JSON.parse(storage?.getItem(key) || '[]'); } catch {}
  if (!Array.isArray(views)) views = [];
  const reviewKey = 'camera-control-public-demo-reviews-v1';
  let reviewed = [];
  try { reviewed = JSON.parse(storage?.getItem(reviewKey) || '[]'); } catch {}
  if (!Array.isArray(reviewed)) reviewed = [];
  const alerts = data.status.cameras.flatMap(camera => (data.runs[camera.id] || [])
    .filter(run => run.end-run.start >= 3.5).map((run,i) => ({
      camera:camera.id, name:camera.name || camera.id, timezone:camera.timezone || 'UTC',
      signal_id:`sample-${camera.id}-${i}`, event_id:`sample-${camera.id}-${i}`,
      at:run.start+1, start:run.start+.5, end:run.start+3.5,
      preview_url:run.preview_url ? new URL(run.preview_url,base).href : null, event_start:run.start, event_end:run.end, state:'available', saved_clip:false,
    }))).sort((a,b)=>a.at-b.at);
  let sequence = 0;
  const cameras = new Set(data.status.cameras.map(c => c.id));
  const reply = (body, status = 200) => new Response(JSON.stringify(body), {
    status, headers: { 'Content-Type': 'application/json' },
  });
  return async (input, options = {}) => {
    if (options.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
    const url = new URL(input, 'https://demo.invalid');
    const path = url.pathname, method = options.method || 'GET';
    let body;
    try { body = options.body ? JSON.parse(options.body) : {}; }
    catch { return reply({ error: 'invalid_request' }, 400); }
    if (path === '/api/auth/me') return reply({ username: 'public-demo', demo: true });
    if (path === '/api/status') return reply(data.status);
    if (path === '/api/review') {
      if (method === 'POST' || method === 'DELETE') {
        if (!alerts.some(a=>a.camera===body.camera && a.signal_id===body.signal_id)) return reply({error:'invalid_review'},400);
        reviewed = method==='DELETE' ? reviewed.filter(id=>id!==body.signal_id) : [...new Set([...reviewed,body.signal_id])];
        try { storage?.setItem(reviewKey,JSON.stringify(reviewed)); } catch {}
        return reply({reviewed:method!=='DELETE'});
      }
      const items=alerts.map(a=>({...a,reviewed:reviewed.includes(a.signal_id)}));
      const new_count=items.filter(a=>!a.reviewed).length;
      if (url.searchParams.get('summary')) return reply({new_count,days:7});
      return reply({items:items.filter(a=>url.searchParams.get('scope')==='all' || !a.reviewed),next_cursor:null,new_count,days:7});
    }
    if (path === '/api/views') {
      if (method === 'PUT' || method === 'DELETE') {
        if (typeof body.name !== 'string' || !body.name.trim() || body.name.length > 80)
          return reply({ error: 'invalid_view_name' }, 400);
        if (method === 'PUT' && (!Array.isArray(body.ids) ||
            !body.ids.length || body.ids.length > 12 ||
            body.ids.some(c => !cameras.has(c))))
          return reply({ error: 'invalid_cameras' }, 400);
        views = views.filter(v => v.name !== body.name);
        if (method === 'PUT') views.push(body);
        views = views.slice(-20);
        try { storage?.setItem(key, JSON.stringify(views)); } catch {}
      }
      return reply({ views });
    }
    const cameraRoute = path.match(/^\/api\/cameras\/([^/]+)\/(timeline|moment|events)$/);
    if (cameraRoute) {
      const [, cid, action] = cameraRoute;
      if (!cameras.has(cid)) return reply({ error: 'unknown_camera' }, 404);
      if (action === 'moment') {
        const stamp = Date.parse(`${url.searchParams.get('date')}T${url.searchParams.get('time')}Z`) / 1000;
        return Number.isFinite(stamp) ? reply({ times: [stamp] }) : reply({ error: 'invalid_time' }, 400);
      }
      if (action === 'events') return reply({events:alerts.filter(a=>a.camera===cid && url.searchParams.get('date')===data.date).map(a=>({
        id:a.event_id,start:a.event_start,end:a.event_end,first_at:a.at,last_at:a.at,
        state:'available',count:1,clip_state:null,
      })),source:'demo'});
      if (url.searchParams.get('date') === data.date) return reply(data.timelines[cid]);
      const start = Date.parse(`${url.searchParams.get('date')}T00:00:00Z`) / 1000;
      if (!Number.isFinite(start)) return reply({ error: 'invalid_date' }, 400);
      return reply({ ...data.timelines[cid], start, end: start + 86400,
        clips: [], gaps: [{ start, end: start + 86400 }], covered_seconds: 0 });
    }
    if (path === '/api/playback' && method === 'POST') {
      if (!Array.isArray(body.cameras) || !body.cameras.length || body.cameras.length > 12 ||
          body.cameras.some(c => !cameras.has(c)) || !Number.isFinite(body.start))
        return reply({ error: 'invalid_playback_window' }, 400);
      const end = body.start + (body.seconds || 120);
      return reply({ id: `demo-${++sequence}`, start: body.start, end,
        state: 'ready', error: null, progress: {}, cameras: Object.fromEntries(
          body.cameras.map(cid => [cid, data.runs[cid]
            .filter(r => r.end > body.start && r.start < end)
            .map(r => ({ ...r, url: new URL(r.url, base).href }))])) });
    }
    if (path.startsWith('/api/playback/') && method === 'DELETE') return reply({ ok: true });
    return reply({ error: 'This feature requires a self-hosted server. The public demo only uses sample files.' }, 409);
  };
}
