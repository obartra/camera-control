import pytest
from camera_control.db import initialize, connect
from camera_control.events import ingest
from camera_control.review import listing, mark


def test_individual_triggers_account_isolation_and_read_receipts(settings, archive):
    from camera_control.indexer import run_index
    store, add = archive
    add(duration=80)
    run_index(settings, store, 1796324400)
    start = 1796310000
    event = ingest(settings, 'e330', 'first', start+2, now=start+100)
    assert ingest(settings, 'e330', 'second', start+20, now=start+100) == event
    ingest(settings, 'entry', 'missing', start+25, now=start+100)
    report = listing(settings, 'alice', now=start+100)
    assert report['new_count'] == 3
    assert [i['state'] for i in report['items']] == ['available','available','unavailable']
    assert report['items'][0]['start'] == start+1.5
    assert report['items'][0]['end'] == start+4.5
    assert listing(settings, 'alice', now=start+100)['new_count'] == 3  # Listing doesn't mark anything.
    for _ in range(2):
        mark(settings,'alice',{'camera':'e330','signal_id':'first'},now=start+100)
    assert listing(settings,'alice',now=start+100)['new_count'] == 2
    assert listing(settings,'bob',now=start+100,summary=True)['new_count'] == 3
    all_items = listing(settings,'alice',scope='all',now=start+100)['items']
    assert [i['reviewed'] for i in all_items] == [True,False,False]
    with connect(settings) as con:
        assert con.execute('SELECT COUNT(*) FROM motion_reviews').fetchone()[0] == 1
    assert listing(settings,'alice',now=start+8*86400)['items'] == []
    with pytest.raises(ValueError,match='expired'):
        mark(settings,'alice',{'camera':'e330','signal_id':'first'},now=start+8*86400)


def test_pagination_keeps_unseen_ties_after_marking_first_page(settings):
    initialize(settings)
    for i in range(105):
        ingest(settings,'e330',str(i),1000,now=1100)
    page = listing(settings,'alice',now=1100)
    assert len(page['items']) == 100 and page['next_cursor']
    for item in page['items']:
        mark(settings,'alice',{'camera':item['camera'],'signal_id':item['signal_id']},now=1100)
    tail = listing(settings,'alice',cursor=page['next_cursor'],now=1100)
    assert len(tail['items']) == 5 and tail['next_cursor'] is None
    assert tail['new_count'] == 5
    assert not {i['signal_id'] for i in page['items']} & {i['signal_id'] for i in tail['items']}
    for cursor in ['nan:1','1:-1','bad','1:2:3']:
        with pytest.raises(ValueError):
            listing(settings,'alice',cursor=cursor,now=1100)


def test_review_api_requires_auth_origin_and_valid_signal(settings, archive, monkeypatch):
    from camera_control.web import create_app
    from camera_control import auth
    app = create_app(settings, archive[0])
    client = app.test_client()
    try:
        assert client.get('/api/review',base_url=settings.origin).status_code == 401
        auth.set_password(settings,'viewer','correct-demo-password')
        client.post('/api/auth/login',base_url=settings.origin,headers={'Origin':settings.origin},json={'username':'viewer','password':'correct-demo-password'})
        assert client.get('/api/review?summary=1',base_url=settings.origin).json['new_count'] == 0
        assert client.post('/api/review',base_url=settings.origin,json={}).status_code == 403
        for body in [[],{}, {'camera':'unknown','signal_id':'id'}, {'camera':'e330','signal_id':'nonexistent'}]:
            assert client.post('/api/review',base_url=settings.origin,headers={'Origin':settings.origin},json=body).status_code == 400
    finally:
        app.extensions['playback'].close()


def test_quick_playback_window_is_bounded(settings, archive, monkeypatch):
    from camera_control.playback import Playback
    monkeypatch.setattr('camera_control.playback.shutil.which',lambda name:'/ffmpeg')
    manager = Playback(settings,archive[0])
    try:
        for seconds in [True,0,2,121,3.0,'3',None]:
            with pytest.raises(ValueError):
                manager.create(['e330'],1000,seconds=seconds)
        short = manager.create(['e330'],1000,seconds=3)
        assert short['end']-short['start'] == 3
    finally:
        manager.close()
