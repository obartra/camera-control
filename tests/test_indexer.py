import pytest
from camera_control.db import connect
from camera_control.indexer import run_index
from camera_control.storage import StoreUnavailable

NOW = 1796324400


def rows(settings):
    with connect(settings) as c:
        return [
            dict(r) for r in c.execute("SELECT * FROM recordings ORDER BY object_key")
        ]


def test_idempotence_and_external_deletion(settings, archive):
    store, add = archive
    obj = add()
    run_index(settings, store, NOW)
    first = rows(settings)
    run_index(settings, store, NOW + 60)
    assert (
        len(rows(settings)) == 1
        and rows(settings)[0]["id"] == first[0]["id"]
        and first[0]["status"] == "ready"
    )
    store.path(obj.key).unlink()
    run_index(settings, store, NOW + 120)
    assert rows(settings)[0]["status"] == "missing"


def test_incomplete_retry_corrupt_and_ignored(settings, archive):
    store, add = archive
    add(uploaded=NOW - 10)
    add("camera/e330/invalid_00_20261203090000.mp4", payload=b"invalid")
    add("camera/e330/file.mp4.part", payload=b"partial")
    run_index(settings, store, NOW)
    assert sorted(r["status"] for r in rows(settings)) == ["corrupt", "incomplete"]
    run_index(settings, store, NOW + 60)
    assert sorted(r["status"] for r in rows(settings)) == ["corrupt", "ready"]


def test_resume_failed_scan_does_not_hide_existing_clips(settings, archive):
    store, add = archive
    a = add("camera/e330/A_00_20261203100000.mp4")
    b = add("camera/e330/B_00_20261203100008.mp4")
    failing = [True]

    def page(prefix, cursor=None, limit=100):
        if "entry" in prefix:
            return [], None
        if not cursor:
            return [a], "second"
        if failing[0]:
            raise StoreUnavailable()
        return [b], None

    store.page = page
    run_index(settings, store, NOW)
    assert len(rows(settings)) == 1
    with connect(settings) as c:
        assert (
            c.execute("SELECT cursor FROM scans WHERE camera_id='e330'").fetchone()[0]
            == "second"
        )
    failing[0] = False
    run_index(settings, store, NOW + 60)
    assert [r["status"] for r in rows(settings)] == ["ready", "ready"]


def test_unknown_timestamp_is_not_invented(settings, archive):
    store, add = archive
    add("camera/e330/no-date.mp4")
    run_index(settings, store, NOW)
    assert (
        rows(settings)[0]["status"] == "timestamp_unknown"
        and rows(settings)[0]["start"] is None
    )


def test_scope_and_symlink(settings, archive, tmp_path):
    store, add = archive
    for key in (
        "photos/private.mp4",
        "camera/other/private.mp4",
        "camera/e330/../../secret",
    ):
        with pytest.raises(ValueError):
            store.head(key)
    external = tmp_path / "secret"
    external.write_bytes(b"secret")
    link = store.path("camera/e330/link.mp4")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(external)
    with pytest.raises(ValueError):
        store.head("camera/e330/link.mp4")


def test_parser_upgrade_revisits_unchanged_rejected_metadata(settings, archive):
    store, add = archive
    add()
    run_index(settings, store, NOW)
    with connect(settings) as con:
        con.execute("UPDATE recordings SET status='corrupt', duration=NULL")
        con.execute(
            "UPDATE state SET value='1:America/New_York' WHERE key='probe:e330'"
        )
    run_index(settings, store, NOW + 60)
    assert rows(settings)[0]["status"] == "ready"
    assert rows(settings)[0]["duration"] == 8


def test_upgrade_restarts_partial_scan_before_marking_parser_current(settings, archive):
    store, add = archive
    add()
    run_index(settings, store, NOW)
    with connect(settings) as con:
        con.execute("UPDATE recordings SET status='corrupt', duration=NULL")
        con.execute("UPDATE scans SET cursor='old-page' WHERE camera_id='e330'")
        con.execute(
            "UPDATE state SET value='old' WHERE key IN ('probe:e330','scan-probe:e330')"
        )
    original = store.page

    def page(prefix, cursor=None, limit=100):
        assert cursor is None, "Parser upgrades must restart at the first page"
        return original(prefix, cursor, limit)

    store.page = page
    run_index(settings, store, NOW + 60)
    assert rows(settings)[0]["status"] == "ready"
