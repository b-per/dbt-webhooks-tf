"""Datadog consumer — sends dbt Cloud model execution data to Datadog Logs."""

import logging
import os

import requests

from dbt_cloud import get_model_info

logger = logging.getLogger(__name__)


def handle(route: object, payload: dict, run_details: dict) -> dict:
    """Handle Datadog consumer actions."""
    api_key = os.environ.get("DATADOG_API_KEY", "")
    site = os.environ.get("DATADOG_SITE", "datadoghq.com")

    if not api_key:
        logger.error("DATADOG_API_KEY not configured")
        return {"error": "Datadog not configured"}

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

        events = []
        for model in models:
            model["jobName"] = data.get("jobName", "")
            model["projectName"] = data.get("projectName", "")
            model["environmentName"] = data.get("environmentName", "")
            model["runStatus"] = data.get("runStatus", "")
            events.append({
                "ddsource": "dbt-cloud",
                "ddtags": f"job_id:{job_id},run_id:{run_id}",
                "hostname": dbt_host,
                "service": "dbt-cloud",
                "message": model,
            })

        url = f"https://http-intake.logs.{site}/api/v2/logs"
        headers = {
            "DD-API-KEY": api_key,
            "Content-Type": "application/json",
        }

        response = requests.post(url, headers=headers, json=events, timeout=10)
        if response.status_code in (200, 202):
            logger.info(
                "Sent %d model events to Datadog for run_id=%s", len(events), run_id
            )
            return {"status": "sent", "consumer": "datadog", "sent": len(events)}
        else:
            logger.error("Datadog API error: %s %s", response.status_code, response.text)
            return {"error": f"Datadog API error: {response.status_code}"}

    else:
        logger.warning("Unknown Datadog action: %s", action)
        return {"error": f"Unknown action: {action}"}
