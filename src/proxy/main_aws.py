"""AWS Lambda entry point."""

import json
import logging
import os

import boto3

logger = logging.getLogger(__name__)

_secrets_client = None
_secrets_cache = None


def _load_secrets():
    global _secrets_client, _secrets_cache
    if _secrets_cache is not None:
        return
    _secrets_client = boto3.client("secretsmanager")
    secret_arn = os.environ.get("SECRET_ARN", "")
    if secret_arn:
        resp = _secrets_client.get_secret_value(SecretId=secret_arn)
        secrets = json.loads(resp["SecretString"])
        for key, value in secrets.items():
            os.environ.setdefault(key, value)
    _secrets_cache = True


def handler(event, context):
    _load_secrets()
    from handler import handle_event

    body = event.get("body", "")
    if event.get("isBase64Encoded"):
        import base64
        body = base64.b64decode(body)
    else:
        body = body.encode("utf-8") if isinstance(body, str) else body

    payload = json.loads(body)
    auth_header = event.get("headers", {}).get("authorization", "")

    result = handle_event(payload=payload, raw_body=body, auth_header=auth_header)
    return {
        "statusCode": result.get("statusCode", 200),
        "headers": {"Content-Type": "application/json"},
        "body": result.get("body", ""),
    }
