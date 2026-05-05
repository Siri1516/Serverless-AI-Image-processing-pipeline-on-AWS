from __future__ import annotations

import os
import logging
from typing import BinaryIO

import boto3
from botocore.config import Config

logger = logging.getLogger(__name__)

_s3 = boto3.client(
    "s3",
    config=Config(signature_version="s3v4"),
    region_name=os.environ.get("AWS_REGION", "us-east-1"),
)

RAW_BUCKET = os.environ.get("RAW_BUCKET", "")
PROCESSED_BUCKET = os.environ.get("PROCESSED_BUCKET", "")


def generate_presigned_put(key: str, content_type: str, expires_in: int = 900) -> str:
    return _s3.generate_presigned_url(
        ClientMethod="put_object",
        Params={
            "Bucket": RAW_BUCKET,
            "Key": key,
            "ContentType": content_type,
        },
        ExpiresIn=expires_in,
    )


def download_to_tmp(bucket: str, key: str, local_path: str) -> int:
    """Download object to local_path, return file size in bytes."""
    _s3.download_file(bucket, key, local_path)
    return os.path.getsize(local_path)


def upload_from_file(file_obj: BinaryIO, bucket: str, key: str, content_type: str = "image/jpeg") -> None:
    _s3.upload_fileobj(
        file_obj,
        bucket,
        key,
        ExtraArgs={"ContentType": content_type, "CacheControl": "max-age=604800"},
    )


def upload_bytes(data: bytes, bucket: str, key: str, content_type: str = "image/jpeg") -> None:
    import io
    _s3.upload_fileobj(
        io.BytesIO(data),
        bucket,
        key,
        ExtraArgs={"ContentType": content_type, "CacheControl": "max-age=604800"},
    )


def get_object_size(bucket: str, key: str) -> int:
    head = _s3.head_object(Bucket=bucket, Key=key)
    return head["ContentLength"]
