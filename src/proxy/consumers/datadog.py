"""Datadog consumer — sends dbt Cloud model execution data to Datadog Logs."""

import json
import logging
import os

import requests

from config import Route
from dbt_cloud import get_model_info

logger = logging.getLogger(__name__)

# The Logs intake caps a single request at 1000 entries / 5MB.
BATCH_SIZE = 500


def handle(route: Route, payload: dict, run_details: dict) -> dict:
    """Handle Datadog consumer actions."""
    api_key = os.environ.get("DATADOG_API_KEY", "")
    site = os.environ.get("DATADOG_SITE", "datadoghq.com")

    if not api_key:
        logger.error("DATADOG_API_KEY not configured")
        return {"error": "Datadog not configured"}

    action = route.action
    data = payload.get("data") or {}
    job_id = data.get("jobId")
    run_id = data.get("runId")

    if action != "send_model_info":
        logger.warning("Unknown Datadog action: %s", action)
        return {"error": f"Unknown action: {action}"}

    dbt_host = os.environ.get("DBT_HOST", "cloud.getdbt.com")
    dbt_token = os.environ.get("DBT_API_TOKEN", "")
    if not dbt_token or not job_id or not run_id:
        logger.error("DBT_API_TOKEN, jobId or runId missing; cannot fetch model info")
        return {"error": "Discovery API lookup not possible"}

    models = get_model_info(host=dbt_host, token=dbt_token, job_id=job_id, run_id=run_id)

    if not models:
        logger.info("No models found for job_id=%s run_id=%s", job_id, run_id)
        return {"status": "no_models", "job_id": job_id, "run_id": run_id}

    events = []
    for model in models:
        # Copy rather than mutate — the same models may be routed elsewhere.
        enriched = {
            **model,
            "jobName": data.get("jobName", ""),
            "projectName": data.get("projectName", ""),
            "environmentName": data.get("environmentName", ""),
            "runStatus": data.get("runStatus", ""),
        }
        events.append(
            {
                "ddsource": "dbt-cloud",
                "ddtags": f"job_id:{job_id},run_id:{run_id}",
                "hostname": dbt_host,
                "service": "dbt-cloud",
                # `message` must be a string; the structured fields are sent
                # alongside it so they stay queryable as log attributes.
                "message": json.dumps(enriched),
                "dbt": enriched,
            }
        )

    url = f"https://http-intake.logs.{site}/api/v2/logs"
    headers = {"DD-API-KEY": api_key, "Content-Type": "application/json"}

    sent = 0
    for start in range(0, len(events), BATCH_SIZE):
        batch = events[start : start + BATCH_SIZE]
        response = requests.post(url, headers=headers, json=batch, timeout=30)
        if response.status_code not in (200, 202):
            logger.error("Datadog API error: %s %s", response.status_code, response.text)
            return {
                "error": f"Datadog API error: {response.status_code}",
                "consumer": "datadog",
                "sent": sent,
            }
        sent += len(batch)

    logger.info("Sent %d model events to Datadog for run_id=%s", sent, run_id)
    return {"status": "sent", "consumer": "datadog", "sent": sent}
