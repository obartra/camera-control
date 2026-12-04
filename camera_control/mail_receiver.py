"""TLS-only, single-identity motion receiver. No mailbox, forwarding or relay."""

import asyncio
from collections import OrderedDict, deque
from datetime import datetime
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
import hashlib
import hmac
import logging
import json
import os
from pathlib import Path
import re
import ssl
import time
from zoneinfo import ZoneInfo
from aiosmtpd.smtp import SMTP, AuthResult, LoginPassword
from .config import Settings
from .db import initialize
from .events import ingest
from .health import state_set

MAX_MESSAGE = 131072


class Limits:
    def __init__(self):
        self.buckets = OrderedDict()
        self.active = 0

    def allow(self, key, maximum, window, now=None):
        now = time.monotonic() if now is None else now
        bucket = self.buckets.setdefault(key, deque(maxlen=maximum))
        self.buckets.move_to_end(key)
        while bucket and now - bucket[0] >= window:
            bucket.popleft()
        if len(bucket) >= maximum:
            return False
        bucket.append(now)
        while len(self.buckets) > 1024:
            self.buckets.popitem(last=False)
        return True


def parse_alert(raw, address, zone, now=None):
    now = time.time() if now is None else now
    if len(raw) > MAX_MESSAGE:
        raise ValueError("message_too_large")
    message = BytesParser(policy=policy.default).parsebytes(raw)
    if message.defects or any(len(message.get_all(h, [])) != 1 for h in ("From", "To")):
        raise ValueError("invalid_headers")
    for header in ("From", "To"):
        addresses = [a.lower() for _, a in getaddresses(message.get_all(header, []))]
        if addresses != [address]:
            raise ValueError("address_not_allowed")
    if any(message.get_all(h) for h in ("Cc", "Bcc", "Resent-To", "Resent-From")):
        raise ValueError("address_not_allowed")
    for header in ("Reply-To", "Sender", "Return-Path"):
        if message.get_all(header) and [
            a.lower() for _, a in getaddresses(message.get_all(header))
        ] != [address]:
            raise ValueError("address_not_allowed")
    text = []
    parts = list(message.walk())
    if len(parts) > 8:
        raise ValueError("too_many_parts")
    for part in parts:
        if part.is_multipart():
            continue
        if (
            part.get_content_maintype() != "text"
            or part.get_content_disposition() == "attachment"
        ):
            raise ValueError("text_only")
        text.append(part.get_content())
    body = "\n".join(text)
    subject = str(message.get("Subject", ""))
    combined = subject + "\n" + body
    if re.search(r"\btest\b", combined, re.I):
        return None
    if not re.search(
        r"(?i)\b(motion|person|people|human|vehicle|pet|animal|visitor)\b", combined
    ):
        raise ValueError("unrecognized_alert")
    stamp = None
    explicit = re.search(
        r"(?i)(?:alarm\s+time|time)\s*:\s*(\d{4}[-/]\d{2}[-/]\d{2})\s+(\d{2}:\d{2}:\d{2})",
        body,
    )
    if explicit:
        naive = datetime.fromisoformat(
            explicit[1].replace("/", "-") + "T" + explicit[2]
        )
        tz = ZoneInfo(zone)
        choices = {naive.replace(tzinfo=tz, fold=f).timestamp() for f in (0, 1)}
        choices = {
            s
            for s in choices
            if datetime.fromtimestamp(s, tz).replace(tzinfo=None) == naive
        }
        if len(choices) == 1:
            stamp = choices.pop()
    if stamp is None:
        try:
            date = parsedate_to_datetime(str(message["Date"]))
            if date.tzinfo is not None:
                stamp = date.timestamp()
        except (ValueError, TypeError, OverflowError):
            pass
    if stamp is None or not now - 86400 <= stamp <= now + 30:
        raise ValueError("invalid_alert_time")
    # Content digest deduplicates SMTP retries without retaining email contents.
    return hashlib.sha256(raw).hexdigest(), stamp


