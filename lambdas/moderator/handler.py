"""
moderator — SQS-triggered Lambda

Calls Rekognition DetectModerationLabels.
Rejects images containing explicit categories; safe images continue through pipeline.
"""

from __future__ import annotations

import json
import logging
import os
import time
import traceback
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

import dynamodb_client as db
from tracing import traced, add_annotation

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

RAW_BUCKET = os.environ["RAW_BUCKET"]
MODERATION_SNS_ARN = os.environ.get("MODERATION_SNS_ARN", "")

_rekognition = boto3.client("rekognition")
_sns = boto3.client("sns")

# These top-level categories always cause immediate rejection regardless of confidence
ALWAYS_REJECT_CATEGORIES = {
    "Explicit Nudity",
    "Violence",
    "Visually Disturbing",
}
REJECTION_CONFIDENCE_THRESHOLD = 85.0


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

    try:
        labels = _detect_moderation_labels(RAW_BUCKET, s3_key)
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code in ("InvalidImageException", "ImageTooLargeException", "InvalidS3ObjectException"):
            logger.warning("Rekognition moderation error for %s: %s", image_id, e)
            db.update_image(image_id, moderator_status="failed", moderator_error=str(e))
            return
        raise

    moderation_records = [
        {
            "label": lbl["Name"],
            "confidence": round(lbl["Confidence"], 2),
            "parent_name": lbl.get("ParentName"),
        }
        for lbl in labels
    ]

    is_safe, rejection_reason = _evaluate_safety(labels)

    if not is_safe:
        logger.warning("image_id=%s REJECTED reason=%s labels=%s", image_id, rejection_reason, labels)
        _reject_image(image_id, rejection_reason, moderation_records)
    else:
        db.update_image(
            image_id,
            moderation_labels=moderation_records,
            is_safe=True,
            moderator_status="complete",
        )
        logger.info("image_id=%s SAFE (checked %d moderation labels)", image_id, len(labels))


def _evaluate_safety(labels: list[dict]) -> tuple[bool, str]:
    for lbl in labels:
        name = lbl.get("Name", "")
        confidence = lbl.get("Confidence", 0.0)
        parent = lbl.get("ParentName", "")

        # Top-level always-reject categories
        if name in ALWAYS_REJECT_CATEGORIES and confidence >= REJECTION_CONFIDENCE_THRESHOLD:
            return False, f"{name} ({confidence:.1f}%)"

        if parent in ALWAYS_REJECT_CATEGORIES and confidence >= REJECTION_CONFIDENCE_THRESHOLD:
            return False, f"{name} under {parent} ({confidence:.1f}%)"

    return True, ""


def _reject_image(image_id: str, reason: str, moderation_records: list[dict]) -> None:
    db.update_image(
        image_id,
        status="rejected",
        moderation_labels=moderation_records,
        is_safe=False,
        rejection_reason=reason,
        moderator_status="complete",
    )
    _notify_moderation(image_id, reason)


@traced("rekognition.detect_moderation_labels")
def _detect_moderation_labels(bucket: str, key: str, max_retries: int = 3) -> list[dict]:
    for attempt in range(max_retries):
        try:
            response = _rekognition.detect_moderation_labels(
                Image={"S3Object": {"Bucket": bucket, "Name": key}},
                MinConfidence=80,
            )
            return response["ModerationLabels"]
        except ClientError as e:
            if e.response["Error"]["Code"] == "ThrottlingException" and attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise
    return []


@traced("sns.publish_moderation_alert")
def _notify_moderation(image_id: str, reason: str) -> None:
    if not MODERATION_SNS_ARN:
        return
    try:
        _sns.publish(
            TopicArn=MODERATION_SNS_ARN,
            Subject=f"Image rejected: {image_id}",
            Message=json.dumps({
                "image_id": image_id,
                "rejection_reason": reason,
                "action": "image_rejected",
            }),
        )
    except Exception as e:
        logger.warning("Failed to send moderation alert for %s: %s", image_id, e)


def _parse_s3_event(body: str) -> tuple[str, str]:
    payload = json.loads(body)
    s3_record = payload["Records"][0]["s3"]
    s3_key = unquote_plus(s3_record["object"]["key"])
    image_id = s3_key.split("/")[1]
    return image_id, s3_key
