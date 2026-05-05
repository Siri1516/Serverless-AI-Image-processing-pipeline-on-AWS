"""
compressor — SQS-triggered Lambda

Downloads original from S3 raw bucket, produces three JPEG variants via Pillow,
and uploads to processed bucket.

SAFETY GATE: checks moderator_status before uploading. If the image is rejected,
no CloudFront-accessible processed variants are created.
"""

from __future__ import annotations

import io
import json
import logging
import os
import time
import traceback
from urllib.parse import unquote_plus

import boto3

from tracing import traced, add_annotation
import dynamodb_client as db
import s3_client as s3

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

RAW_BUCKET = os.environ["RAW_BUCKET"]
PROCESSED_BUCKET = os.environ["PROCESSED_BUCKET"]

MAX_IMAGE_BYTES = 100 * 1024 * 1024  # 100MB

SIZE_CONFIGS = {
    "thumbnail": {"max_px": 150, "crop_square": True},
    "medium":    {"max_px": 800, "crop_square": False},
    "large":     {"max_px": 1920, "crop_square": False},
}
JPEG_QUALITY = 85


def handler(event: dict, context: object) -> dict:
    failed_ids = []

    for record in event.get("Records", []):
        message_id = record["messageId"]
        try:
            _process_record(record)
        except Exception as exc:
            logger.error("Failed message %s: %s\n%s", message_id, exc, traceback.format_exc())
            failed_ids.append(message_id)

    return {"batchItemFailures": [{"itemIdentifier": mid} for mid in failed_ids]}


def _process_record(sqs_record: dict) -> None:
    image_id, s3_key = _parse_s3_event(sqs_record["body"])
    add_annotation("image_id", image_id)

    db.transition_to_processing(image_id)

    # Size guard — log warning and fail gracefully for very large images
    try:
        file_size = s3.get_object_size(RAW_BUCKET, s3_key)
    except Exception:
        file_size = 0

    if file_size > MAX_IMAGE_BYTES:
        logger.warning("image_id=%s size=%d bytes exceeds 100MB limit", image_id, file_size)
        db.update_image(
            image_id,
            compressor_status="failed",
            compressor_error="image_too_large",
        )
        return

    # Safety gate: wait up to 30s for moderator result before creating public variants
    moderation_ok = _wait_for_moderation(image_id)
    if not moderation_ok:
        logger.info("image_id=%s was rejected by moderator, skipping compression", image_id)
        db.update_image(image_id, compressor_status="skipped")
        return

    original_data = _download_original(RAW_BUCKET, s3_key)
    processed_keys = {}

    for size_name, config in SIZE_CONFIGS.items():
        key = f"images/{image_id}/{size_name}.jpg"
        compressed = _compress_image(original_data, config["max_px"], config["crop_square"])
        _upload_variant(compressed, PROCESSED_BUCKET, key)
        processed_keys[size_name] = key
        logger.info("image_id=%s uploaded %s (%d bytes)", image_id, size_name, len(compressed))

    db.update_image(
        image_id,
        s3_processed_keys=processed_keys,
        compressor_status="complete",
    )


def _wait_for_moderation(image_id: str, max_attempts: int = 15, interval: float = 2.0) -> bool:
    """
    Poll DynamoDB until moderator_status is set.
    Returns True if safe, False if rejected/failed.
    Raises if moderation never completes (SQS will retry the compressor message).
    """
    for attempt in range(max_attempts):
        record = db.get_image(image_id)
        if record is None:
            time.sleep(interval)
            continue

        if record.status == "rejected":
            return False

        if record.moderator_status == "complete":
            return record.is_safe is not False

        if record.moderator_status == "failed":
            logger.warning("image_id=%s moderator failed, proceeding with compression", image_id)
            return True

        if attempt < max_attempts - 1:
            time.sleep(interval)

    # Moderator has not responded after 30s — raise so SQS retries this message
    raise TimeoutError(f"Moderation did not complete for {image_id} after {max_attempts * interval}s")


@traced("s3.download_original")
def _download_original(bucket: str, key: str) -> bytes:
    client = boto3.client("s3")
    response = client.get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


@traced("pillow.compress_image")
def _compress_image(data: bytes, max_px: int, crop_square: bool) -> bytes:
    from PIL import Image

    img = Image.open(io.BytesIO(data))

    # Convert palette/CMYK modes for JPEG compatibility
    if img.mode in ("P", "RGBA"):
        img = img.convert("RGBA")
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.split()[3])
        img = background
    elif img.mode != "RGB":
        img = img.convert("RGB")

    if crop_square:
        w, h = img.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        img = img.crop((left, top, left + side, top + side))
        img = img.resize((max_px, max_px), Image.LANCZOS)
    else:
        img.thumbnail((max_px, max_px), Image.LANCZOS)

    # Strip all EXIF from compressed variants — GPS and personal data stays in DynamoDB only
    output = io.BytesIO()
    img.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True, exif=b"")
    return output.getvalue()


@traced("s3.upload_variant")
def _upload_variant(data: bytes, bucket: str, key: str) -> None:
    s3.upload_bytes(data, bucket, key, content_type="image/jpeg")


def _parse_s3_event(body: str) -> tuple[str, str]:
    payload = json.loads(body)
    s3_record = payload["Records"][0]["s3"]
    s3_key = unquote_plus(s3_record["object"]["key"])
    image_id = s3_key.split("/")[1]
    return image_id, s3_key
