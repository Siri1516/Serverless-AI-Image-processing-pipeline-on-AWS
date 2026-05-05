"""Shared pytest fixtures and helpers for unit and integration tests."""

import io
import json
import os
import sys

import pytest

# Make lambdas/shared importable in tests without installing it as a package
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambdas", "shared"))

# Set required environment variables before any Lambda handler is imported.
# Using setdefault so individual tests can override before import if needed.
os.environ.setdefault("RAW_BUCKET", "test-raw-bucket")
os.environ.setdefault("PROCESSED_BUCKET", "test-processed-bucket")
os.environ.setdefault("DYNAMODB_TABLE", "test-image-metadata")
os.environ.setdefault("SEARCH_INDEX_TABLE", "test-search-index")
os.environ.setdefault("SNS_TOPIC_ARN", "arn:aws:sns:us-east-1:000000000000:test-topic")
os.environ.setdefault("MODERATION_SNS_ARN", "arn:aws:sns:us-east-1:000000000000:test-mod")
os.environ.setdefault("CLOUDFRONT_DOMAIN", "dtest.cloudfront.net")
os.environ.setdefault("API_KEY_SSM_PARAMETER", "/test/api-keys")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
os.environ.setdefault("LOG_LEVEL", "WARNING")


# ---------------------------------------------------------------------------
# Plain helper functions (importable directly: from tests.conftest import ...)
# ---------------------------------------------------------------------------

def make_test_jpeg(width: int = 100, height: int = 100) -> bytes:
    """Create a minimal valid JPEG using Pillow."""
    from PIL import Image
    img = Image.new("RGB", (width, height), color=(100, 149, 237))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def make_sqs_event(image_id: str, s3_key: str, bucket: str = "test-raw-bucket") -> dict:
    """Build a mock SQS event wrapping an S3 ObjectCreated notification (RawMessageDelivery=true)."""
    s3_notification = json.dumps({
        "Records": [{
            "eventVersion": "2.1",
            "eventSource": "aws:s3",
            "awsRegion": "us-east-1",
            "eventName": "ObjectCreated:Put",
            "s3": {
                "bucket": {"name": bucket},
                "object": {"key": s3_key, "size": 12345},
            },
        }]
    })
    return {
        "Records": [{
            "messageId": "test-message-id",
            "receiptHandle": "test-receipt-handle",
            "body": s3_notification,
            "attributes": {},
            "messageAttributes": {},
            "md5OfBody": "test",
            "eventSource": "aws:sqs",
        }]
    }


# ---------------------------------------------------------------------------
# Pytest fixtures (injected automatically via parameter names)
# ---------------------------------------------------------------------------

@pytest.fixture
def test_jpeg_100():
    return make_test_jpeg(100, 100)


@pytest.fixture
def test_jpeg_800_600():
    return make_test_jpeg(800, 600)


@pytest.fixture
def sqs_event_factory():
    """Factory fixture: sqs_event_factory(image_id, s3_key) -> dict."""
    return make_sqs_event
