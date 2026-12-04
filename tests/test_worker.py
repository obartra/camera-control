import threading
from camera_control import cli


def test_health_runs_while_initial_index_is_blocked(monkeypatch):
    started, release, stop = threading.Event(), threading.Event(), threading.Event()
    checks = []

    def index(settings, store):
        started.set()
        assert release.wait(5)

    def health(settings, infrastructure=False):
        try:
            assert started.wait(5)
            assert not release.is_set()
            checks.append(infrastructure)
        finally:
            release.set()
            stop.set()
        return {}

    monkeypatch.setattr(cli, "run_index", index)
    monkeypatch.setattr(cli, "status", health)
    cli.run_worker(None, None, stop=stop)
    assert checks == [True]
