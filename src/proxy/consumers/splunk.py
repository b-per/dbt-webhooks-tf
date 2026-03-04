"""Splunk consumer — sends dbt Cloud model execution data to Splunk HEC."""

import logging
import os

import requests

from dbt_cloud import get_model_info

logger = logging.getLogger(__name__)


def _send_to_splunk(hec_url: str, hec_token: str, events: list[dict], source: str) -> dict:
    """Send events to Splunk HTTP Event Collector."""
    headers = {
        "Authorization": f"Splunk {hec_token}",
        "Content-Type": "application/json",
    }

    sent = 0
    failed = 0
    for event in events:
        payload = {
            "event": event,
            "sourcetype": "_json",
            "source": source,
        }
        response = requests.post(hec_url, headers=headers, json=payload, timeout=10)
        if response.status_code == 200:
            sent += 1
        else:
            failed += 1
            logger.error("Splunk HEC error: %s %s", response.status_code, response.text)

    return {"sent": sent, "failed": failed}


def handle(route: object, payload: dict, run_details: dict) -> dict:
    """Handle Splunk consumer actions."""
    splunk_hec_url = os.environ.get("SPLUNK_HEC_URL", "")
    splunk_hec_token = os.environ.get("SPLUNK_HEC_TOKEN", "")

    if not splunk_hec_url or not splunk_hec_token:
        logger.error("SPLUNK_HEC_URL or SPLUNK_HEC_TOKEN not configured")
        return {"error": "Splunk not configured"}

    action = route.action
    data = payload.get("data", {})
    job_id = data.get("jobId", 0)
    run_id = data.get("runId", 0)

    if action == "send_model_info":
        dbt_host = os.environ.get("DBT_HOST", "cloud.getdbt.com")
        dbt_token = os.environ.get("DBT_API_TOKEN", "")

        models = get_model_info(
            host=dbt_host,
            token=dbt_token,
            job_id=job_id,
            run_id=run_id,
        )

        if not models:
            logger.info("No models found for job_id=%s run_id=%s", job_id, run_id)
            return {"status": "no_models", "job_id": job_id, "run_id": run_id}

        # Enrich each model event with job/run context
        events = []
        for model in models:
            model["jobName"] = data.get("jobName", "")
            model["projectName"] = data.get("projectName", "")
            model["environmentName"] = data.get("environmentName", "")
            model["runStatus"] = data.get("runStatus", "")
            events.append(model)

        source = f"dbt-cloud:job:{job_id}:run:{run_id}"
        result = _send_to_splunk(splunk_hec_url, splunk_hec_token, events, source)
        logger.info(
            "Sent %d model events to Splunk (failed: %d) for run_id=%s",
            result["sent"],
            result["failed"],
            run_id,
        )
        return {"status": "sent", "consumer": "splunk", **result}

    else:
        logger.warning("Unknown Splunk action: %s", action)
        return {"error": f"Unknown action: {action}"}
