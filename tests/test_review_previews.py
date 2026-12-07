import json
import os
import subprocess
import time
import pytest
from camera_control.db import connect, initialize
from camera_control.review_previews import ReviewPreviews, preview_key, ready_path, MAX_FILE
from camera_control.events import ingest
from camera_control.review import listing, mark
from camera_control.web import create_app
from camera_control import auth


@pytest.mark.parametrize('padding',[5,10])
def test_small_proxy_generated_from_local_copy_with_historical_padding(settings, archive, padding):
    now=time.time(); stamp=now-300
    eid=ingest(settings,'e330','sample',stamp,now=now)
    app=create_app(settings,archive[0]); saved=app.extensions['event_clips']; cache=app.extensions['review_previews']
    name='a'*32+'.mp4'; path=saved.root/name
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f'color=c=green:s=160x90:r=15:d={60+padding}',
                    '-c:v','libx264','-preset','ultrafast','-threads','1',str(path)],check=True)
    with connect(settings) as con:
        con.execute("INSERT INTO event_clips(event_id,first_at,last_at,state,filename,bytes,created,expires) VALUES(?,?,?,'ready',?,?,?,?)",(eid,stamp,stamp,name,path.stat().st_size,now,now+86400))
    try:
        cache.tick(now=now)
        report=listing(settings,'viewer',now=now)
        item=report['items'][0]
        # A local event copy still provides review even when the rolling originals have expired.
        assert item['state']=='available' and item['preview_url']
        files=list(cache.root.glob('*.mp4')); assert len(files)==1 and files[0].stat().st_size<MAX_FILE
        meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_name,height','-of','json',str(files[0])]))
        assert 2.9<float(meta['format']['duration'])<3.1
        assert len(meta['streams'])==1 and meta['streams'][0]['codec_name']=='h264'
        client=app.test_client()
        assert client.get(item['preview_url'],base_url=settings.origin).status_code==401
        auth.set_password(settings,'viewer','correct-demo-password')
        client.post('/api/auth/login',base_url=settings.origin,headers={'Origin':settings.origin},json={'username':'viewer','password':'correct-demo-password'})
        response=client.get(item['preview_url'],base_url=settings.origin,headers={'Range':'bytes=0-31'})
        assert response.status_code==206 and len(response.data)==32
        assert 'Content-Disposition' not in response.headers
        assert 'no-store' in response.headers['Cache-Control']
        assert client.head(item['preview_url'],base_url=settings.origin).status_code==200
        assert client.get(item['preview_url'],base_url=settings.origin,headers={'Range':'bytes=99999999-'}).status_code==416
        assert ready_path(settings,files[0].stem,now=now+8*86400) is None
        cache.prune(now+8*86400); assert not files[0].exists()
    finally:app.extensions['playback'].close()


def test_cache_budget_expiry_and_unsafe_paths(settings,archive,monkeypatch):
    app=create_app(settings,archive[0]); cache=app.extensions['review_previews']; now=time.time()
    monkeypatch.setattr('camera_control.review_previews.MAX_BYTES',5)
    for i in range(3):
        p=cache.root/f'{i:064x}.mp4';p.write_bytes(b'123');os.utime(p,(now-i,now-i))
    cache.prune(now)
    assert sum(p.stat().st_size for p in cache.root.glob('*.mp4'))<=5
    assert ready_path(settings,'../outside') is None
    assert preview_key({'camera_id':'a','signal_id':'b','at':1,'filename':'first'}) != preview_key({'camera_id':'a','signal_id':'b','at':1,'filename':'replacement'})
    app.extensions['playback'].close()


def test_dismiss_undo_is_account_scoped(settings):
    initialize(settings);ingest(settings,'e330','alert',1000,now=1100)
    body={'camera':'e330','signal_id':'alert'}
    mark(settings,'alice',body,now=1100);mark(settings,'bob',body,now=1100)
    mark(settings,'alice',body,now=1100,undo=True)
    assert listing(settings,'alice',summary=True,now=1100)['new_count']==1
    assert listing(settings,'bob',summary=True,now=1100)['new_count']==0
