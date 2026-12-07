"""Independent, metadata-only outage check. All destinations come from secrets."""
import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, token=None, message=None):
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.fragment:
        raise ValueError("Invalid monitor destination")
    headers = {"User-Agent": "CameraControl-Monitor/1"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if message:
        headers.update({"Content-Type": "text/plain", "Title": "Camera Control", "Priority": "high"})
    req = Request(url, data=message.encode() if message else None, headers=headers)
    with build_opener(NoRedirect()).open(req, timeout=15) as response:
        return response.read(4096)


def check(url, token, fetch=request):
    try:
        result = json.loads(fetch(url, token=token))
        return result.get("ok") is True and result.get("background_ok") is True
    except Exception:
        return False  # Never print a URL, credential, exception or response body.


def transition(healthy, previous, now=None):
    """Require two failed scheduled checks spanning ten minutes before alerting."""
    now = time.time() if now is None else now
    previous = previous if isinstance(previous, dict) else {}
    alerted = previous.get('alerted', previous.get('healthy') is False) is True
    state = {'healthy': healthy, 'alerted': alerted}
    if healthy:
        if alerted:
            state['alerted'] = False
            return "Camera archive connectivity and background processing have recovered.", state
        return None, state
    since = previous.get('failure_since', now)
    if not isinstance(since, (int,float)) or not 0 <= since <= now:
        since = now
    count = previous.get('failures', 0)
    count = count if type(count) is int and count >= 0 else 0
    state.update(failure_since=since, failures=min(count+1, 1000))
    if not alerted and state['failures'] >= 2 and now-since >= 600:
        state['alerted'] = True
        return "Camera archive is unreachable or background processing has stopped. Open the viewer to investigate.", state
    return None, state


def main():
    url, token, destination = (os.environ[k] for k in ("MONITOR_URL", "MONITOR_TOKEN", "NTFY_URL"))
    path = Path(".monitor-state/state.json")
    try:
        previous = json.loads(path.read_text())
    except (OSError, ValueError, AttributeError):
        previous = None
    healthy = check(url, token)
    if not healthy:
        time.sleep(20)
        healthy = check(url, token)
    message, state = transition(healthy, previous)
    try:
        if os.environ.get("SEND_TEST") == "true":
            request(destination, message="TEST: independent outage monitoring can send notifications without the camera server. Confirm receipt on your phone.")
        if message:
            request(destination, message=message)
    except Exception:
        raise SystemExit("Notification delivery was not accepted; state retained for retry.")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(state))
    print("Independent check completed; no private diagnostics logged.")


if __name__ == "__main__":
    main()
