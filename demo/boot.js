import { createDemoApi } from './demo-api.js';
import { setIcon } from './icons.js';

async function start() {
  const base = new URL('../', import.meta.url);
  const response = await fetch(new URL('demo-data.json', base));
  if (!response.ok) throw Error('Could not load sample recordings. Reload to try again.');
  const data = await response.json();
  let storage;
  try { storage = localStorage; } catch {}
  const api = createDemoApi(data, { storage, base });
  const originalFetch = globalThis.fetch.bind(globalThis);
  globalThis.fetch = (input, options) => {
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    if (url.origin === location.origin && url.pathname.startsWith('/api/'))
      return api(url.href, options);
    // All network traffic is confined to this demo's own published assets.
    if (url.origin !== base.origin || !url.pathname.startsWith(base.pathname))
      return Promise.reject(Error('The public demo does not connect to external services.'));
    return originalFetch(input, options);
  };
  const { boot } = await import('./app.js');
  await boot({ startAtLatest: false, startInReview:false });
  const $ = id => document.getElementById(id);
  const about = () => $('demo-about').showModal();
  $('demo-close').onclick = () => $('demo-about').close();
  $('logout').hidden = true;
  setIcon($('save-preset'), 'BookmarkPlus', 'Save view in this browser');
  // Explain unavailable server features instead of presenting dead controls.
  for (const id of ['follow-latest', 'export-range', 'create-export', 'motion-refresh']) {
    $(id).disabled = true;
    $(id).title = 'Available in the self-hosted app. This demo uses a fixed sample archive.';
  }
  $('time-jump').value = '15:00:00';
  $('quality').disabled = true;
  $('quality').title = 'The sample footage is already 360p; no server conversion is needed.';
  for (const button of document.querySelectorAll('[data-install]')) button.hidden = true;
  $('demo').hidden = true;
  const help = document.createElement('button');
  help.className = 'demo demo-help';
  help.textContent = 'DEMO · About';
  help.onclick = about;
  $('demo').after(help);
  $('demo-banner').textContent = 'Public demo. Generated sample footage; no live cameras.';
  $('event-status').textContent = 'Motion alerts require a self-hosted server.';
  $('recordings-dialog').addEventListener('wa-after-show', () => {
    $('event-status').textContent = 'Motion alerts require a self-hosted server.';
  });
  // Rewrite dynamic download links to static files, including context-menu opens.
  const rewriteDownloads = () => {
    for (const anchor of document.querySelectorAll('a[href]')) {
      const match = new URL(anchor.href).pathname.match(/^\/api\/recordings\/(\d+)\/download$/);
      if (!match || !data.downloads[match[1]]) continue;
      const file = data.downloads[match[1]];
      anchor.href = new URL(file, base).href;
      anchor.download = file.split('/').pop();
    }
  };
  rewriteDownloads();
  new MutationObserver(rewriteDownloads).observe($('app'), {
    subtree: true, childList: true, attributes: true, attributeFilter: ['href'],
  });
  new MutationObserver(rewriteDownloads).observe($('recordings-dialog'), {
    subtree: true, childList: true, attributes: true, attributeFilter: ['href'],
  });
}
start().catch(error => {
  document.getElementById('login').hidden = false;
  document.getElementById('app').hidden = true;
  document.getElementById('login-error').textContent = error.message;
});
