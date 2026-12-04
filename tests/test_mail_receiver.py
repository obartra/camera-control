import asyncio
from email.message import EmailMessage
from types import SimpleNamespace
import pytest
from camera_control.mail_receiver import Receiver, Limits, parse_alert, MAX_MESSAGE
from camera_control.db import initialize, connect
from aiosmtpd.smtp import LoginPassword

ADDRESS = "camera@alerts.example.com"
NOW = 1796310060


def email(
    subject="Motion alert",
    body="Alarm Event: Motion Detection\nAlarm Time: 2026-12-03 10:00:00",
):
    message = EmailMessage()
    message["From"] = ADDRESS
    message["To"] = ADDRESS
    message["Date"] = "Thu, 03 Dec 2026 15:00:00 +0000"
    message["Subject"] = subject
    message.set_content(body)
    return message


def test_parse_alert_uses_camera_time_and_deduplicates_test_messages():
    payload = email().as_bytes()
    first = parse_alert(payload, ADDRESS, "America/New_York", now=NOW)
    assert first[1] == 1796310000
    assert first == parse_alert(payload, ADDRESS, "America/New_York", now=NOW)
    assert (
        parse_alert(
            email("Email test", "Test email").as_bytes(), ADDRESS, "UTC", now=NOW
        )
        is None
    )


@pytest.mark.parametrize(
    "bad", ["sender", "recipient", "cc", "attachment", "time", "unrecognized", "size"]
)
def test_rejects_unexpected_addresses_attachments_times_and_sizes(bad):
    message = email()
    if bad == "sender":
        message.replace_header("From", "attacker@example.com")
    if bad == "recipient":
        message.replace_header("To", "elsewhere@example.com")
    if bad == "cc":
        message["Cc"] = "elsewhere@example.com"
    if bad == "attachment":
        message.add_attachment(b"private", maintype="image", subtype="jpeg")
    if bad == "time":
        message.set_content("Motion detected")
        message.replace_header("Date", "Thu, 03 Dec 2020 15:00:00 +0000")
    if bad == "unrecognized":
        message.replace_header("Subject", "Report")
        message.set_content("Scheduled report")
    payload = message.as_bytes() if bad != "size" else b"x" * (MAX_MESSAGE + 1)
    with pytest.raises(ValueError):
        parse_alert(payload, ADDRESS, "America/New_York", now=NOW)


def test_receiver_never_relays_and_requires_tls_and_password(settings):
    initialize(settings)
    receiver = Receiver(settings, "e330", ADDRESS, "x" * 64)
    transport = SimpleNamespace(get_extra_info=lambda key: object(), close=lambda: None)
    server = SimpleNamespace(transport=transport)
    session = SimpleNamespace(peer=("192.0.2.1", 1234), authenticated=False)
    envelope = SimpleNamespace(mail_from="", mail_options=[], rcpt_tos=[])
    assert not receiver.authenticate(
        server, session, envelope, "PLAIN", LoginPassword(ADDRESS.encode(), b"wrong")
    ).success
    assert receiver.authenticate(
        server, session, envelope, "PLAIN", LoginPassword(ADDRESS.encode(), b"x" * 64)
    ).success
    transport.get_extra_info = lambda key: None
    assert not receiver.authenticate(
        server, session, envelope, "PLAIN", LoginPassword(ADDRESS.encode(), b"x" * 64)
    ).success
    assert asyncio.run(
        receiver.handle_MAIL(server, session, envelope, ADDRESS, [])
    ).startswith("530")
    session.authenticated = True
    assert asyncio.run(
        receiver.handle_MAIL(server, session, envelope, "other@example.com", [])
    ).startswith("553")
    assert asyncio.run(
        receiver.handle_MAIL(server, session, envelope, ADDRESS, [])
    ).startswith("250")
    assert asyncio.run(
        receiver.handle_RCPT(server, session, envelope, "other@example.com", [])
    ).startswith("550")
    assert asyncio.run(
        receiver.handle_RCPT(server, session, envelope, ADDRESS, [])
    ).startswith("250")
    assert asyncio.run(
        receiver.handle_RCPT(server, session, envelope, ADDRESS, [])
    ).startswith("550")
    envelope.original_content = email("Email test", "Test email").as_bytes()
    assert asyncio.run(receiver.handle_DATA(server, session, envelope)).startswith(
        "250"
    )
    with connect(settings) as con:
        assert con.execute("SELECT COUNT(*) FROM motion_events").fetchone()[0] == 0


def test_rate_limits_expire_and_memory_is_bounded():
    gate = Limits()
    assert all(gate.allow("one", 5, 60, now=0) for _ in range(5))
    assert not gate.allow("one", 5, 60, now=59)
    assert gate.allow("one", 5, 60, now=60)
    for i in range(2000):
        gate.allow(i, 5, 60, now=60)
    assert len(gate.buckets) == 1024