class Receiver:
    def __init__(self, settings, cid, address, password, limits=None, deliver=None):
        self.settings, self.cid = settings, cid
        self.camera = next(c for c in settings.cameras if c["id"] == cid)
        self.address, self.password = address.lower(), password.encode()
        if (
            not re.fullmatch(r"[a-z0-9._+-]+@[a-z0-9.-]+\.[a-z]{2,}", self.address)
            or len(self.password) < 48
        ):
            raise ValueError(
                "A dedicated email and password of at least 48 characters are required"
            )
        self.limits = limits or Limits()
        self.deliver = deliver or self.record

    def record(self, alert):
        if alert:
            ingest(self.settings, self.cid, *alert)
        state_set(
            self.settings,
            "motion_mail_" + self.cid,
            {"received_at": time.time(), "kind": "motion" if alert else "test"},
        )

    def authenticate(self, server, session, envelope, mechanism, credentials):
        peer = str(session.peer[0])
        if not server.transport.get_extra_info("ssl_object") or not isinstance(
            credentials, LoginPassword
        ):
            return AuthResult(success=False, handled=False)
        valid = hmac.compare_digest(
            credentials.login.lower(), self.address.encode()
        ) & hmac.compare_digest(credentials.password, self.password)
        if not valid:
            if not self.limits.allow(("auth", peer), 5, 3600):
                server.transport.close()
            return AuthResult(success=False, handled=False)
        return AuthResult(success=True, auth_data=self.cid)

    async def handle_MAIL(self, server, session, envelope, address, options):
        if not session.authenticated:
            return "530 Authentication required"
        if address.lower() != self.address:
            return "553 Sender not allowed"
        envelope.mail_from = address
        envelope.mail_options.extend(options)
        return "250 OK"

    async def handle_RCPT(self, server, session, envelope, address, options):
        if not session.authenticated:
            return "530 Authentication required"
        if address.lower() != self.address or envelope.rcpt_tos:
            return "550 Recipient not allowed; relaying prohibited"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        if (
            not session.authenticated
            or envelope.mail_from.lower() != self.address
            or [a.lower() for a in envelope.rcpt_tos] != [self.address]
        ):
            return "550 Message not allowed"
        if not self.limits.allow(("messages", self.cid), 180, 3600):
            return "452 Message rate exceeded"
        try:
            alert = parse_alert(
                envelope.original_content, self.address, self.camera["timezone"]
            )
            self.deliver(alert)
        except ValueError:
            return (
                "550 Invalid alert; text-only messages with matching addresses required"
            )
        except Exception:
            return "451 Temporary processing failure"
        return "250 Accepted locally; no mail forwarded"


class LimitedSMTP(SMTP):
    def __init__(self, handler, **kwargs):
        self.gate = handler.limits
        self.counted = False
        super().__init__(handler, **kwargs)

    def connection_made(self, transport):
        super().connection_made(transport)
        peer = str(self.session.peer[0])
        if (
            not transport.get_extra_info("ssl_object")
            or self.gate.active >= 4
            or not self.gate.allow(("connections", peer), 12, 60)
            or not self.gate.allow(("global_connections",), 60, 60)
        ):
            transport.close()
            return
        self.gate.active += 1
        self.counted = True
        # A hard lifetime prevents slow clients from holding sockets forever.
        self.deadline = self.loop.call_later(30, transport.close)

    def connection_lost(self, error):
        if self.counted:
            self.gate.active -= 1
            self.deadline.cancel()
        super().connection_lost(error)


async def serve(settings, receiver, context, host, port):
    # aiosmtpd's auth_require_tls checks STARTTLS only; this listener exclusively
    # uses implicit TLS, independently checked again before AUTH and acceptance.
    factory = lambda: LimitedSMTP(
        receiver,
        hostname="camera-alert-receiver",
        data_size_limit=MAX_MESSAGE,
        timeout=15,
        auth_required=True,
        auth_require_tls=False,
        authenticator=receiver.authenticate,
        command_call_limit={"AUTH": 3, "MAIL": 2, "RCPT": 2, "DATA": 2, "*": 20},
    )
    loop = asyncio.get_running_loop()
    server = await loop.create_server(
        factory, host, port, ssl=context, ssl_handshake_timeout=5, backlog=8
    )

    async def heartbeat():
        path = Path(os.environ["MOTION_SPOOL"]).parent / "heartbeat.json"
        while True:
            pending = path.with_suffix(".tmp")
            pending.write_text(json.dumps({"checked_at": time.time()}))
            pending.replace(path)
            await asyncio.sleep(30)

    async with server, asyncio.TaskGroup() as tasks:
        tasks.create_task(heartbeat())
        tasks.create_task(server.serve_forever())


def main():
    # Protocol logs can contain AUTH payloads on third-party versions. Never emit
    # commands, message contents, addresses, tokens or passwords.
    logging.getLogger("mail.log").disabled = True
    import warnings

    warnings.filterwarnings(
        "ignore", message="Requiring AUTH while not requiring TLS.*"
    )
    os.umask(0o027)
    settings = Settings.from_env()
    cid = os.environ["SMTP_CAMERA_ID"]
    spool = Path(os.environ["MOTION_SPOOL"])
    spool.mkdir(exist_ok=True, parents=True, mode=0o750)

    def deliver(alert):
        now = time.time()
        files = list(spool.glob("*.json"))
        for path in files:
            if now - path.stat().st_mtime > 2 * 86400:
                path.unlink()
        if len(list(spool.glob("*.json"))) >= 5000:
            raise RuntimeError("Spool full")
        item = {
            "camera": cid,
            "received_at": now,
            "kind": "motion" if alert else "test",
        }
        if alert:
            item.update(id=alert[0], at=alert[1])
        name = f"{time.time_ns():020d}-{cid}"
        pending = spool / (name + ".tmp")
        pending.write_text(json.dumps(item))
        pending.replace(spool / (name + ".json"))

    receiver = Receiver(
        settings,
        cid,
        os.environ["SMTP_ALLOWED_EMAIL"],
        os.environ["SMTP_PASSWORD"],
        deliver=deliver,
    )
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers("ECDHE+AESGCM:ECDHE+CHACHA20")
    context.load_cert_chain(credentials / "tls-cert", credentials / "tls-key")
    asyncio.run(
        serve(
            settings,
            receiver,
            context,
            os.environ.get("SMTP_BIND", "0.0.0.0"),
            int(os.environ.get("SMTP_PORT", "465")),
        )
    )


if __name__ == "__main__":
    main()
