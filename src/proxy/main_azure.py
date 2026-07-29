"""Azure Functions entry point."""

import json
import logging
import os

import azure.functions as func

app = func.FunctionApp()
logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


@app.route(route="webhook", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def webhook(req: func.HttpRequest) -> func.HttpResponse:
    from handler import handle_event

    raw_body = req.get_body()
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning("Request body is not valid JSON")
        return func.HttpResponse(
            body="Invalid JSON body",
            status_code=400,
            headers={"Content-Type": "application/json"},
        )

    auth_header = req.headers.get("authorization", "")

    result = handle_event(payload=payload, raw_body=raw_body, auth_header=auth_header)
    return func.HttpResponse(
        body=result.get("body", ""),
        status_code=result.get("statusCode", 200),
        headers={"Content-Type": "application/json"},
    )
