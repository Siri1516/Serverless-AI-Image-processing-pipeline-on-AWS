"""
upload_handler — API Gateway POST /images

1. Validates content type and filename
2. Creates DynamoDB record (status=uploaded)
3. Returns a presigned S3 PUT URL valid for 15 minutes
"""

from __future__ import annotations

import json
import logging
import os
import traceback
import uuid
from datetime import datetime, timezone

import boto3

import dynamodb_client as db
import s3_client as s3
from models import ImageRecord
from tracing import traced, add_annotation

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

ALLOWED_CONTENT_TYPES = {
    "image/jpeg": ["jpg", "jpeg"],
    "image/png": ["png"],
    "image/webp": ["webp"],
    "image/gif": ["gif"],
}
PRESIGNED_EXPIRY = 900  # 15 minutes


def handler(event: dict, context: object) -> dict:
    try:
        return _handle(event)
    except Exception as exc:
        logger.error("Unhandled exception in upload_handler: %s\n%s", exc, traceback.format_exc())
        return _error(500, "Internal server error")


def _handle(event: dict) -> dict:
    body_raw = event.get("body") or "{}"
    try:
        body = json.loads(body_raw)
    except json.JSONDecodeError:
        return _error(400, "Request body must be valid JSON")

    filename: str = (body.get("filename") or "").strip()
    content_type: str = (body.get("content_type") or "").strip().lower()
    metadata: dict = body.get("metadata") or {}

    # Validation
    if not filename:
        return _error(400, "filename is required")
    if content_type not in ALLOWED_CONTENT_TYPES:
        return _error(400, f"content_type must be one of: {', '.join(ALLOWED_CONTENT_TYPES)}")

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_CONTENT_TYPES[content_type]:
        return _error(400, f"Filename extension '{ext}' does not match content_type '{content_type}'")

    # Extract API key ID from authorizer context
    request_context = event.get("requestContext") or {}
    authorizer_context = request_context.get("authorizer") or {}
    api_key_id: str = authorizer_context.get("key_id", "unknown")

    image_id = str(uuid.uuid4())
    s3_key = f"images/{image_id}/original.{ext}"
    now = datetime.now(timezone.utc).isoformat()

    record = ImageRecord(
        image_id=image_id,
        version="v1",
        original_filename=filename,
        s3_raw_key=s3_key,
        api_key_id=api_key_id,
        status="uploaded",
        uploaded_at=now,
    )

    _write_record(record)
    upload_url = _generate_presigned_url(s3_key, content_type)

    add_annotation("image_id", image_id)
    logger.info("Created upload request image_id=%s filename=%s", image_id, filename)

    return {
        "statusCode": 200,
        "headers": _cors_headers(),
        "body": json.dumps({
            "image_id": image_id,
            "upload_url": upload_url,
            "expires_in": PRESIGNED_EXPIRY,
        }),
    }


@traced("dynamodb.put_image")
def _write_record(record: ImageRecord) -> None:
    db.put_image(record)


@traced("s3.generate_presigned_url")
def _generate_presigned_url(key: str, content_type: str) -> str:
    return s3.generate_presigned_put(key, content_type, expires_in=PRESIGNED_EXPIRY)


def _error(status: int, message: str) -> dict:
    return {
        "statusCode": status,
        "headers": _cors_headers(),
        "body": json.dumps({"error": message}),
    }


def _cors_headers() -> dict:
    return {
        "Content-Type": "application/json",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type,X-API-Key",
    }
