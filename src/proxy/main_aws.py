"""AWS Lambda entry point."""

import base64
import json
import logging
import os

import boto3

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

_secrets_client = None
_secrets_loaded = False


def _load_secrets():
    global _secrets_client, _secrets_loaded
    if _secrets_loaded:
        return
    secret_arn = os.environ.get("SECRET_ARN", "")
    if secret_arn:
        if _secrets_client is None:
            _secrets_client = boto3.client("secretsmanager")
        resp = _secrets_client.get_secret_value(SecretId=secret_arn)
        for key, value in json.loads(resp["SecretString"]).items():
            # setdefault so an explicit env var still wins over the secret.
            os.environ.setdefault(key, value)
    # Only mark as loaded once we got through without raising, so a transient
    # Secrets Manager error is retried on the next invocation instead of
    # leaving the container permanently unconfigured.
    _secrets_loaded = True


def handler(event, context):
    _load_secrets()
    from handler import handle_event

    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body)
    elif isinstance(body, str):
        body = body.encode("utf-8")

    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning("Request body is not valid JSON")
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": "Invalid JSON body",
        }

    # API Gateway v2 lower-cases header names.
    auth_header = (event.get("headers") or {}).get("authorization", "")

    result = handle_event(payload=payload, raw_body=body, auth_header=auth_header)
    return {
        "statusCode": result.get("statusCode", 200),
        "headers": {"Content-Type": "application/json"},
        "body": result.get("body", ""),
    }
