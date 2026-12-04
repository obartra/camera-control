from camera_control.db import initialize, connect
from camera_control.events import ingest
from camera_control.motion_notifications import notify_motion, recording_link
from camera_control.health import send


def configured(settings):
    initialize(settings)
    settings.origin = 'https://cameras.example.com'
    settings.ntfy_url = 'https://example.invalid/private-topic'
    return settings


def test_motion_retries_then_deduplicates_extensions_and_late_merges(settings):
    configured(settings)
    sent = []
    def sender(url, message, **kwargs):
        sent.append((message, kwargs['click']))
        return True
    ingest(settings, 'e330', 'first', 1000, now=1200)
    notify_motion(settings, sender=lambda *a, **k: False, now=1200)
    with connect(settings) as con:
        assert con.execute('SELECT count(*) FROM motion_notifications').fetchone()[0] == 0
    notify_motion(settings, sender=sender, now=1201)
    assert len(sent) == 1 and sent[0][1].endswith('/#camera=e330&at=995')
    notify_motion(settings, sender=sender, now=1202)
    ingest(settings, 'e330', 'later', 1040, now=1202)
    ingest(settings, 'e330', 'earlier', 970, now=1202)
    notify_motion(settings, sender=sender, now=1203)
    assert len(sent) == 1
    ingest(settings, 'e330', 'separate', 1140, now=1203)
    notify_motion(settings, sender=sender, now=1204)
    assert len(sent) == 2
    ingest(settings, 'e330', 'bridge', 1090, now=1204)
    notify_motion(settings, sender=sender, now=1205)
    assert len(sent) == 2
    ingest(settings, 'entry', 'other-camera', 1000, now=1205)
    notify_motion(settings, sender=sender, now=1206)
    assert len(sent) == 3 and 'camera=entry' in sent[-1][1]


def test_no_test_emails_historical_flood_or_disabled_notifications(settings):
    configured(settings)
    calls = []
    sender = lambda *a, **k: calls.append(a) or True
    notify_motion(settings, sender=sender, now=5000) # No motion rows from a transport test.
    ingest(settings, 'e330', 'old', 1000, now=5000)
    notify_motion(settings, sender=sender, now=5000)
    ingest(settings, 'e330', 'recent', 4990, now=5000)
    settings.ntfy_url = ''
    notify_motion(settings, sender=sender, now=5000)
    assert calls == []


def test_click_headers_and_secret_free_recording_link(settings, monkeypatch):
    configured(settings)
    seen = []
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
    class Opener:
        def open(self, request, timeout):
            seen.append(request)
            return Response()
    monkeypatch.setattr('camera_control.health.build_opener', lambda *a: Opener())
    link = recording_link(settings, 'e330', 1000)
    assert send(settings.ntfy_url, 'Motion detected.', click=link)
    assert seen[0].get_header('Click') == link
    assert seen[0].get_header('Title') == 'Camera Control'
    for invalid in ['javascript:alert(1)', 'https://user:password@example.com/', 'https://example.com/\r\nAuthorization: secret']:
        assert not send(settings.ntfy_url, 'Motion', click=invalid)
    assert len(seen) == 1
