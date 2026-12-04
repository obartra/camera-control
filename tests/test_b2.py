from datetime import datetime, timezone
from io import BytesIO
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from camera_control.storage import (
    B2Store,
    MissingObject,
    ObjectChanged,
    StoreUnavailable,
)


def test_scoped_b2_listing_and_conditional_range(settings, monkeypatch):
    monkeypatch.setenv("B2_ACCESS_KEY_ID", "test-key")
    monkeypatch.setenv("B2_SECRET_ACCESS_KEY", "test-secret")
    settings.backend = "b2"
    settings.bucket = "reolink-video-test"
    settings.endpoint = "https://s3.us-east-005.backblazeb2.com"
    settings.validate()
    store = B2Store(settings)
    key = "camera/e330/Room_00_20261203100000.mp4"
    stamp = datetime(2026, 12, 3, tzinfo=timezone.utc)
    with Stubber(store.client) as stub:
        stub.add_response(
            "list_objects_v2",
            {
                "Contents": [
                    {"Key": key, "Size": 100, "ETag": '"abc"', "LastModified": stamp}
                ],
                "NextContinuationToken": "next",
            },
            {"Bucket": settings.bucket, "Prefix": "camera/e330/", "MaxKeys": 100},
        )
        objects, cursor = store.page("camera/e330/")
        assert objects[0].etag == '"abc"' and cursor == "next"
        stub.add_response(
            "get_object",
            {"Body": StreamingBody(BytesIO(b"12345"), 5)},
            {
                "Bucket": settings.bucket,
                "Key": key,
                "Range": "bytes=10-14",
                "IfMatch": '"abc"',
            },
        )
        stream = store.read(key, 10, 14, '"abc"')
        assert stream.read() == b"12345"
        stream.close()
        for code, exception in [
            ("NoSuchKey", MissingObject),
            ("PreconditionFailed", ObjectChanged),
            ("AccessDenied", StoreUnavailable),
        ]:
            stub.add_client_error(
                "head_object",
                service_error_code=code,
                service_message="secret-url-must-not-leak",
                expected_params={"Bucket": settings.bucket, "Key": key},
            )
            with pytest.raises(exception) as caught:
                store.head(key)
            assert "secret-url" not in str(caught.value)
        stub.assert_no_pending_responses()
    with pytest.raises(ValueError):
        store.head("photos/not-camera.mp4")
