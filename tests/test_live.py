import json
import os
import struct
import subprocess
import time
from pathlib import Path
import pytest
from camera_control.live_mp4 import box, boxes, init_tracks, normalize
from camera_control.live_capture import Source, atomic
from camera_control.live import Live


@pytest.fixture
def fragments(tmp_path):
    p = tmp_path / 'synthetic.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=20',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=16000', '-t', '6',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '40', '-bf', '0', '-c:a', 'aac',
                    '-movflags', '+frag_keyframe+empty_moov+default_base_moof', str(p)], check=True)
    data = p.read_bytes()
    return p, data


def test_normalized_fragments_keep_encoded_samples_and_decode_clocks(fragments, tmp_path):
    _, data = fragments
    init, tracks, clocks, output = b'', None, {}, b''
    offset = 0
    durations = []
    for kind, body in boxes(data):
        raw = box(kind, body)
        if kind in (b'ftyp', b'moov'):
            init += raw
            if kind == b'moov':
                tracks = init_tracks(init)
        if kind == b'moof':
            moof, start = raw, offset
        if kind == b'mdat':
            part, duration, clocks = normalize(moof, raw, start, tracks, clocks)
            assert list(boxes(part))[-1][1] == body
            output += part; durations.append(duration)
        offset += len(raw)
    target = tmp_path / 'normalized.mp4'; target.write_bytes(init + output)
    result = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(target), '-f', 'null', '-'], capture_output=True)
    assert result.returncode == 0 and not result.stderr
    assert 5.9 < sum(durations) < 6.2


def test_partial_upload_only_publishes_whole_fragments(fragments, tmp_path):
    _, data = fragments
    init_end = data.index(b'moof') - 4
    first_size = struct.unpack_from('>I', data, init_end)[0]
    mdat_start = init_end + first_size
    first_end = mdat_start + struct.unpack_from('>I', data, mdat_start)[0]
    upload = tmp_path / 'growing'; upload.write_bytes(data[:first_end - 10])
    root = tmp_path / 'ring'; root.mkdir()
    st = upload.stat(); source = Source(upload, (st.st_dev, st.st_ino), time.time() - 3, root)
    assert source.read(time.time()) == []
    with upload.open('ab') as f: f.write(data[first_end - 10:first_end])
    rows = source.read(time.time())
    assert len(rows) == 1 and (root / rows[0]['name']).is_file()
    assert source.read(time.time()) == []
    source.close()
    assert upload.read_bytes() == data[:first_end]


def test_bad_offsets_fail_closed(fragments):
    _, data = fragments
    init_end = data.index(b'moof') - 4
    init = data[:init_end]; size = struct.unpack_from('>I', data, init_end)[0]
    moof = bytearray(data[init_end:init_end+size])
    pos = moof.index(b'trun') + 12
    moof[pos:pos+4] = struct.pack('>i', 2_000_000_000)
    end = init_end + size
    mdat = data[end:end + struct.unpack_from('>I', data, end)[0]]
    with pytest.raises(ValueError, match='outside_fragment'):
        normalize(bytes(moof), mdat, init_end, init_tracks(init), {})


def make_index(root, now, epoch='a'*24):
    token = 'b'*24
    rows = [dict(name=f'{token}-{i}.m4s', init=f'{token}.mp4', start=now-8+i*2,
                 end=now-6+i*2, duration=2, size=10) for i in range(3)]
    value = dict(epoch=epoch, updated=now, cameras={'e330':dict(sequence=12,discontinuities=2,segments=rows)})
    atomic(root / 'index.json', json.dumps(value).encode())
    for r in rows: atomic(root / r['name'], b'1234567890')
    atomic(root / rows[0]['init'], b'init')
    return value


def test_live_manifest_is_continuous_bounded_and_stale_fail_closed(tmp_path):
    now = time.time(); data = make_index(tmp_path, now); live = Live(tmp_path)
    snap = live.snapshot(['e330']); assert snap['target'] == now - 8
    manifest = live.manifest('e330', data['epoch'])
    assert '#EXT-X-ENDLIST' not in manifest
    assert '#EXT-X-DISCONTINUITY-SEQUENCE:2' in manifest
    assert live.snapshot(['e330','missing']) is None
    assert live.asset('missing', 'b'*24+'.mp4') is None
    assert live.asset('e330', '../index.json') is None
    with live.asset('e330', 'b'*24+'.mp4') as f: assert f.read() == b'init'
    make_index(tmp_path, now-20)
    assert live.snapshot(['e330']) is None
    assert live.manifest('e330', data['epoch']) is None


