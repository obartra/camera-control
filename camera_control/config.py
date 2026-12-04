import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo


@dataclass
class Settings:
    data_dir: Path = Path("var")
    backend: str = "local"
    origin: str = "http://127.0.0.1:8091"
    bucket: str = ""
    endpoint: str = ""
    region: str = "us-east-005"
    prefix: str = "camera/"
    cameras: list = field(default_factory=list)
    retention_report: str = ""
    limit_bytes: int = 100_000_000_000
    ntfy_url: str = ""
    heartbeat_url: str = ""
    monitor_token: str = field(default="", repr=False)
    certificate_path: str = ""
    ftp_host: str = ""
    ftp_port: int = 21
    session_hours: int = 24
    scan_pages: int = 4
    probe_bytes: int = 262144
    auth_mode: str = "password"
    google_client_id: str = ""
    google_client_secret: str = field(default="", repr=False)
    google_allowed_emails: tuple = ()

    @property
    def demo(self):
        return self.backend == "local"

    @property
    def db_path(self):
        return self.data_dir / "archive.sqlite3"

    @property
    def secure(self):
        return self.origin.startswith("https://")

    def validate(self):
        self.data_dir = Path(self.data_dir)
        if self.backend not in {"local", "b2"} or self.prefix != "camera/":
            raise ValueError("Use local or b2 storage under camera/ only")
        origin = urlparse(self.origin)
        if (
            origin.scheme not in {"https", "http"}
            or not origin.hostname
            or origin.path not in {"", "/"}
            or origin.query
            or origin.fragment
            or origin.username
        ):
            raise ValueError(
                "APP_ORIGIN must be an origin without a path or credentials"
            )
        if not self.secure and origin.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("HTTP is allowed only on loopback")
        self.origin = self.origin.rstrip("/")
        if self.backend == "b2":
            endpoint = urlparse(self.endpoint)
            if (
                not self.bucket.startswith("reolink-video-")
                or endpoint.scheme != "https"
                or not re.fullmatch(
                    r"s3\.[a-z0-9-]+\.backblazeb2\.com", endpoint.hostname or ""
                )
                or endpoint.path not in {"", "/"}
                or endpoint.username
                or endpoint.query
            ):
                raise ValueError(
                    "Expected camera-only bucket and Backblaze HTTPS endpoint"
                )
        if not 1 <= self.scan_pages <= 20 or not 1 <= self.session_hours <= 168:
            raise ValueError("Invalid resource limits")
        if self.auth_mode not in {"password", "google"}:
            raise ValueError("AUTH_MODE must be password or google")
        if self.monitor_token and not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", self.monitor_token):
            raise ValueError("MONITOR_TOKEN requires at least 256 bits of random URL-safe text")
        if self.auth_mode == "google" and (
            not self.google_client_id
            or not self.google_client_secret
            or not self.google_allowed_emails
        ):
            raise ValueError(
                "Google sign-in requires client ID, secret and an explicit email allowlist"
            )
        self.google_allowed_emails = tuple(
            e.strip().lower() for e in self.google_allowed_emails
        )
        if any(
            not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e)
            for e in self.google_allowed_emails
        ):
            raise ValueError("Invalid Google email allowlist")
        seen = set()
        for c in self.cameras:
            cid = c["id"]
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", cid) or cid in seen:
                raise ValueError("Camera IDs must be unique lowercase identifiers")
            seen.add(cid)
            if c["prefix"] != f"camera/{cid}/":
                raise ValueError("Each camera requires its own prefix")
            ZoneInfo(c["timezone"])
            if c.get("mode", "continuous") not in {"continuous", "motion"}:
                raise ValueError("Invalid recording mode")
            if c.get("motion_source", "none") not in {"none", "email", "webhook"}:
                raise ValueError("Invalid motion source")
        if not self.cameras:
            raise ValueError("Configure at least one camera")
        return self

    @classmethod
    def from_env(cls):
        registry = Path(os.environ.get("CAMERAS_FILE", "config/cameras.example.json"))
        return cls(
            auth_mode=os.environ.get("AUTH_MODE", "password"),
            google_client_id=os.environ.get("GOOGLE_CLIENT_ID", ""),
            google_client_secret=os.environ.get("GOOGLE_CLIENT_SECRET", ""),
            google_allowed_emails=tuple(
                filter(None, os.environ.get("GOOGLE_ALLOWED_EMAILS", "").split(","))
            ),
            data_dir=Path(os.environ.get("DATA_DIR", "var")),
            backend=os.environ.get("STORAGE_BACKEND", "local"),
            origin=os.environ.get("APP_ORIGIN", "http://127.0.0.1:8091"),
            bucket=os.environ.get("B2_BUCKET", ""),
            endpoint=os.environ.get("B2_ENDPOINT", ""),
            region=os.environ.get("B2_REGION", "us-east-005"),
            cameras=json.loads(registry.read_text()),
            retention_report=os.environ.get("RETENTION_REPORT", ""),
            ntfy_url=os.environ.get("NTFY_URL", ""),
            heartbeat_url=os.environ.get("HEARTBEAT_URL", ""),
            monitor_token=os.environ.get("MONITOR_TOKEN", ""),
            certificate_path=os.environ.get("CERTIFICATE_PATH", ""),
            ftp_host=os.environ.get("FTP_HOST", ""),
            ftp_port=int(os.environ.get("FTP_PORT", "21")),
        ).validate()
