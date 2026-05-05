"""
tagger — SQS-triggered Lambda

Receives S3 ObjectCreated events via SNS→SQS fan-out.
Calls Rekognition DetectLabels and stores results in DynamoDB.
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
_rekognition = boto3.client("rekognition")


def handler(event: dict, context: object) -> dict:
    """Process a batch of SQS messages. Returns partial failure report."""
    failed_ids = []

    for record in event.get("Records", []):
        message_id = record["messageId"]
        try:
            _process_record(record)
        except Exception as exc:
            logger.error("Failed to process message %s: %s\n%s", message_id, exc, traceback.format_exc())
            failed_ids.append(message_id)

    # ReportBatchItemFailures: only failed messages are retried
    return {"batchItemFailures": [{"itemIdentifier": mid} for mid in failed_ids]}


def _process_record(sqs_record: dict) -> None:
    image_id, s3_key = _parse_s3_event(sqs_record["body"])
    add_annotation("image_id", image_id)

    db.transition_to_processing(image_id)

    try:
        labels = _detect_labels(RAW_BUCKET, s3_key)
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code in ("InvalidImageException", "ImageTooLargeException", "InvalidS3ObjectException"):
            logger.warning("Rekognition error for %s: %s", image_id, e)
            db.update_image(image_id, tagger_status="failed", tagger_error=str(e))
            return
        raise

    if not labels:
        db.update_image(image_id, tagger_status="complete", tags=[], primary_tag=None)
        return

    top_labels = sorted(labels, key=lambda x: x["Confidence"], reverse=True)[:10]
    tag_records = [
        {
            "label": lbl["Name"],
            "confidence": round(lbl["Confidence"], 2),
            "parents": [p["Name"] for p in lbl.get("Parents", [])],
        }
        for lbl in top_labels
    ]

    primary = top_labels[0]
    logger.info("image_id=%s primary_tag=%s confidence=%.1f", image_id, primary["Name"], primary["Confidence"])

    _write_tags(image_id, tag_records, primary["Name"], round(primary["Confidence"], 2))


def _parse_s3_event(body: str) -> tuple[str, str]:
    """
    SQS body = raw S3 notification JSON (RawMessageDelivery=true on SNS subscription).
    Extract image_id from key pattern: images/{image_id}/original.{ext}
    """
    payload = json.loads(body)
    s3_record = payload["Records"][0]["s3"]
    s3_key = unquote_plus(s3_record["object"]["key"])
    parts = s3_key.split("/")
    # parts[0]=images, parts[1]=image_id, parts[2]=original.ext
    image_id = parts[1]
    return image_id, s3_key


@traced("rekognition.detect_labels")
def _detect_labels(bucket: str, key: str, max_retries: int = 3) -> list[dict]:
    """Calls DetectLabels with exponential backoff on throttling."""
    for attempt in range(max_retries):
        try:
            response = _rekognition.detect_labels(
                Image={"S3Object": {"Bucket": bucket, "Name": key}},
                MaxLabels=20,
                MinConfidence=70,
            )
            return response["Labels"]
        except ClientError as e:
            if e.response["Error"]["Code"] == "ThrottlingException" and attempt < max_retries - 1:
                wait = 2 ** attempt
                logger.warning("Rekognition throttled, retrying in %ds (attempt %d)", wait, attempt + 1)
                time.sleep(wait)
                continue
            raise
    return []


@traced("dynamodb.update_tags")
def _write_tags(image_id: str, tags: list[dict], primary_tag: str, confidence: float) -> None:
    db.update_image(
        image_id,
        tags=tags,
        primary_tag=primary_tag,
        confidence_score=confidence,
        tagger_status="complete",
    )
