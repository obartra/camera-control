import importlib.util
from pathlib import Path
from camera_control.web import create_app
from camera_control.health import state_get, state_set, status

spec = importlib.util.spec_from_file_location("external_monitor", Path(__file__).parents[1]/"scripts/external_monitor.py")
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


def test_monitor_credential_is_scoped_and_status_private(settings, archive):
    settings.monitor_token = "a" * 43
    settings.origin = 'http://localhost'
    app = create_app(settings, archive[0]); client = app.test_client()
    assert client.get('/monitor/health').status_code == 404
    headers = {'Authorization': 'Bearer '+settings.monitor_token}
    assert client.get('/api/status', headers=headers).status_code == 401
    r = client.get('/monitor/health', headers=headers)
    assert r.json == {'ok': True, 'background_ok': False}
    assert 'no-store' in r.headers['Cache-Control']
    assert state_get(settings, 'external_monitor_seen')
    assert client.get('/api/health/subscription').status_code == 401


def test_independent_monitor_retries_and_notifies_only_transitions():
    assert monitor.check('https://example.invalid','token',lambda *a,**k: b'{"ok":true,"background_ok":true}')
    assert not monitor.check('https://example.invalid','token',lambda *a,**k: b'{"ok":true}')
    assert not monitor.check('https://example.invalid','token',lambda *a,**k: b'not-json')
    message,state=monitor.transition(True,None,1000)
    assert message is None
    message,state=monitor.transition(False,state,1100)
    assert message is None
    message,brief=monitor.transition(True,state,1200)
    assert message is None  # No phantom recovery.
    message,state=monitor.transition(False,state,1699)
    assert message is None
    message,state=monitor.transition(False,state,1700)
    assert message and state['alerted'] is True
    assert monitor.transition(False,state,1800)[0] is None
    message,state=monitor.transition(True,state,1900)
    assert 'recovered' in message and state['alerted'] is False
    assert monitor.transition(True,state,2000)[0] is None
    # Old cached outage state still produces one recovery after migration.
    assert monitor.transition(True,{'healthy':False},2000)[0]
    assert monitor.transition(False,None,2000)[0] is None


def test_stopped_external_checker_becomes_visible(settings, archive):
    settings.monitor_token='a'*43
    assert 'external-monitor' in {i['id'] for i in status(settings,10000)['issues']}
    state_set(settings,'external_monitor_seen',9990)
    assert 'external-monitor' not in {i['id'] for i in status(settings,10000)['issues']}
    assert 'external-monitor' in {i['id'] for i in status(settings,14000)['issues']}
