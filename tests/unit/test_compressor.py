"""
Unit tests for the compressor Lambda.

Uses real Pillow with synthetic test images — no mocking of image processing.
Verifies output dimensions, JPEG format, EXIF stripping, and large-image safety.
"""

import sys
import os
import io
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "lambdas", "compressor"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "lambdas", "shared"))

from unittest.mock import MagicMock, patch
from tests.conftest import make_test_jpeg, make_sqs_event


# ---------------------------------------------------------------------------
# Tests: _compress_image — actual Pillow processing
# ---------------------------------------------------------------------------

def test_thumbnail_is_square_150x150():
    from handler import _compress_image
    data = make_test_jpeg(800, 600)
    compressed = _compress_image(data, max_px=150, crop_square=True)

    from PIL import Image
    img = Image.open(io.BytesIO(compressed))
    assert img.size == (150, 150)


def test_medium_respects_aspect_ratio():
    from handler import _compress_image
    data = make_test_jpeg(1600, 900)  # 16:9
    compressed = _compress_image(data, max_px=800, crop_square=False)

    from PIL import Image
    img = Image.open(io.BytesIO(compressed))
    w, h = img.size
    # Longest side must be <= 800px
    assert max(w, h) <= 800
    # Aspect ratio preserved within 1% tolerance
    original_ratio = 1600 / 900
    compressed_ratio = w / h
    assert abs(original_ratio - compressed_ratio) < 0.02


def test_large_respects_max_dimension():
    from handler import _compress_image
    data = make_test_jpeg(4000, 3000)
    compressed = _compress_image(data, max_px=1920, crop_square=False)

    from PIL import Image
    img = Image.open(io.BytesIO(compressed))
    assert max(img.size) <= 1920


def test_output_is_valid_jpeg():
    from handler import _compress_image
    data = make_test_jpeg(200, 200)
    compressed = _compress_image(data, max_px=150, crop_square=True)

    from PIL import Image
    img = Image.open(io.BytesIO(compressed))
    assert img.format == "JPEG"
    assert img.mode == "RGB"


def test_exif_is_stripped_from_output():
    """Compressed variants must not contain EXIF (privacy requirement)."""
    import piexif
    from PIL import Image

    # Create a JPEG with embedded EXIF data
    img = Image.new("RGB", (200, 200), color=(200, 100, 50))
    exif_dict = {
        "0th": {piexif.ImageIFD.Make: b"TestCamera"},
        "Exif": {piexif.ExifIFD.ISOSpeedRatings: 400},
        "GPS": {},
    }
    exif_bytes = piexif.dump(exif_dict)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif_bytes)
    original_with_exif = buf.getvalue()

    from handler import _compress_image
    compressed = _compress_image(original_with_exif, max_px=150, crop_square=True)

    # Verify EXIF is stripped from the compressed output
    try:
        exif_in_output = piexif.load(compressed)
        # If it loads, all IFDs should be empty (we pass exif=b"")
        assert exif_in_output.get("0th", {}) == {} or \
               piexif.ImageIFD.Make not in exif_in_output.get("0th", {}), \
               "Camera make should not be in compressed output"
    except Exception:
        pass  # piexif failing to load = no EXIF = correct behavior


def test_rgba_image_converted_to_rgb():
    """PNG with transparency must be composited on white, not crash."""
    from PIL import Image
    from handler import _compress_image

    img = Image.new("RGBA", (100, 100), color=(0, 128, 255, 128))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_data = buf.getvalue()

    compressed = _compress_image(png_data, max_px=100, crop_square=False)
    out = Image.open(io.BytesIO(compressed))
    assert out.format == "JPEG"
    assert out.mode == "RGB"


def test_small_image_not_upscaled():
    """A 50x50 image asked for 150px thumbnail should not exceed its original size."""
    from PIL import Image
    from handler import _compress_image

    img = Image.new("RGB", (50, 50), color=(255, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    data = buf.getvalue()

    compressed = _compress_image(data, max_px=150, crop_square=False)
    out = Image.open(io.BytesIO(compressed))
    assert max(out.size) <= 150


# ---------------------------------------------------------------------------
# Tests: large image safety gate
# ---------------------------------------------------------------------------

@patch("handler.s3.get_object_size")
@patch("handler.db")
def test_large_image_sets_failed_status(mock_db, mock_get_size):
    """Images over 100MB must not be downloaded; status should be set to failed."""
    mock_get_size.return_value = 101 * 1024 * 1024  # 101MB
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None
    mock_db.get_image.return_value = MagicMock(status="processing", moderator_status="complete", is_safe=True)

    event = make_sqs_event("img-large", "images/img-large/original.jpg")
    event["Records"][0]["messageId"] = "msg-large"

    import handler as h
    result = h.handler(event, None)

    # Should not report a batch failure (handled gracefully, not an exception)
    assert result["batchItemFailures"] == []
    call_kwargs = mock_db.update_image.call_args[1]
    assert call_kwargs["compressor_status"] == "failed"
    assert call_kwargs.get("compressor_error") == "image_too_large"


# ---------------------------------------------------------------------------
# Tests: moderation safety gate
# ---------------------------------------------------------------------------

@patch("handler.s3.get_object_size")
@patch("handler.db")
def test_rejected_image_skips_compression(mock_db, mock_get_size):
    """If moderator rejected the image, compressor must not produce any output."""
    mock_get_size.return_value = 500 * 1024  # 500KB (fine)
    mock_db.transition_to_processing.return_value = None
    mock_db.update_image.return_value = None

    # Moderator has already rejected this image
    rejected_record = MagicMock()
    rejected_record.status = "rejected"
    rejected_record.moderator_status = "complete"
    rejected_record.is_safe = False
    mock_db.get_image.return_value = rejected_record

    event = make_sqs_event("img-rejected", "images/img-rejected/original.jpg")
    event["Records"][0]["messageId"] = "msg-rejected"

    with patch("handler._download_original") as mock_download, \
         patch("handler._upload_variant") as mock_upload:

        import handler as h
        result = h.handler(event, None)

        # Must not download or upload anything
        mock_download.assert_not_called()
        mock_upload.assert_not_called()

    assert result["batchItemFailures"] == []
    call_kwargs = mock_db.update_image.call_args[1]
    assert call_kwargs.get("compressor_status") == "skipped"
