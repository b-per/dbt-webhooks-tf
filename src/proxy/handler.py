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

# Consumers that read fields only available from the Admin API run details
# (github needs `cause` and `status_humanized`, teams needs `duration_humanized`).
# Everything else works off the webhook payload alone, so we skip the API call.
CONSUMERS_NEEDING_RUN_DETAILS = frozenset({"github", "teams"})


def verify_hmac(payload: bytes, signature: str, secret: str) -> bool:
    """Constant-time compare of the dbt Cloud webhook signature.

    Returns False for an empty secret or a non-ASCII signature rather than
    raising — the caller decides the status code.
    """
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    try:
        return hmac.compare_digest(expected, signature)
    except TypeError:
        # compare_digest rejects non-ASCII str; a malformed header is not a match.
        logger.warning("Signature header is not valid ASCII")
        return False


def handle_event(payload: dict, raw_body: bytes, auth_header: str) -> dict:
    hmac_secret = os.environ.get("DBT_WEBHOOK_HMAC_SECRET", "")
    if not hmac_secret:
        # Fail closed. An empty secret would make every signature forgeable,
        # since the expected digest would be computable by anyone.
        logger.error("DBT_WEBHOOK_HMAC_SECRET is not configured; rejecting request")
        return {"statusCode": 500, "body": "Proxy not configured"}

    if not verify_hmac(raw_body, auth_header, hmac_secret):
        return {"statusCode": 401, "body": "Invalid signature"}

    event_type = payload.get("eventType", "")
    data = payload.get("data") or {}
    job_id = data.get("jobId")
    run_id = data.get("runId")
    account_id = payload.get("accountId")

    routes = load_routes()
    matched = [r for r in routes if r.matches(event_type, job_id)]

    if not matched:
        logger.info("No matching routes for event_type=%s job_id=%s", event_type, job_id)
        return {"statusCode": 200, "body": "No matching routes"}

    run_details = {}
    if any(r.consumer in CONSUMERS_NEEDING_RUN_DETAILS for r in matched):
        run_details = _fetch_run_details(account_id, run_id)

    results = []
    for route in matched:
        handler = CONSUMER_HANDLERS.get(route.consumer)
        if not handler:
            logger.warning("Unknown consumer: %s", route.consumer)
            results.append({"error": f"Unknown consumer: {route.consumer}"})
            continue
        # Isolate consumers from each other. Without this, a failure in one
        # consumer aborts the batch and returns non-2xx, which makes dbt Cloud
        # retry the whole webhook — re-firing every consumer that already
        # succeeded (duplicate GitHub issues, duplicate Slack posts).
        try:
            results.append(handler(route=route, payload=payload, run_details=run_details))
        except Exception:
            logger.exception(
                "Consumer %s/%s raised for run_id=%s", route.consumer, route.action, run_id
            )
            results.append({"error": "Consumer raised", "consumer": route.consumer})

    return {"statusCode": 200, "body": json.dumps(results)}


def _fetch_run_details(account_id, run_id) -> dict:
    """Best-effort Admin API lookup.

    Consumers degrade to payload-only output when this fails; raising here would
    turn a transient API problem into a webhook retry loop.
    """
    if not account_id or not run_id:
        logger.warning(
            "Missing accountId/runId in payload (account_id=%s run_id=%s); "
            "skipping run details lookup",
            account_id,
            run_id,
        )
        return {}

    token = os.environ.get("DBT_API_TOKEN", "")
    if not token:
        logger.error("DBT_API_TOKEN not configured; skipping run details lookup")
        return {}

    try:
        return get_run_details(
            host=os.environ.get("DBT_HOST", "cloud.getdbt.com"),
            token=token,
            account_id=account_id,
            run_id=run_id,
        )
    except Exception:
        logger.exception("Could not fetch run details for run_id=%s", run_id)
        return {}
