"""
search_indexer — SQS-triggered Lambda

Waits for tagger to complete, then writes per-tag search index entries.
After indexing, checks if all five processors are complete and marks the
overall pipeline status=complete with timing metrics.
"""

from __future__ import annotations

import json
import logging
import os
import time
import traceback
from datetime import datetime, timezone
from urllib.parse import unquote_plus

import dynamodb_client as db
from tracing import traced, add_annotation

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

TAGGER_WAIT_ATTEMPTS = 10
TAGGER_WAIT_INTERVAL = 2.0  # seconds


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
    image_id, _ = _parse_s3_event(sqs_record["body"])
    add_annotation("image_id", image_id)

    db.transition_to_processing(image_id)

    # Wait for tagger to finish — we need its tag results to build the search index
    record = _wait_for_tagger(image_id)
    if record is None:
        raise TimeoutError(f"Tagger did not complete for {image_id}")

    # Skip indexing if image was rejected — no useful tags to index
    if record.status == "rejected":
        logger.info("image_id=%s rejected, skipping search indexing", image_id)
        db.update_image(image_id, indexer_status="skipped")
        return

    tags = [t if isinstance(t, dict) else t.model_dump() for t in (record.tags or [])]
    _write_index(image_id, tags)

    db.update_image(image_id, indexer_status="complete")
    logger.info("image_id=%s indexed %d tags", image_id, len(tags))

    # Check if all five processors are now complete and finalize pipeline
    _try_finalize(image_id)


@traced("dynamodb.wait_for_tagger")
def _wait_for_tagger(image_id: str):
    for attempt in range(TAGGER_WAIT_ATTEMPTS):
        record = db.get_image(image_id)
        if record is None:
            time.sleep(TAGGER_WAIT_INTERVAL)
            continue

        if record.status == "rejected":
            return record

        if record.tagger_status in ("complete", "failed"):
            return record

        if attempt < TAGGER_WAIT_ATTEMPTS - 1:
            logger.debug("image_id=%s waiting for tagger (attempt %d)", image_id, attempt + 1)
            time.sleep(TAGGER_WAIT_INTERVAL)

    return None


@traced("dynamodb.write_search_index")
def _write_index(image_id: str, tags: list[dict]) -> None:
    db.write_search_index_entries(image_id, tags)


def _try_finalize(image_id: str) -> None:
    """Mark pipeline complete only if all processors finished and image wasn't rejected."""
    record = db.get_image(image_id)
    if record is None:
        return

    if record.status == "rejected":
        return

    all_complete = all([
        record.tagger_status in ("complete", "failed", "skipped"),
        record.moderator_status in ("complete", "failed"),
        record.compressor_status in ("complete", "failed", "skipped"),
        record.metadata_status in ("complete", "failed"),
        record.indexer_status in ("complete", "skipped"),
    ])

    if not all_complete:
        return

    now = datetime.now(timezone.utc).isoformat()

    # Calculate end-to-end duration
    duration_ms = None
    if record.uploaded_at:
        try:
            uploaded = datetime.fromisoformat(record.uploaded_at.replace("Z", "+00:00"))
            processed = datetime.fromisoformat(now)
            duration_ms = int((processed - uploaded).total_seconds() * 1000)
        except Exception:
            pass

    # Conditional update: only set complete if status is still 'processing'
    success = db.set_status_if_processing(image_id, "complete")
    if success:
        db.update_image(image_id, processed_at=now, processing_duration_ms=duration_ms)
        logger.info("image_id=%s pipeline COMPLETE in %dms", image_id, duration_ms or 0)


def _parse_s3_event(body: str) -> tuple[str, str]:
    payload = json.loads(body)
    s3_record = payload["Records"][0]["s3"]
    s3_key = unquote_plus(s3_record["object"]["key"])
    image_id = s3_key.split("/")[1]
    return image_id, s3_key