def test_live_endpoints_require_session_and_scope(settings, monkeypatch, tmp_path):
    from camera_control.web import create_app
    from camera_control.auth import create_session, COOKIE
    root=tmp_path/'ring';root.mkdir();data=make_index(root,time.time())
    monkeypatch.setenv('LIVE_PREVIEW_DIR',str(root))
    app=create_app(settings);client=app.test_client()
    app.config['SERVER_NAME']='127.0.0.1:8091'
    url='/api/live/e330/'+data['epoch']+'.m3u8'
    assert client.get(url).status_code==401
    token=create_session(settings,'test-user');client.set_cookie(COOKIE,token,domain='127.0.0.1')
    assert client.get(url).status_code==200
    assert client.get('/api/live/e330/assets/'+ 'b'*24+'.mp4').data==b'init'
    assert client.get('/api/live/entry/assets/'+ 'b'*24+'.mp4').status_code==410
    assert client.get('/api/live/missing/'+data['epoch']+'.m3u8').status_code==404
    app.extensions['playback'].close()


def test_observer_reattach_does_not_reinsert_evicted_fragments(tmp_path):
    from camera_control.live_capture import Capture
    c=Capture({'output':str(tmp_path),'secret_file':'unused','cameras':[dict(id='e330',home='/srv/sftpgo/data/camera-one',username='camera-one',timezone='UTC')]})
    c.append('e330',[dict(start=100,end=102),dict(start=102,end=104)])
    c.rows['e330'].pop(0)
    c.append('e330',[dict(start=100,end=102),dict(start=102,end=104),dict(start=104,end=106)])
    assert [r['start'] for r in c.rows['e330']]==[102,104]


def test_invalid_index_cannot_break_archive_fallback(tmp_path):
    live=Live(tmp_path)
    for value in ({}, {'updated':time.time(),'epoch':'../secret','cameras':{}}, {'updated':time.time(),'epoch':'a'*24,'cameras':{'e330':{}}}):
        atomic(tmp_path/'index.json',json.dumps(value).encode())
        assert live.snapshot(['e330']) is None


def test_preview_health_reports_observer_failure(settings, monkeypatch, tmp_path):
    from camera_control.db import initialize
    from camera_control.health import status
    initialize(settings);monkeypatch.setenv('LIVE_PREVIEW_DIR',str(tmp_path/'missing'))
    assert 'live-preview' in {i['id'] for i in status(settings)['issues']}


def test_preview_write_cap_is_checked_before_writing(fragments, tmp_path, monkeypatch):
    from camera_control import live_capture
    p,data=fragments;root=tmp_path/'ring';root.mkdir();st=p.stat()
    monkeypatch.setattr(live_capture,'MAX_TOTAL',100)
    source=Source(p,(st.st_dev,st.st_ino),time.time()-7,root)
    assert source.read(time.time())==[]
    assert list(root.iterdir())==[]
    source.close()


def test_rollover_discontinuity_survives_an_empty_window(tmp_path):
    from camera_control.live_capture import Capture
    c=Capture({'output':str(tmp_path),'secret_file':'unused','cameras':[dict(id='e330',home='/srv/sftpgo/data/camera-one',username='camera-one',timezone='UTC')]})
    c.append('e330',[dict(start=100,end=102,init='one')]);c.rows['e330'].clear()
    c.append('e330',[dict(start=120,end=122,init='two')])
    assert c.rows['e330'][0]['cc']==1


def test_init_identity_ignores_recording_creation_dates(fragments):
    from camera_control.live_mp4 import canonical_init
    _,data=fragments;data=data[:data.index(b'moof')-4]
    changed=bytearray(data)
    for kind in (b'mvhd',b'tkhd',b'mdhd'):
        pos=changed.index(kind)+8
        changed[pos:pos+8]=b'abcdefgh'
    assert canonical_init(data)==canonical_init(bytes(changed))
    assert b'iso6' in canonical_init(data)[:32]


