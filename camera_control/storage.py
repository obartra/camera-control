"""Only list, head and read operations. This module cannot delete or upload objects."""

import io
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


class MissingObject(Exception):
    pass


class StoreUnavailable(Exception):
    pass


class ObjectChanged(Exception):
    pass


@dataclass
class Object:
    key: str
    size: int
    etag: str
    uploaded: float


class ScopedStore:
    def __init__(self, settings):
        self.settings = settings
        self.prefixes = tuple(c["prefix"] for c in settings.cameras)

    def check(self, key):
        if (
            not key.startswith(self.prefixes)
            or ".." in PurePosixPath(key).parts
            or "\\" in key
        ):
            raise ValueError("Object outside configured camera scope")


class LocalStore(ScopedStore):
    def __init__(self, settings):
        super().__init__(settings)
        self.root = (settings.data_dir / "objects").resolve()

    def path(self, key):
        self.check(key)
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Object outside local store")
        return path

    def head(self, key):
        try:
            st = self.path(key).stat()
            return Object(
                key, st.st_size, f'"{st.st_size:x}-{st.st_mtime_ns:x}"', st.st_mtime
            )
        except FileNotFoundError:
            raise MissingObject() from None

    def page(self, prefix, cursor=None, limit=100):
        self.check(prefix)
        base = self.path(prefix)
        keys = sorted(
            p.relative_to(self.root).as_posix() for p in base.rglob("*") if p.is_file()
        )
        keys = [k for k in keys if not cursor or k > cursor]
        chosen = keys[:limit]
        return [self.head(k) for k in chosen], chosen[-1] if len(keys) > limit else None

    def read(self, key, start, end, etag=None):
        obj = self.head(key)
        if etag and obj.etag != etag:
            raise ObjectChanged()
        f = self.path(key).open("rb")
        f.seek(start)
        return LimitedReader(f, end - start + 1)


class LimitedReader:
    def __init__(self, stream, remaining):
        self.stream, self.remaining = stream, remaining

    def read(self, size=-1):
        size = min(self.remaining, 65536 if size < 0 else size)
        data = self.stream.read(size)
        self.remaining -= len(data)
        return data

    def close(self):
        self.stream.close()


class B2Store(ScopedStore):
    def __init__(self, settings):
        super().__init__(settings)
        import boto3
        from botocore.config import Config

        # Explicit credentials prevent accidental use of unrelated machine roles.
        key = os.environ.get("B2_ACCESS_KEY_ID")
        secret = os.environ.get("B2_SECRET_ACCESS_KEY")
        if not key or not secret:
            raise ValueError("Provide a bucket/prefix-restricted read-only B2 key")
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.endpoint,
            region_name=settings.region,
            aws_access_key_id=key,
            aws_secret_access_key=secret,
            config=Config(
                connect_timeout=5,
                read_timeout=20,
                retries={"mode": "standard", "max_attempts": 2},
                max_pool_connections=8,
                request_checksum_calculation="when_required",
            ),
        )

    def call(self, method, **kwargs):
        try:
            return getattr(self.client, method)(Bucket=self.settings.bucket, **kwargs)
        except Exception as exc:
            response = getattr(exc, "response", {})
            code = response.get("Error", {}).get("Code", "")
            if code in {"NoSuchKey", "NoSuchVersion", "404"}:
                raise MissingObject() from None
            if code in {"PreconditionFailed", "412"}:
                raise ObjectChanged() from None
            # Never expose SDK exceptions: they may contain signed URLs or account data.
            raise StoreUnavailable() from None

    def head(self, key):
        self.check(key)
        o = self.call("head_object", Key=key)
        return Object(key, o["ContentLength"], o["ETag"], o["LastModified"].timestamp())

    def page(self, prefix, cursor=None, limit=100):
        self.check(prefix)
        kwargs = {"Prefix": prefix, "MaxKeys": limit}
        if cursor:
            kwargs["ContinuationToken"] = cursor
        r = self.call("list_objects_v2", **kwargs)
        objects = []
        for o in r.get("Contents", []):
            self.check(o["Key"])
            objects.append(
                Object(o["Key"], o["Size"], o["ETag"], o["LastModified"].timestamp())
            )
        return objects, r.get("NextContinuationToken")

    def read(self, key, start, end, etag=None):
        self.check(key)
        kwargs = {"Key": key, "Range": f"bytes={start}-{end}"}
        if etag:
            kwargs["IfMatch"] = etag
        return self.call("get_object", **kwargs)["Body"]


def make_store(settings):
    return LocalStore(settings) if settings.demo else B2Store(settings)
