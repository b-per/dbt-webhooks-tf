"""Webhook proxy entry point."""

import hashlib
import hmac
import json
import logging
import os

from config import load_routes
from dbt_cloud import get_run_details
from consumers.github import handle as handle_github
from consumers.splunk import handle as handle_splunk
from consumers.datadog import handle as handle_datadog
from consumers.pagerduty import handle as handle_pagerduty
from consumers.slack import handle as handle_slack
from consumers.teams import handle as handle_teams

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

CONSUMER_HANDLERS = {
    "github": handle_github,
    "splunk": handle_splunk,
    "datadog": handle_datadog,
    "pagerduty": handle_pagerduty,
    "slack": handle_slack,
    "teams": handle_teams,
}


def verify_hmac(payload: bytes, signature: str, secret: str) -> bool:
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def handle_event(payload: dict, raw_body: bytes, auth_header: str) -> dict:
    hmac_secret = os.environ.get("DBT_WEBHOOK_HMAC_SECRET", "")
    if not verify_hmac(raw_body, auth_header, hmac_secret):
        return {"statusCode": 401, "body": "Invalid signature"}

    event_type = payload.get("eventType", "")
    job_id = payload.get("data", {}).get("jobId", 0)
    run_id = payload.get("data", {}).get("runId", 0)

    routes = load_routes()
    matched = [r for r in routes if r.matches(event_type, job_id)]

    if not matched:
        logger.info("No matching routes for event_type=%s job_id=%s", event_type, job_id)
        return {"statusCode": 200, "body": "No matching routes"}

    dbt_host = os.environ.get("DBT_HOST", "cloud.getdbt.com")
    dbt_token = os.environ.get("DBT_API_TOKEN", "")
    account_id = payload.get("accountId", 0)

    run_details = get_run_details(
        host=dbt_host,
        token=dbt_token,
        account_id=account_id,
        run_id=run_id,
    )

    results = []
    for route in matched:
        handler = CONSUMER_HANDLERS.get(route.consumer)
        if handler:
            result = handler(route=route, payload=payload, run_details=run_details)
            results.append(result)
        else:
            logger.warning("Unknown consumer: %s", route.consumer)

    return {"statusCode": 200, "body": json.dumps(results)}
