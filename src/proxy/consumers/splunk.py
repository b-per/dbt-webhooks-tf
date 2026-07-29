"""Splunk consumer — sends dbt Cloud model execution data to Splunk HEC."""

import json
import logging
import os

import requests

from config import Route
from dbt_cloud import get_model_info

logger = logging.getLogger(__name__)

# HEC accepts many events per request as concatenated JSON objects. Batching
# matters: one request per model does not fit in a function timeout once a
# project has a few hundred models.
BATCH_SIZE = 100


def _send_to_splunk(hec_url: str, hec_token: str, events: list[dict], source: str) -> dict:
    """Send events to Splunk HTTP Event Collector in batches."""
    headers = {
        "Authorization": f"Splunk {hec_token}",
        "Content-Type": "application/json",
    }

    sent = 0
    failed = 0
    for start in range(0, len(events), BATCH_SIZE):
        batch = events[start : start + BATCH_SIZE]
        body = "\n".join(
            json.dumps({"event": event, "sourcetype": "_json", "source": source})
            for event in batch
        )
        response = requests.post(hec_url, headers=headers, data=body, timeout=30)
        if response.status_code == 200:
            sent += len(batch)
        else:
            failed += len(batch)
            logger.error("Splunk HEC error: %s %s", response.status_code, response.text)

    return {"sent": sent, "failed": failed}


def handle(route: Route, payload: dict, run_details: dict) -> dict:
    """Handle Splunk consumer actions."""
    splunk_hec_url = os.environ.get("SPLUNK_HEC_URL", "")
    splunk_hec_token = os.environ.get("SPLUNK_HEC_TOKEN", "")

    if not splunk_hec_url or not splunk_hec_token:
        logger.error("SPLUNK_HEC_URL or SPLUNK_HEC_TOKEN not configured")
        return {"error": "Splunk not configured"}

    action = route.action
    data = payload.get("data") or {}
    job_id = data.get("jobId")
    run_id = data.get("runId")

    if action != "send_model_info":
        logger.warning("Unknown Splunk action: %s", action)
        return {"error": f"Unknown action: {action}"}

    dbt_token = os.environ.get("DBT_API_TOKEN", "")
    if not dbt_token or not job_id or not run_id:
        logger.error("DBT_API_TOKEN, jobId or runId missing; cannot fetch model info")
        return {"error": "Discovery API lookup not possible"}

    models = get_model_info(
        host=os.environ.get("DBT_HOST", "cloud.getdbt.com"),
        token=dbt_token,
        job_id=job_id,
        run_id=run_id,
    )

    if not models:
        logger.info("No models found for job_id=%s run_id=%s", job_id, run_id)
        return {"status": "no_models", "job_id": job_id, "run_id": run_id}

    # Enrich each model event with job/run context. Copy rather than mutate —
    # the caller may route the same models to another consumer.
    events = [
        {
            **model,
            "jobName": data.get("jobName", ""),
            "projectName": data.get("projectName", ""),
            "environmentName": data.get("environmentName", ""),
            "runStatus": data.get("runStatus", ""),
        }
        for model in models
    ]

    source = f"dbt-cloud:job:{job_id}:run:{run_id}"
    result = _send_to_splunk(splunk_hec_url, splunk_hec_token, events, source)
    logger.info(
        "Sent %d model events to Splunk (failed: %d) for run_id=%s",
        result["sent"],
        result["failed"],
        run_id,
    )
    return {"status": "sent", "consumer": "splunk", **result}
