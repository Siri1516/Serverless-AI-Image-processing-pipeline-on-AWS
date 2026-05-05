"""
metadata_extractor — SQS-triggered Lambda

Extracts image dimensions, EXIF data, and dominant color palette from originals.
GPS coordinates are stored in DynamoDB only — never in public-facing processed files.
"""

from __future__ import annotations

import io
import json
import logging
import os
import traceback
from fractions import Fraction
from urllib.parse import unquote_plus

import boto3

import dynamodb_client as db
from tracing import traced, add_annotation

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

RAW_BUCKET = os.environ["RAW_BUCKET"]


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

    raw_data = _download_original(RAW_BUCKET, s3_key)
    dimensions = _extract_dimensions(raw_data)
    exif_data = _extract_exif(raw_data)
    color_palette = _extract_colors(raw_data)

    db.update_image(
        image_id,
        dimensions=dimensions,
        exif_data=exif_data,
        color_palette=color_palette,
        metadata_status="complete",
    )
    logger.info("image_id=%s metadata extracted: %dx%d, %d EXIF fields, %d colors",
                image_id, dimensions.get("width", 0), dimensions.get("height", 0),
                len([v for v in (exif_data or {}).values() if v is not None]),
                len(color_palette))


@traced("s3.download_original")
def _download_original(bucket: str, key: str) -> bytes:
    client = boto3.client("s3")
    response = client.get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


@traced("pillow.extract_dimensions")
def _extract_dimensions(data: bytes) -> dict:
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    return {
        "width": img.width,
        "height": img.height,
        "format": img.format or "UNKNOWN",
        "size_bytes": len(data),
        "mode": img.mode,
    }


@traced("piexif.extract_exif")
def _extract_exif(data: bytes) -> dict:
    try:
        import piexif
        exif_dict = piexif.load(data)
    except Exception:
        return {}

    result: dict = {}

    ifd0 = exif_dict.get("0th", {})
    exif_ifd = exif_dict.get("Exif", {})
    gps_ifd = exif_dict.get("GPS", {})

    def _bytes_to_str(v):
        if isinstance(v, bytes):
            try:
                return v.decode("utf-8").strip("\x00")
            except Exception:
                return None
        return v

    result["camera_make"] = _bytes_to_str(ifd0.get(piexif.ImageIFD.Make))
    result["camera_model"] = _bytes_to_str(ifd0.get(piexif.ImageIFD.Model))
    result["lens"] = _bytes_to_str(exif_ifd.get(piexif.ExifIFD.LensModel))

    iso = exif_ifd.get(piexif.ExifIFD.ISOSpeedRatings)
    result["iso"] = int(iso) if isinstance(iso, (int, tuple)) and iso else None

    exp = exif_ifd.get(piexif.ExifIFD.ExposureTime)
    if exp and isinstance(exp, tuple) and exp[1]:
        result["shutter_speed"] = f"{exp[0]}/{exp[1]}s"

    fnumber = exif_ifd.get(piexif.ExifIFD.FNumber)
    if fnumber and isinstance(fnumber, tuple) and fnumber[1]:
        result["aperture"] = f"f/{Fraction(*fnumber)}"

    focal = exif_ifd.get(piexif.ExifIFD.FocalLength)
    if focal and isinstance(focal, tuple) and focal[1]:
        result["focal_length"] = f"{focal[0] // focal[1]}mm"

    datetime_raw = exif_ifd.get(piexif.ExifIFD.DateTimeOriginal)
    result["taken_at"] = _bytes_to_str(datetime_raw)

    # GPS: convert degrees/minutes/seconds tuples to decimal degrees
    if gps_ifd:
        lat = gps_ifd.get(piexif.GPSIFD.GPSLatitude)
        lat_ref = gps_ifd.get(piexif.GPSIFD.GPSLatitudeRef)
        lon = gps_ifd.get(piexif.GPSIFD.GPSLongitude)
        lon_ref = gps_ifd.get(piexif.GPSIFD.GPSLongitudeRef)

        if lat and lon:
            result["gps_lat"] = _dms_to_decimal(lat, _bytes_to_str(lat_ref) or "N")
            result["gps_lon"] = _dms_to_decimal(lon, _bytes_to_str(lon_ref) or "E")

    # Remove None values
    return {k: v for k, v in result.items() if v is not None}


def _dms_to_decimal(dms: tuple, ref: str) -> float:
    def _ratio(t):
        return t[0] / t[1] if t[1] else 0.0

    degrees = _ratio(dms[0])
    minutes = _ratio(dms[1]) / 60
    seconds = _ratio(dms[2]) / 3600
    decimal = degrees + minutes + seconds
    return -decimal if ref in ("S", "W") else decimal


@traced("colorthief.extract_colors")
def _extract_colors(data: bytes) -> list[str]:
    try:
        from colorthief import ColorThief

        ct = ColorThief(io.BytesIO(data))
        palette = ct.get_palette(color_count=5, quality=5)
        return ["#{:02x}{:02x}{:02x}".format(r, g, b) for r, g, b in palette]
    except Exception as e:
        logger.warning("Color extraction failed: %s", e)
        return []


def _parse_s3_event(body: str) -> tuple[str, str]:
    payload = json.loads(body)
    s3_record = payload["Records"][0]["s3"]
    s3_key = unquote_plus(s3_record["object"]["key"])
    image_id = s3_key.split("/")[1]
    return image_id, s3_key
