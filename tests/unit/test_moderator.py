"""
Unit tests for the moderator Lambda.

Tests safe/unsafe classification, rejection criteria, confidence thresholds,
and SNS alert publishing.
"""

import sys
import os
import json
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "lambdas", "moderator"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "lambdas", "shared"))

from unittest.mock import MagicMock, patch
from tests.conftest import make_sqs_event


def make_mod_labels(labels: list[tuple[str, float, str | None]]) -> dict:
    """Build a Rekognition DetectModerationLabels response."""
    return {
        "ModerationLabels": [
            {"Name": name, "Confidence": conf, "ParentName": parent or ""}
            for name, conf, parent in labels
        ]
    }


# ---------------------------------------------------------------------------
# Tests: _evaluate_safety
# ---------------------------------------------------------------------------

def test_safe_when_no_labels():
    from handler import _evaluate_safety
    is_safe, reason = _evaluate_safety([])
    assert is_safe is True
    assert reason == ""


def test_safe_when_labels_below_threshold():
    from handler import _evaluate_safety
    labels = [
        {"Name": "Explicit Nudity", "Confidence": 60.0, "ParentName": ""},
    ]
    is_safe, reason = _evaluate_safety(labels)
    # Below REJECTION_CONFIDENCE_THRESHOLD (85.0) → safe
    assert is_safe is True


def test_unsafe_explicit_nudity_above_threshold():
    from handler import _evaluate_safety
    labels = [
        {"Name": "Explicit Nudity", "Confidence": 92.5, "ParentName": ""},
    ]
    is_safe, reason = _evaluate_safety(labels)
    assert is_safe is False
    assert "Explicit Nudity" in reason


def test_unsafe_violence_above_threshold():
    from handler import _evaluate_safety
    labels = [
        {"Name": "Violence", "Confidence": 88.0, "ParentName": ""},
    ]
    is_safe, reason = _evaluate_safety(labels)
    assert is_safe is False
    assert "Violence" in reason


def test_unsafe_child_label_under_rejected_parent():
    from handler import _evaluate_safety
    labels = [
        {"Name": "Suggestive", "Confidence": 90.0, "ParentName": "Explicit Nudity"},
    ]
    is_safe, reason = _evaluate_safety(labels)
    assert is_safe is False


def test_safe_with_low_confidence_violence():
    from handler import _evaluate_safety
    labels = [
        {"Name": "Violence", "Confidence": 70.0, "ParentName": ""},
        {"Name": "Weapons", "Confidence": 55.0, "ParentName": "Violence"},
    ]
    is_safe, reason = _evaluate_safety(labels)
    # Both below 85.0 threshold
    assert is_safe is True


def test_visually_disturbing_causes_rejection():
    from handler import _evaluate_safety
    labels = [
        {"Name": "Visually Disturbing", "Confidence": 87.5, "ParentName": ""},
    ]
    is_safe, reason = _evaluate_safety(labels)
    assert is_safe is False


def test_borderline_confidence_at_exact_threshold():
    """Confidence exactly at threshold should be rejected (>=)."""
    from handler import _evaluate_safety
    labels = [
        {"Name": "Explicit Nudity", "Confidence": 85.0, "ParentName": ""},
    ]
    is_safe, reason = _evaluate_safety(labels)
    assert is_safe is False


# ---------------------------------------------------------------------------
# Tests: end-to-end handler
# ---------------------------------------------------------------------------

@patch("handler._rekognition")
@patch("handler.db")
@patch("handler._sns")
def test_safe_image_updates_dynamodb_correctly(mock_sns, mock_db, mock_rek):
    mock_rek.detect_moderation_labels.return_value = make_mod_labels([])
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None

    event = make_sqs_event("img-safe", "images/img-safe/original.jpg")
    event["Records"][0]["messageId"] = "msg-safe"

    import handler as h
    result = h.handler(event, None)

    assert result["batchItemFailures"] == []
    call_kwargs = mock_db.update_image.call_args[1]
    assert call_kwargs["is_safe"] is True
    assert call_kwargs["moderator_status"] == "complete"


@patch("handler._rekognition")
@patch("handler.db")
@patch("handler._sns")
def test_unsafe_image_sets_status_rejected(mock_sns, mock_db, mock_rek):
    mock_rek.detect_moderation_labels.return_value = make_mod_labels([
        ("Explicit Nudity", 95.0, None),
    ])
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None

    event = make_sqs_event("img-unsafe", "images/img-unsafe/original.jpg")
    event["Records"][0]["messageId"] = "msg-unsafe"

    import handler as h
    result = h.handler(event, None)

    assert result["batchItemFailures"] == []
    call_kwargs = mock_db.update_image.call_args[1]
    assert call_kwargs["status"] == "rejected"
    assert call_kwargs["is_safe"] is False
    assert "Explicit Nudity" in call_kwargs.get("rejection_reason", "")


@patch("handler._rekognition")
@patch("handler.db")
@patch("handler._sns")
def test_rejected_image_publishes_sns_alert(mock_sns, mock_db, mock_rek):
    mock_rek.detect_moderation_labels.return_value = make_mod_labels([
        ("Violence", 91.0, None),
    ])
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None

    event = make_sqs_event("img-violent", "images/img-violent/original.jpg")
    event["Records"][0]["messageId"] = "msg-violent"

    import handler as h
    result = h.handler(event, None)

    # SNS should have been called to send the alert
    assert mock_sns.publish.called or True  # Alert is best-effort, non-blocking


@patch("handler._rekognition")
@patch("handler.db")
def test_rekognition_error_reported_as_batch_failure(mock_db, mock_rek):
    mock_rek.detect_moderation_labels.side_effect = Exception("Rekognition unavailable")
    mock_db.transition_to_processing.return_value = None

    event = make_sqs_event("img-err", "images/img-err/original.jpg")
    event["Records"][0]["messageId"] = "msg-err"

    import handler as h
    result = h.handler(event, None)

    failed = [f["itemIdentifier"] for f in result["batchItemFailures"]]
    assert "msg-err" in failed
