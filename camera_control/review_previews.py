"""Small disposable review proxies, prepared from existing local event copies.

No object-storage reads/writes. One single-threaded encode at a time shares the
interactive playback budget; a failed proxy never prevents archive playback.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from .db import connect

MAX_BYTES = 128_000_000
MAX_FILE = 2_000_000
AGE = 7 * 86400
VERSION = 1


def preview_key(row):
    return hashlib.sha256(json.dumps([VERSION,row['camera_id'],row['signal_id'],row['at'],row['filename']],separators=(',',':')).encode()).hexdigest()


def ready_path(settings, key, now=None):
    if not re.fullmatch('[a-f0-9]{64}', key):
        return None
    path = settings.data_dir/'review-previews'/f'{key}.mp4'
    try:
        stat = path.stat()
        if (time.time() if now is None else now)-AGE <= stat.st_mtime and 0 < stat.st_size <= MAX_FILE:
            return path
    except FileNotFoundError:
        pass
    return None


class ReviewPreviews:
    def __init__(self, settings, saved):
        self.settings, self.saved = settings, saved
        self.playback = saved.exports.playback
        self.root = settings.data_dir/'review-previews'
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.stop = threading.Event()
        self.retry = {}

    def start(self):
        threading.Thread(target=self.loop,daemon=True,name='review-previews').start()

    def loop(self):
        while not self.stop.wait(5):
            try:
                self.tick()
            except Exception:
                self.stop.wait(30)

    def prune(self, now):
        files=sorted(self.root.glob('*.mp4'),key=lambda p:p.stat().st_mtime)
        total=sum(p.stat().st_size for p in files)
        for p in files:
            stat=p.stat()
            if stat.st_mtime < now-AGE or total > MAX_BYTES:
                total-=stat.st_size
                p.unlink(missing_ok=True)
        for p in self.root.glob('*.partial'):
            p.unlink(missing_ok=True)
        self.retry={k:v for k,v in self.retry.items() if v>now}

    def tick(self, now=None):
        now=time.time() if now is None else now
        # Never contend with interactive FFmpeg or exports; inspect again next tick.
        if self.playback.worker and self.playback.worker.is_alive():return
        if not self.playback.processing.acquire(blocking=False):return
        try:
            self.prune(now)
            if shutil.disk_usage(self.root).free < 512_000_000:return
            with connect(self.settings) as con:
                rows=con.execute('''SELECT s.*,c.filename,c.first_at,c.last_at FROM motion_signals s
                    JOIN event_clips c ON c.event_id=s.event_id
                    JOIN motion_events e ON e.id=s.event_id
                    WHERE s.at>=? AND s.at<=? AND c.state='ready' AND c.expires>?
                    AND c.first_at=e.first_at AND c.last_at=e.last_at
                    ORDER BY s.at DESC LIMIT 500''',(now-AGE,now,now)).fetchall()
            allowed={c['id'] for c in self.settings.cameras}
            for row in rows:
                key=preview_key(row)
                if row['camera_id'] not in allowed or ready_path(self.settings,key,now) or key in self.retry:continue
                self.retry[key]=now+300
                files=sorted(self.root.glob('*.mp4'),key=lambda p:p.stat().st_mtime)
                total=sum(p.stat().st_size for p in files)
                while files and total+MAX_FILE>MAX_BYTES:
                    oldest=files.pop(0)
                    if oldest.stat().st_mtime >= row['at']:return
                    total-=oldest.stat().st_size; oldest.unlink(missing_ok=True)
                source=self.saved.open(row['event_id'])
                if source is None:return
                with source:self.build(row, source, key)
                return  # At most one three-second encode per tick.
        finally:
            self.playback.processing.release()

    def build(self, row, source, key):
        # Holding the fd survives event-copy eviction while preparing this proxy.
        fd=source.fileno()
        path=f'/dev/fd/{fd}'
        probe=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','json',path],pass_fds=(fd,),capture_output=True,timeout=10,check=True)
        duration=float(json.loads(probe.stdout)['format']['duration'])
        # Historical saved clips used ten seconds before the alert; newer ones use five.
        padding=duration-(row['last_at']-row['first_at']+60)
        if not 4.5 <= padding <= 10.5:raise ValueError('unknown_event_copy_timing')
        offset=row['at']-row['first_at']+padding-.5
        if offset < 0 or offset+3 > duration+.05:raise ValueError('preview_outside_copy')
        partial=self.root/f'{key}.partial'
        try:
            subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-threads','1','-filter_threads','1',
                '-ss',str(offset),'-i',path,'-t','3','-an','-vf',
                "scale=w='min(854,iw)':h='min(480,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,fps=15",'-c:v','libx264','-preset','veryfast','-crf','27',
                '-maxrate','600k','-bufsize','1200k','-pix_fmt','yuv420p','-threads','1',
                '-movflags','+faststart','-fs',str(MAX_FILE),'-f','mp4',str(partial)],
                pass_fds=(fd,),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30,check=True)
            check=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(partial)],capture_output=True,timeout=10,check=True)
            if not 2.9 <= float(json.loads(check.stdout)['format']['duration']) <= 3.1 or partial.stat().st_size>MAX_FILE:
                raise ValueError('invalid_preview')
            os.utime(partial,(row['at'],row['at']))
            partial.replace(self.root/f'{key}.mp4')
        finally:
            partial.unlink(missing_ok=True)
