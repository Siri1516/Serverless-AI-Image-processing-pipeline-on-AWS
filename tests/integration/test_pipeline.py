"""
Integration tests — require LocalStack running on localhost:4566.

Run with:
  docker-compose -f localstack/docker-compose.yml up -d
  # wait for health check to pass
  pytest tests/integration/ -v

Tests the full pipeline end-to-end: upload → S3 → SNS → SQS → all five processors → complete.
"""

from __future__ import annotations

import io
import json
import os
import sys
import time
import uuid

import pytest

# All tests in this module require LocalStack
pytestmark = pytest.mark.integration

LOCALSTACK_ENDPOINT = os.environ.get("LOCALSTACK_ENDPOINT", "http://localhost:4566")
AWS_KWARGS = {
    "endpoint_url": LOCALSTACK_ENDPOINT,
    "region_name": "us-east-1",
    "aws_access_key_id": "test",
    "aws_secret_access_key": "test",
}

try:
    import boto3
    from PIL import Image
    _DEPS_AVAILABLE = True
except ImportError:
    _DEPS_AVAILABLE = False


def _check_localstack() -> bool:
    try:
        import urllib.request
        urllib.request.urlopen(f"{LOCALSTACK_ENDPOINT}/_localstack/health", timeout=3)
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def localstack():
    if not _DEPS_AVAILABLE:
        pytest.skip("boto3 or Pillow not installed")
    if not _check_localstack():
        pytest.skip("LocalStack not running — start with: docker-compose -f localstack/docker-compose.yml up -d")
    return True


@pytest.fixture(scope="module")
def s3_client(localstack):
    import boto3
    return boto3.client("s3", **AWS_KWARGS)


@pytest.fixture(scope="module")
def dynamodb(localstack):
    import boto3
    return boto3.resource("dynamodb", **AWS_KWARGS)


@pytest.fixture(scope="module")
def ssm_client(localstack):
    import boto3
    return boto3.client("ssm", **AWS_KWARGS)


@pytest.fixture(scope="module")
def image_table(dynamodb):
    return dynamodb.Table("image-pipeline-local-image-metadata")


def make_test_jpeg_bytes(width: int = 400, height: int = 300) -> bytes:
    img = Image.new("RGB", (width, height), color=(100, 149, 237))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def upload_test_image(s3_client, image_id: str, image_data: bytes) -> str:
    """Upload a test image directly to the raw S3 bucket (bypasses API Gateway for integration tests)."""
    s3_key = f"images/{image_id}/original.jpg"
    s3_client.put_object(
        Bucket="image-pipeline-raw-local",
        Key=s3_key,
        Body=image_data,
        ContentType="image/jpeg",
    )
    return s3_key


def create_dynamo_record(image_table, image_id: str, s3_key: str) -> None:
    """Pre-create the DynamoDB record that upload_handler would normally create."""
    from datetime import datetime, timezone
    image_table.put_item(Item={
        "image_id": image_id,
        "version": "v1",
        "original_filename": f"integration_test_{image_id[:8]}.jpg",
        "s3_raw_key": s3_key,
        "status": "uploaded",
        "tagger_status": "pending",
        "moderator_status": "pending",
        "compressor_status": "pending",
        "metadata_status": "pending",
        "indexer_status": "pending",
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "api_key_id": "test-key",
    })


