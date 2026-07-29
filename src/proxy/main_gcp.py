"""GCP Cloud Functions entry point."""

import json
import logging
import os

import functions_framework

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


@functions_framework.http
def main(request):
    from handler import handle_event

    raw_body = request.get_data()
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning("Request body is not valid JSON")
        return ("Invalid JSON body", 400, {"Content-Type": "application/json"})

    auth_header = request.headers.get("authorization", "")

    result = handle_event(payload=payload, raw_body=raw_body, auth_header=auth_header)
    return (
        result.get("body", ""),
        result.get("statusCode", 200),
        {"Content-Type": "application/json"},
    )
