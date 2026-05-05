"""
X-Ray tracing helpers.

Usage:
    from tracing import traced

    @traced("rekognition.detect_labels")
    def call_rekognition(client, bucket, key):
        ...
"""

from __future__ import annotations

import functools
import logging
from typing import Any, Callable, TypeVar

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])


def traced(subsegment_name: str) -> Callable[[F], F]:
    """Decorator that wraps a function in an X-Ray subsegment.

    Falls back gracefully when X-Ray SDK is unavailable (unit tests, LocalStack).
    """
    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                from aws_xray_sdk.core import xray_recorder
                with xray_recorder.in_subsegment(subsegment_name):
                    return fn(*args, **kwargs)
            except Exception as xray_err:
                # X-Ray not available (local dev, missing SDK) — run without tracing
                if "aws_xray_sdk" not in str(xray_err) and "in_subsegment" not in str(xray_err):
                    raise
                logger.debug("X-Ray unavailable, running %s without tracing: %s", subsegment_name, xray_err)
                return fn(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


def add_annotation(key: str, value: str) -> None:
    """Add a searchable annotation to the current X-Ray segment."""
    try:
        from aws_xray_sdk.core import xray_recorder
        xray_recorder.current_segment().put_annotation(key, value)
    except Exception:
        pass


def add_metadata(key: str, value: Any, namespace: str = "default") -> None:
    """Add non-searchable metadata to the current X-Ray segment."""
    try:
        from aws_xray_sdk.core import xray_recorder
        xray_recorder.current_segment().put_metadata(key, value, namespace)
    except Exception:
        pass
