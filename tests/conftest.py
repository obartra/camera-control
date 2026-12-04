import os, struct
import pytest
from camera_control.config import Settings
from camera_control.db import initialize
from camera_control.storage import LocalStore


def box(kind, payload):
    return struct.pack(">I4s", len(payload) + 8, kind) + payload


def mp4(duration=8, tail=False):
    mvhd = box(
        b"mvhd",
        b"\0" * 12 + struct.pack(">II", 1000, int(duration * 1000)) + b"\0" * 12,
    )
    stsd = box(
        b"stsd", b"\0" * 4 + struct.pack(">I", 1) + struct.pack(">I4s", 8, b"avc1")
    )
    moov = box(
        b"moov", mvhd + box(b"trak", box(b"mdia", box(b"minf", box(b"stbl", stsd))))
    )
    ftyp = box(b"ftyp", b"isom0000")
    mdat = box(b"mdat", b"x" * 100)
    return ftyp + mdat + moov if tail else ftyp + moov + mdat


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path,
        cameras=[
            {
                "id": cid,
                "name": name,
                "prefix": f"camera/{cid}/",
                "timezone": "America/New_York",
                "mode": "continuous",
            }
            for cid, name in [("e330", "Living room"), ("entry", "Entry")]
        ],
    ).validate()


@pytest.fixture
def archive(settings):
    initialize(settings)
    store = LocalStore(settings)

    def add(
        name="camera/e330/Room_00_20261203100000.mp4",
        duration=8,
        payload=None,
        uploaded=1796310010,
    ):
        path = store.path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload if payload is not None else mp4(duration))
        os.utime(path, (uploaded, uploaded))
        return store.head(name)

    return store, add
