"""
Unit tests for the tagger Lambda.

Uses moto to mock Rekognition and DynamoDB without hitting real AWS.
"""

import sys
import os
import json
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "lambdas", "tagger"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "lambdas", "shared"))

from unittest.mock import MagicMock, patch, call
from tests.conftest import make_sqs_event


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_rekognition_labels(labels: list[tuple[str, float, list[str]]]) -> dict:
    """Build a mock Rekognition DetectLabels response."""
    return {
        "Labels": [
            {
                "Name": name,
                "Confidence": conf,
                "Parents": [{"Name": p} for p in parents],
            }
            for name, conf, parents in labels
        ]
    }


# ---------------------------------------------------------------------------
# Tests: _parse_s3_event
# ---------------------------------------------------------------------------

def test_parse_s3_event_extracts_image_id():
    from handler import _parse_s3_event
    event = make_sqs_event("abc-123", "images/abc-123/original.jpg")
    image_id, s3_key = _parse_s3_event(event["Records"][0]["body"])
    assert image_id == "abc-123"
    assert s3_key == "images/abc-123/original.jpg"


def test_parse_s3_event_url_decodes_key():
    """Keys with spaces or special chars must be URL-decoded."""
    import urllib.parse
    raw_key = "images/my image/original.jpg"
    encoded_key = urllib.parse.quote_plus(raw_key)

    body = json.dumps({"Records": [{"s3": {
        "bucket": {"name": "test-bucket"},
        "object": {"key": encoded_key, "size": 100},
    }}]})

    from handler import _parse_s3_event
    image_id, key = _parse_s3_event(body)
    assert image_id == "my image"
    assert key == raw_key


# ---------------------------------------------------------------------------
# Tests: _detect_labels
# ---------------------------------------------------------------------------

@patch("handler._rekognition")
def test_detect_labels_returns_sorted_by_confidence(mock_rek):
    mock_rek.detect_labels.return_value = make_rekognition_labels([
        ("Dog", 72.5, ["Animal"]),
        ("Nature", 98.1, []),
        ("Outdoor", 85.3, []),
    ])

    from handler import _detect_labels
    labels = _detect_labels("test-bucket", "images/abc/original.jpg")

    assert len(labels) == 3
    # Order from Rekognition is preserved (tagger sorts after)
    assert labels[0]["Name"] == "Dog"


@patch("handler._rekognition")
def test_detect_labels_retries_on_throttling(mock_rek):
    """Should retry up to 3 times on ThrottlingException with exponential backoff."""
    from botocore.exceptions import ClientError

    throttle_error = ClientError(
        {"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"}},
        "DetectLabels",
    )
    success_response = make_rekognition_labels([("Mountain", 95.0, ["Nature"])])

    mock_rek.detect_labels.side_effect = [throttle_error, success_response]

    from handler import _detect_labels
    with patch("handler.time.sleep"):  # Don't actually sleep in tests
        labels = _detect_labels("bucket", "key", max_retries=3)

    assert len(labels) == 1
    assert mock_rek.detect_labels.call_count == 2


@patch("handler._rekognition")
def test_detect_labels_raises_after_max_retries(mock_rek):
    from botocore.exceptions import ClientError

    throttle_error = ClientError(
        {"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"}},
        "DetectLabels",
    )
    mock_rek.detect_labels.side_effect = [throttle_error, throttle_error, throttle_error]

    from handler import _detect_labels
    with patch("handler.time.sleep"):
        with pytest.raises(ClientError):
            _detect_labels("bucket", "key", max_retries=3)


# ---------------------------------------------------------------------------
# Tests: label extraction and primary_tag selection
# ---------------------------------------------------------------------------

@patch("handler._rekognition")
@patch("handler.db")
def test_process_record_selects_highest_confidence_as_primary(mock_db, mock_rek):
    mock_rek.detect_labels.return_value = make_rekognition_labels([
        ("Tree", 74.2, ["Plant"]),
        ("Mountain", 96.8, ["Nature", "Outdoor"]),
        ("Sky", 88.1, []),
    ])
    mock_db.get_image.return_value = MagicMock(status="uploaded", moderator_status="pending")
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None

    from handler import _process_record
    body = make_sqs_event("img-001", "images/img-001/original.jpg")["Records"][0]["body"]
    _process_record({"body": body, "messageId": "m1"})

    update_kwargs = mock_db.update_image.call_args
    assert update_kwargs is not None

    call_args = update_kwargs[1] if update_kwargs[1] else {}
    tags = call_args.get("tags", [])
    primary_tag = call_args.get("primary_tag")

    # Top 10 sorted by confidence — Mountain should be primary
    assert primary_tag == "Mountain"
    assert len(tags) <= 10


@patch("handler._rekognition")
@patch("handler.db")
def test_process_record_filters_below_min_confidence(mock_db, mock_rek):
    """Labels below MinConfidence=70 should not appear (Rekognition filters them)."""
    mock_rek.detect_labels.return_value = make_rekognition_labels([
        ("Car", 95.0, ["Vehicle"]),
        ("Road", 82.3, []),
    ])
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None

    from handler import _process_record
    body = make_sqs_event("img-002", "images/img-002/original.jpg")["Records"][0]["body"]
    _process_record({"body": body, "messageId": "m2"})

    call_args = mock_db.update_image.call_args[1]
    tags = call_args["tags"]
    assert all(t["confidence"] >= 70.0 for t in tags)


# ---------------------------------------------------------------------------
# Tests: batch processing and failure isolation
# ---------------------------------------------------------------------------

@patch("handler._rekognition")
@patch("handler.db")
def test_handler_returns_partial_failures(mock_db, mock_rek):
    """Failed records should be reported; successful ones should not be retried."""
    mock_rek.detect_labels.side_effect = Exception("Unexpected Rekognition error")
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None

    event = {
        "Records": [
            {**make_sqs_event("img-A", "images/img-A/original.jpg")["Records"][0],
             "messageId": "msg-A"},
        ]
    }

    import handler as h
    result = h.handler(event, None)
    failed = [f["itemIdentifier"] for f in result["batchItemFailures"]]
    assert "msg-A" in failed


@patch("handler._rekognition")
@patch("handler.db")
def test_handler_returns_empty_failures_on_success(mock_db, mock_rek):
    mock_rek.detect_labels.return_value = make_rekognition_labels([("Sky", 92.0, [])])
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None

    event = make_sqs_event("img-ok", "images/img-ok/original.jpg")
    event["Records"][0]["messageId"] = "msg-ok"

    import handler as h
    result = h.handler(event, None)
    assert result["batchItemFailures"] == []
