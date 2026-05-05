"""
authorizer — API Gateway REQUEST Lambda authorizer

Validates the X-API-Key header against a JSON map stored in SSM Parameter Store.
SSM parameter format: {"key_id_1": "api_key_value_1", "key_id_2": "api_key_value_2"}

Returns an IAM policy document allowing or denying the request.
The key_id is passed in the authorizer context so upload_handler can record it.
"""

from __future__ import annotations

import json
import logging
import os
import traceback
from functools import lru_cache

import boto3

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

SSM_PARAMETER = os.environ["API_KEY_SSM_PARAMETER"]
_ssm = boto3.client("ssm")


def handler(event: dict, context: object) -> dict:
    try:
        return _authorize(event)
    except Exception as exc:
        logger.error("Authorizer error: %s\n%s", exc, traceback.format_exc())
        # Deny on any unexpected error — fail closed
        return _policy("Deny", event.get("methodArn", "*"), None)


def _authorize(event: dict) -> dict:
    headers = event.get("headers") or {}

    # API Gateway normalizes headers to lowercase for REQUEST authorizers
    token = headers.get("x-api-key") or headers.get("X-API-Key") or ""

    if not token:
        logger.warning("Request missing X-API-Key header")
        return _policy("Deny", event.get("methodArn", "*"), None)

    valid_keys = _get_valid_keys()
    key_id = None

    for kid, key_value in valid_keys.items():
        if key_value == token:
            key_id = kid
            break

    if key_id:
        logger.info("Authorized key_id=%s", key_id)
        return _policy("Allow", event.get("methodArn", "*"), key_id)
    else:
        logger.warning("Invalid API key presented")
        return _policy("Deny", event.get("methodArn", "*"), None)


@lru_cache(maxsize=1)
def _get_valid_keys() -> dict:
    """Fetch API keys from SSM. Cached per Lambda container (warm invocations reuse this)."""
    try:
        response = _ssm.get_parameter(Name=SSM_PARAMETER, WithDecryption=True)
        return json.loads(response["Parameter"]["Value"])
    except Exception as e:
        logger.error("Failed to load API keys from SSM %s: %s", SSM_PARAMETER, e)
        return {}


def _policy(effect: str, method_arn: str, key_id: str | None) -> dict:
    # Build a wildcard ARN covering all methods in the same API stage
    # arn:aws:execute-api:region:account:api-id/stage/METHOD/resource
    try:
        parts = method_arn.split(":")
        api_gateway_arn = ":".join(parts[:6])
        stage_base = "/".join(api_gateway_arn.split("/")[:2])
        resource_arn = f"{stage_base}/*/*"
    except Exception:
        resource_arn = method_arn

    policy: dict = {
        "principalId": key_id or "anonymous",
        "policyDocument": {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Action": "execute-api:Invoke",
                    "Effect": effect,
                    "Resource": resource_arn,
                }
            ],
        },
    }

    if key_id:
        policy["context"] = {"key_id": key_id}

    return policy
