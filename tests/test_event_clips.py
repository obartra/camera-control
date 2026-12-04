import time
from camera_control.db import connect
from camera_control.exports import Exports
from camera_control.event_clips import EventClips
from camera_control.playback import Playback
from test_playback import real_archive


def test_automatic_clip_survives_export_restart_and_late_alert_invalidates(settings, real_archive, monkeypatch):
    # Shorten padding for the eight-second generated source fixtures.
    monkeypatch.setattr('camera_control.event_clips.PRE_ROLL',1)
    monkeypatch.setattr('camera_control.event_clips.QUIET_WINDOW',1)
    with connect(settings) as con:
        first=con.execute("SELECT MIN(start) FROM recordings WHERE camera_id='e330'").fetchone()[0]
        eid=con.execute("INSERT INTO motion_events(camera_id,first_at,last_at) VALUES(?,?,?)",('e330',first+6,first+10)).lastrowid
    player=Playback(settings,real_archive);manager=Exports(settings,player);saved=EventClips(settings,manager)
    saved.tick(now=first+120)
    assert saved.metadata(eid)['state']=='ready'
    with saved.open(eid) as stream:assert stream.read(8)
    Exports(settings,player)  # Normal disposable export cleanup must not remove the saved copy.
    restored=EventClips(settings,manager)
    with restored.open(eid) as stream:assert stream.read(8)
    with connect(settings) as con:con.execute('UPDATE motion_events SET last_at=last_at+1 WHERE id=?',(eid,))
    assert restored.open(eid) is None
    restored.prune(time.time()+8*86400)
    assert restored.metadata(eid)['state']=='expired'
    assert list(restored.root.glob('*.mp4'))==[]
    player.close()


def test_long_event_is_explicit_and_never_partially_saved(settings, archive):
    player=Playback(settings,archive[0]);manager=Exports(settings,player);saved=EventClips(settings,manager)
    with connect(settings) as con:
        eid=con.execute("INSERT INTO motion_events(camera_id,first_at,last_at) VALUES('e330',100,2000)").lastrowid
    saved.tick(now=2300)
    assert saved.metadata(eid)['state']=='too_long'
    assert saved.open(eid) is None
    player.close()


def test_saved_capacity_evicts_oldest_without_regeneration(settings, archive, monkeypatch):
    monkeypatch.setattr('camera_control.event_clips.MAX_SAVED_BYTES',3)
    player=Playback(settings,archive[0]);manager=Exports(settings,player);saved=EventClips(settings,manager)
    with connect(settings) as con:
        for n in (1,2):
            eid=con.execute("INSERT INTO motion_events(camera_id,first_at,last_at) VALUES('e330',?,?)",(n,n)).lastrowid
            name=f'{n:032x}.mp4';(saved.root/name).write_bytes(b'xx')
            con.execute("INSERT INTO event_clips(event_id,first_at,last_at,state,filename,bytes,created,expires) VALUES(?,?,?,'ready',?,2,?,99999)",(eid,n,n,name,n))
    saved.prune(100)
    assert saved.metadata(1)['state']=='expired'
    assert saved.metadata(2)['state']=='ready'
    assert sum(p.stat().st_size for p in saved.root.glob('*.mp4'))==2
    player.close()
