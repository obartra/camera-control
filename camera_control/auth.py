import hashlib
import secrets
import time
from werkzeug.security import check_password_hash, generate_password_hash
from .db import connect

COOKIE = "camera_session"
DUMMY = generate_password_hash("not-a-login-password", method="scrypt:32768:8:1")


def set_password(settings, username, password):
    if len(password) < 12 or len(password) > 256 or not username or len(username) > 80:
        raise ValueError("Use a username and a password of 12–256 characters")
    hashed = generate_password_hash(password, method="scrypt:32768:8:1")
    with connect(settings) as con:
        con.execute(
            "INSERT INTO users VALUES(?,?) ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash",
            (username, hashed),
        )
        con.execute("DELETE FROM sessions WHERE username=?", (username,))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def login(settings, username, password, address, now=None):
    now = now or time.time()
    with connect(settings) as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM login_attempts WHERE window_start<?", (now - 900,))
        row = con.execute(
            "SELECT count FROM login_attempts WHERE address=?", (address,)
        ).fetchone()
        total = con.execute(
            "SELECT COALESCE(SUM(count),0) FROM login_attempts"
        ).fetchone()[0]
        if (row and row[0] >= 10) or total >= 100:
            return None, "rate_limited"
        con.execute(
            "INSERT INTO login_attempts VALUES(?,1,?) ON CONFLICT(address) DO UPDATE SET count=count+1",
            (address, now),
        )
        user = con.execute(
            "SELECT password_hash FROM users WHERE username=?", (username,)
        ).fetchone()
    valid = check_password_hash(user[0] if user else DUMMY, password)
    if not user or not valid:
        return None, "invalid_credentials"
    return create_session(settings, username, now), None


def create_session(settings, username, now=None):
    now = now or time.time()
    token = secrets.token_urlsafe(32)
    with connect(settings) as con:
        con.execute("DELETE FROM sessions WHERE expires<=?", (now,))
        con.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (token_hash(token), username, now + settings.session_hours * 3600),
        )
    return token


def current_user(settings, token):
    if not token or len(token) > 128:
        return None
    with connect(settings) as con:
        row = con.execute(
            "SELECT username FROM sessions WHERE token_hash=? AND expires>?",
            (token_hash(token), time.time()),
        ).fetchone()
        user = row[0] if row else None
        if settings.auth_mode == "google":
            return (
                user
                if user
                and user.startswith("google:")
                and user[7:] in settings.google_allowed_emails
                else None
            )
        return user if user and not user.startswith("google:") else None


def logout(settings, token):
    with connect(settings) as con:
        con.execute(
            "DELETE FROM sessions WHERE token_hash=?", (token_hash(token or ""),)
        )
