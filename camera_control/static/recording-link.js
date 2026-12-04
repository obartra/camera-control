// A bookmark only: never contains a credential or grants access to recordings.
const KEY = 'camera-recording-return-v1';
export function parseRecordingLink(hash, now = Date.now() / 1000) {
  const params = new URLSearchParams(hash.replace(/^#/, ''));
  const camera = params.get('camera'), raw = params.get('at');
  if (!camera || !/^[a-z0-9][a-z0-9-]{0,31}$/.test(camera) ||
      !raw || !/^\d{1,12}(?:\.\d{1,3})?$/.test(raw) ||
      params.getAll('camera').length !== 1 || params.getAll('at').length !== 1) return null;
  const at = Number(raw);
  return at > 0 && at <= now + 30 ? { camera, at } : null;
}
export function recordingHash(target) {
  return '#' + new URLSearchParams({camera:target.camera,at:String(target.at)});
}
export function rememberRecordingLink(storage, hash, now = Date.now()) {
  const target = parseRecordingLink(hash, now / 1000);
  try {
    if (target) storage.setItem(KEY, JSON.stringify({target, expires:now + 600000}));
    else storage.removeItem(KEY);
  } catch {} // Playback links still work when already signed in without storage.
}
export function restoreRecordingLink(storage, now = Date.now()) {
  try {
    const pending = JSON.parse(storage.getItem(KEY) || 'null');
    storage.removeItem(KEY);
    if (pending && pending.expires > now && pending.expires <= now + 600000)
      return parseRecordingLink(recordingHash(pending.target), now / 1000);
  } catch {}
  return null;
}
