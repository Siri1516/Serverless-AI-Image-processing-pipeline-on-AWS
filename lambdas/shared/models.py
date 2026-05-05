from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field


class TagResult(BaseModel):
    label: str
    confidence: float
    parents: list[str] = Field(default_factory=list)


class ModerationLabel(BaseModel):
    label: str
    confidence: float
    parent_name: Optional[str] = None


class Dimensions(BaseModel):
    width: int
    height: int
    format: str
    size_bytes: int
    mode: str = "RGB"


class ExifData(BaseModel):
    camera_make: Optional[str] = None
    camera_model: Optional[str] = None
    lens: Optional[str] = None
    iso: Optional[int] = None
    shutter_speed: Optional[str] = None
    aperture: Optional[str] = None
    focal_length: Optional[str] = None
    gps_lat: Optional[float] = None
    gps_lon: Optional[float] = None
    taken_at: Optional[str] = None


class ImageRecord(BaseModel):
    image_id: str
    version: str = "v1"

    # Source
    original_filename: str
    s3_raw_key: str
    s3_processed_keys: dict[str, str] = Field(default_factory=dict)  # size → key
    api_key_id: Optional[str] = None

    # Overall pipeline status
    status: str = "uploaded"  # uploaded|processing|complete|failed|rejected

    # Per-processor statuses
    tagger_status: str = "pending"
    moderator_status: str = "pending"
    compressor_status: str = "pending"
    metadata_status: str = "pending"
    indexer_status: str = "pending"

    # AI results
    tags: list[TagResult] = Field(default_factory=list)
    primary_tag: Optional[str] = None
    confidence_score: Optional[float] = None
    moderation_labels: list[ModerationLabel] = Field(default_factory=list)
    is_safe: Optional[bool] = None
    rejection_reason: Optional[str] = None

    # Image metadata
    dimensions: Optional[Dimensions] = None
    exif_data: Optional[ExifData] = None
    color_palette: list[str] = Field(default_factory=list)  # hex colors

    # Timing
    uploaded_at: str = ""
    processed_at: Optional[str] = None
    processing_duration_ms: Optional[int] = None

    # TTL (Unix timestamp for DynamoDB TTL)
    expires_at: Optional[int] = None

    def model_dump_dynamo(self) -> dict[str, Any]:
        """Serialize for DynamoDB — converts nested Pydantic models to dicts."""
        data = self.model_dump(exclude_none=True)
        # Convert nested models to plain dicts for DynamoDB storage
        if "tags" in data:
            data["tags"] = [t if isinstance(t, dict) else t for t in data["tags"]]
        return data
