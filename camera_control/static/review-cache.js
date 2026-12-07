// Two small private previews in memory only. Abort and revoke on navigation/exit.
export class ReviewCache {
  constructor(fetcher = fetch, urls = URL, timeout = 8000) { this.timeout=timeout; this.fetcher=(...args)=>fetcher(...args); this.urls=urls; this.entries=new Map(); }
  keep(keys) {
    const allowed=new Set(keys.filter(Boolean));
    for (const [key,entry] of this.entries) if (!allowed.has(key)) {
      entry.controller.abort(); if (entry.url) this.urls.revokeObjectURL(entry.url); this.entries.delete(key);
    }
  }
  clear() { this.keep([]); }
  load(key) {
    if (this.entries.has(key)) return this.entries.get(key).promise;
    if (this.entries.size >= 2) throw Error('preview_cache_full');
    const entry={controller:new AbortController()};
    const timer=setTimeout(()=>entry.controller.abort(),this.timeout);
    entry.promise=(async()=>{
      const response=await this.fetcher(key,{signal:entry.controller.signal,credentials:'same-origin'});
      if (!response.ok || !response.headers.get('Content-Type')?.startsWith('video/mp4')) throw Error('preview_unavailable');
      const reader=response.body.getReader(), chunks=[]; let bytes=0;
      try {
        while(true) { const {done,value}=await reader.read(); if(done)break;
          bytes+=value.byteLength; if(bytes>2000000)throw Error('preview_too_large'); chunks.push(value);
        }
      } finally { await reader.cancel(); }
      if(entry.controller.signal.aborted)throw new DOMException('Aborted','AbortError');
      entry.url=this.urls.createObjectURL(new Blob(chunks,{type:'video/mp4'})); return entry.url;
    })().catch(error=>{ if(this.entries.get(key)===entry)this.entries.delete(key); throw error; }).finally(()=>clearTimeout(timer));
    this.entries.set(key,entry); return entry.promise;
  }
}
