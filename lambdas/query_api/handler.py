"""
query_api — API Gateway GET /images and GET /images/{image_id}

Queries DynamoDB and returns paginated results with CloudFront URLs
substituted for raw S3 keys.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import traceback
from typing import Any, Optional

import dynamodb_client as db
from tracing import traced, add_annotation

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

CLOUDFRONT_DOMAIN = os.environ.get("CLOUDFRONT_DOMAIN", "")
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def handler(event: dict, context: object) -> dict:
    try:
        return _handle(event)
    except Exception as exc:
        logger.error("Unhandled exception: %s\n%s", exc, traceback.format_exc())
        return _error(500, "Internal server error")


def _handle(event: dict) -> dict:
    path = event.get("path", "")
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}

    image_id = path_params.get("image_id")

    if image_id:
        return _get_single(image_id)
    else:
        return _list_images(query_params)


@traced("dynamodb.get_image")
def _get_single(image_id: str) -> dict:
    add_annotation("image_id", image_id)
    record = db.get_image(image_id)

    if record is None:
        return _error(404, f"Image {image_id} not found")

    return {
        "statusCode": 200,
        "headers": _cors_headers(),
        "body": json.dumps(_serialize_record(record), default=str),
    }


@traced("dynamodb.list_images")
def _list_images(params: dict) -> dict:
    status = params.get("status")
    tag = params.get("tag", "").strip().lower()
    min_confidence = float(params.get("min_confidence", "0.75"))
    safe_only = params.get("safe_only", "true").lower() not in ("false", "0", "no")
    limit = min(int(params.get("limit", str(DEFAULT_LIMIT))), MAX_LIMIT)
    cursor = params.get("cursor")

    last_key = _decode_cursor(cursor) if cursor else None

    items = []
    next_key = None

    if tag:
        # Tag-based search via the search_index table
        image_ids = db.query_by_tag(tag, min_confidence=min_confidence, limit=limit)
        for iid in image_ids:
            record = db.get_image(iid)
            if record and _passes_filters(record, safe_only, status):
                items.append(record)
    else:
        # Status filter via by_status GSI, default to completed images
        filter_status = status or "complete"
        items_raw, next_key = db.query_by_status(filter_status, limit=limit, last_key=last_key)
        items = [r for r in items_raw if _passes_filters(r, safe_only, None)]

    serialized = [_serialize_record(r) for r in items]

    response_body: dict[str, Any] = {"items": serialized, "count": len(serialized)}
    if next_key:
        response_body["next_cursor"] = _encode_cursor(next_key)

    return {
        "statusCode": 200,
        "headers": _cors_headers(),
        "body": json.dumps(response_body, default=str),
    }


def _passes_filters(record, safe_only: bool, status: Optional[str]) -> bool:
    if safe_only and record.is_safe is False:
        return False
    if safe_only and record.status == "rejected":
        return False
    if status and record.status != status:
        return False
    return True


def _serialize_record(record) -> dict:
    """Convert an ImageRecord to a JSON-serializable dict with CloudFront URLs."""
    data = record.model_dump(exclude_none=True)

    # Replace S3 key references with CloudFront URLs
    if CLOUDFRONT_DOMAIN and "s3_processed_keys" in data:
        data["image_urls"] = {
            size: f"https://{CLOUDFRONT_DOMAIN}/{key}"
            for size, key in data["s3_processed_keys"].items()
        }

    # Nested Pydantic models become dicts automatically via model_dump
    return data


def _encode_cursor(last_key: dict) -> str:
    return base64.b64encode(json.dumps(last_key).encode()).decode()


def _decode_cursor(cursor: str) -> Optional[dict]:
    try:
        return json.loads(base64.b64decode(cursor).decode())
    except Exception:
        return None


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
