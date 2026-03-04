"""Azure Functions entry point."""

import json
import logging

import azure.functions as func

app = func.FunctionApp()
logger = logging.getLogger(__name__)


@app.route(route="webhook", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def webhook(req: func.HttpRequest) -> func.HttpResponse:
    from handler import handle_event

    raw_body = req.get_body()
    payload = json.loads(raw_body)
    auth_header = req.headers.get("authorization", "")

    result = handle_event(payload=payload, raw_body=raw_body, auth_header=auth_header)
    return func.HttpResponse(
        body=result.get("body", ""),
        status_code=result.get("statusCode", 200),
        headers={"Content-Type": "application/json"},
    )