def test_separate_recordings_share_init_and_keep_absolute_decode_clock(fragments, tmp_path):
    p,data=fragments;root=tmp_path/'ring';root.mkdir();st=p.stat();start=time.time()-20
    a=Source(p,(st.st_dev,st.st_ino),start,root,'camera-one',start)
    first=a.read(time.time());a.close()
    second_file=tmp_path/'second.mp4';second_file.write_bytes(data);st=second_file.stat()
    b=Source(second_file,(st.st_dev,st.st_ino),start+8,root,'camera-one',start)
    second=b.read(time.time());b.close()
    assert first[0]['init']==second[0]['init']
    assert {r['name'] for r in first}.isdisjoint(r['name'] for r in second)
    payload=(root/first[0]['init']).read_bytes()+b''.join((root/r['name']).read_bytes() for r in first+second)
    result=subprocess.run(['ffprobe','-v','error','-select_streams','v','-show_entries','packet=pts_time','-of','json','-i','pipe:0'],input=payload,capture_output=True,check=True)
    pts=[float(p['pts_time']) for p in json.loads(result.stdout)['packets']]
    assert all(x<y for x,y in zip(pts,pts[1:]))
    assert pts[-1]>13


def test_one_hls_reader_consumes_both_recordings(fragments, tmp_path):
    p,data=fragments;root=tmp_path/'ring';root.mkdir();st=p.stat();start=time.time()-20
    source=Source(p,(st.st_dev,st.st_ino),start,root,'camera-one',start)
    rows=source.read(time.time());source.close()
    second=tmp_path/'next.mp4';second.write_bytes(data);st=second.stat()
    source=Source(second,(st.st_dev,st.st_ino),start+8,root,'camera-one',start)
    rows+=source.read(time.time());source.close()
    value=dict(epoch='a'*24,updated=time.time(),cameras={'e330':dict(sequence=0,segments=rows)})
    atomic(root/'index.json',json.dumps(value).encode())
    manifest=Live(root).manifest('e330','a'*24).replace('/api/live/e330/assets/',str(root)+'/')+'#EXT-X-ENDLIST\n'
    (root/'test.m3u8').write_text(manifest)
    result=subprocess.run(['ffprobe','-v','error','-allowed_extensions','ALL','-select_streams','v','-show_entries','packet=pts_time','-of','json',str(root/'test.m3u8')],capture_output=True,check=True,timeout=20)
    pts=[float(p['pts_time']) for p in json.loads(result.stdout)['packets']]
    assert len(pts)==240
    assert pts[-1]-pts[0]>13


def test_restart_with_new_clock_origin_cannot_overwrite_published_segment(fragments,tmp_path):
    p,_=fragments;root=tmp_path/'ring';root.mkdir();st=p.stat();start=time.time()-8
    one=Source(p,(st.st_dev,st.st_ino),start,root,'camera-one',start-100)
    before=one.read(time.time());one.close()
    two=Source(p,(st.st_dev,st.st_ino),start,root,'camera-one',start)
    after=two.read(time.time());two.close()
    assert before[0]['init']==after[0]['init']
    assert before[0]['name']!=after[0]['name']


def test_preview_target_avoids_gaps_and_requires_shared_camera_coverage(tmp_path):
    now = time.time(); data = make_index(tmp_path, now); live = Live(tmp_path)
    rows = data['cameras']['e330']['segments']
    for i, row in enumerate(rows):
        row.update(start=now-20+i*9, end=now-18+i*9)
    atomic(tmp_path / 'index.json', json.dumps(data).encode())
    snap = live.snapshot(['e330'])
    assert snap['target'] == now - 9.05  # Seven-second reserve falls in a gap.
    assert len(snap['ranges']) == 3
    data['cameras']['other'] = dict(sequence=1, segments=[dict(rows[0],start=now+10,end=now+12)])
    atomic(tmp_path / 'index.json', json.dumps(data).encode())
    assert live.snapshot(['e330','other']) is None
