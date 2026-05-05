from __future__ import annotations

import os
import logging
from decimal import Decimal
from typing import Any, Optional

import boto3
from boto3.dynamodb.conditions import Key, Attr
from botocore.exceptions import ClientError

from models import ImageRecord

logger = logging.getLogger(__name__)

_dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "us-east-1"))
_image_table = _dynamodb.Table(os.environ["DYNAMODB_TABLE"])
_search_table = _dynamodb.Table(os.environ["SEARCH_INDEX_TABLE"])


def _deserialize(item: dict) -> dict:
    """Convert Decimal (DynamoDB number type) back to float/int."""
    out = {}
    for k, v in item.items():
        if isinstance(v, Decimal):
            out[k] = float(v) if "." in str(v) else int(v)
        elif isinstance(v, dict):
            out[k] = _deserialize(v)
        elif isinstance(v, list):
            out[k] = [_deserialize(i) if isinstance(i, dict) else (float(i) if isinstance(i, Decimal) else i) for i in v]
        else:
            out[k] = v
    return out


def get_image(image_id: str, version: str = "v1") -> Optional[ImageRecord]:
    response = _image_table.get_item(Key={"image_id": image_id, "version": version})
    item = response.get("Item")
    if not item:
        return None
    return ImageRecord(**_deserialize(item))


def put_image(record: ImageRecord) -> None:
    _image_table.put_item(Item=record.model_dump(exclude_none=True))


def update_image(image_id: str, version: str = "v1", **fields: Any) -> None:
    """Atomic UpdateItem — only touches the specified fields."""
    if not fields:
        return

    expr_parts = []
    attr_names: dict[str, str] = {}
    attr_values: dict[str, Any] = {}

    for i, (key, value) in enumerate(fields.items()):
        placeholder = f"#f{i}"
        value_placeholder = f":v{i}"
        expr_parts.append(f"{placeholder} = {value_placeholder}")
        attr_names[placeholder] = key
        attr_values[value_placeholder] = value

    _image_table.update_item(
        Key={"image_id": image_id, "version": version},
        UpdateExpression="SET " + ", ".join(expr_parts),
        ExpressionAttributeNames=attr_names,
        ExpressionAttributeValues=attr_values,
    )


def set_status(image_id: str, status: str, version: str = "v1") -> None:
    update_image(image_id, version, status=status)


def set_status_if_processing(image_id: str, status: str, version: str = "v1") -> bool:
    """Update status only if current status is 'processing'. Returns True on success."""
    try:
        _image_table.update_item(
            Key={"image_id": image_id, "version": version},
            UpdateExpression="SET #s = :new_status",
            ConditionExpression="#s = :processing",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":new_status": status, ":processing": "processing"},
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def transition_to_processing(image_id: str, version: str = "v1") -> None:
    """Set status=processing if currently uploaded. Idempotent — ignores race condition."""
    try:
        _image_table.update_item(
            Key={"image_id": image_id, "version": version},
            UpdateExpression="SET #s = :processing",
            ConditionExpression="#s = :uploaded",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":processing": "processing", ":uploaded": "uploaded"},
        )
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def query_by_status(status: str, limit: int = 20, last_key: Optional[dict] = None) -> tuple[list[ImageRecord], Optional[dict]]:
    kwargs: dict[str, Any] = {
        "IndexName": "by_status",
        "KeyConditionExpression": Key("status").eq(status),
        "Limit": limit,
        "ScanIndexForward": False,  # newest first
    }
    if last_key:
        kwargs["ExclusiveStartKey"] = last_key

    response = _image_table.query(**kwargs)
    items = [ImageRecord(**_deserialize(i)) for i in response.get("Items", [])]
    return items, response.get("LastEvaluatedKey")


def query_by_tag(tag: str, min_confidence: float = 0.75, limit: int = 20) -> list[str]:
    """Return image_ids from search_index for a given tag label."""
    response = _search_table.query(
        KeyConditionExpression=Key("tag_label").eq(tag),
        FilterExpression=Attr("confidence").gte(Decimal(str(min_confidence))),
        Limit=limit * 3,  # over-fetch since confidence filter reduces results
    )
    return [item["image_id"] for item in response.get("Items", [])][:limit]


def write_search_index_entries(image_id: str, tags: list[dict]) -> None:
    """Batch-write one search_index row per tag with confidence > 0.75."""
    with _search_table.batch_writer() as batch:
        for tag in tags:
            if tag.get("confidence", 0) > 75:
                batch.put_item(Item={
                    "tag_label": tag["label"].lower(),
                    "image_id": image_id,
                    "confidence": Decimal(str(round(tag["confidence"], 2))),
                    "display_label": tag["label"],
                })