def poll_for_completion(image_table, image_id: str, timeout: int = 60) -> dict | None:
    """Poll DynamoDB until status is complete/failed/rejected or timeout."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        response = image_table.get_item(Key={"image_id": image_id, "version": "v1"})
        item = response.get("Item")
        if item and item.get("status") in ("complete", "failed", "rejected"):
            return item
        time.sleep(2)
    return None


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestFullPipeline:
    def test_upload_and_s3_key_format(self, s3_client):
        """Uploaded objects should land under images/{uuid}/original.jpg."""
        image_id = str(uuid.uuid4())
        s3_key = upload_test_image(s3_client, image_id, make_test_jpeg_bytes())
        assert s3_key == f"images/{image_id}/original.jpg"

        # Verify object exists
        head = s3_client.head_object(Bucket="image-pipeline-raw-local", Key=s3_key)
        assert head["ContentLength"] > 0

    def test_dynamodb_record_created(self, s3_client, image_table):
        """Pre-created DynamoDB record should be readable."""
        image_id = str(uuid.uuid4())
        s3_key = upload_test_image(s3_client, image_id, make_test_jpeg_bytes())
        create_dynamo_record(image_table, image_id, s3_key)

        response = image_table.get_item(Key={"image_id": image_id, "version": "v1"})
        item = response.get("Item")
        assert item is not None
        assert item["status"] == "uploaded"
        assert item["tagger_status"] == "pending"

    @pytest.mark.slow
    def test_full_pipeline_completes(self, s3_client, image_table):
        """
        Full integration test: upload → S3 trigger → 5 processor Lambdas → complete.
        Requires all Lambda functions deployed to LocalStack and SQS event source mappings active.
        """
        image_id = str(uuid.uuid4())
        image_data = make_test_jpeg_bytes(800, 600)
        s3_key = upload_test_image(s3_client, image_id, image_data)
        create_dynamo_record(image_table, image_id, s3_key)

        # Upload triggers S3 → SNS → SQS → Lambda processors
        final = poll_for_completion(image_table, image_id, timeout=90)

        assert final is not None, (
            f"Pipeline did not complete within 90s for image_id={image_id}. "
            "Check LocalStack Lambda logs with: docker logs image-pipeline-localstack"
        )
        assert final["status"] in ("complete", "rejected"), f"Unexpected status: {final['status']}"

        if final["status"] == "complete":
            # Verify all processor statuses
            assert final["tagger_status"] in ("complete", "failed")
            assert final["moderator_status"] in ("complete", "failed")
            assert final["compressor_status"] in ("complete", "failed", "skipped")
            assert final["metadata_status"] in ("complete", "failed")
            assert final["indexer_status"] in ("complete", "skipped")

    @pytest.mark.slow
    def test_processed_image_in_s3(self, s3_client, image_table):
        """After completion, compressed variants should exist in the processed bucket."""
        image_id = str(uuid.uuid4())
        s3_key = upload_test_image(s3_client, image_id, make_test_jpeg_bytes(1200, 900))
        create_dynamo_record(image_table, image_id, s3_key)

        final = poll_for_completion(image_table, image_id, timeout=90)
        if final is None or final["status"] != "complete":
            pytest.skip("Pipeline did not complete — check Lambda deployment")

        # Verify compressed variants exist
        for size in ("thumbnail", "medium", "large"):
            processed_key = f"images/{image_id}/{size}.jpg"
            try:
                head = s3_client.head_object(
                    Bucket="image-pipeline-processed-local",
                    Key=processed_key,
                )
                assert head["ContentLength"] > 0, f"{size}.jpg is empty"
            except s3_client.exceptions.ClientError:
                pytest.fail(f"Missing processed variant: {processed_key}")

    @pytest.mark.slow
    def test_tags_stored_in_dynamodb(self, s3_client, image_table):
        """Rekognition tags should be stored in the DynamoDB record."""
        image_id = str(uuid.uuid4())
        s3_key = upload_test_image(s3_client, image_id, make_test_jpeg_bytes())
        create_dynamo_record(image_table, image_id, s3_key)

        final = poll_for_completion(image_table, image_id, timeout=90)
        if final is None or final["status"] != "complete":
            pytest.skip("Pipeline did not complete")

        # In LocalStack, Rekognition may return mock labels — just verify structure
        if "tags" in final:
            for tag in final.get("tags", []):
                assert "label" in tag
                assert "confidence" in tag
                assert isinstance(tag["confidence"], (int, float))

    def test_api_key_in_ssm(self, ssm_client):
        """SSM parameter should contain the demo API keys."""
        response = ssm_client.get_parameter(
            Name="/image-pipeline/api-keys",
            WithDecryption=True,
        )
        keys = json.loads(response["Parameter"]["Value"])
        assert "key1" in keys
        assert keys["key1"] == "demo-key-1"
