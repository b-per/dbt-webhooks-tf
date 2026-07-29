"""PagerDuty consumer — creates incidents via PagerDuty Events API v2."""

import logging
import os

import requests

from config import Route

logger = logging.getLogger(__name__)

EVENTS_API_URL = "https://events.pagerduty.com/v2/enqueue"


def handle(route: Route, payload: dict, run_details: dict) -> dict:
    """Handle PagerDuty consumer actions."""
    routing_key = os.environ.get("PAGERDUTY_ROUTING_KEY", "")

    if not routing_key:
        logger.error("PAGERDUTY_ROUTING_KEY not configured")
        return {"error": "PagerDuty not configured"}

    action = route.action
    data = payload.get("data") or {}
    run_id = data.get("runId", 0)
    account_id = payload.get("accountId", 0)

    if action == "create_incident":
        dbt_host = os.environ.get("DBT_HOST", "cloud.getdbt.com")
        run_url = (
            f"https://{dbt_host}/deploy/{account_id}"
            f"/projects/{data.get('projectId')}/runs/{run_id}/"
        )

        event_payload = {
            "routing_key": routing_key,
            "event_action": "trigger",
            "dedup_key": f"dbt-cloud-run-{run_id}",
            "payload": {
                "summary": (
                    f"dbt Cloud run {run_id} failed: "
                    f"{data.get('jobName', 'Unknown job')} "
                    f"in {data.get('environmentName', 'Unknown env')}"
                ),
                "severity": "error",
                "source": f"dbt-cloud:{dbt_host}",
                "component": data.get("jobName", ""),
                "group": data.get("projectName", ""),
                "custom_details": {
                    "run_id": run_id,
                    "job_name": data.get("jobName", ""),
                    "project_name": data.get("projectName", ""),
                    "environment_name": data.get("environmentName", ""),
                    "run_status": data.get("runStatus", ""),
                    "run_url": run_url,
                },
            },
            "links": [{"href": run_url, "text": "View run in dbt Cloud"}],
        }

        response = requests.post(EVENTS_API_URL, json=event_payload, timeout=10)
        if response.status_code == 202:
            logger.info("Created PagerDuty incident for run_id=%s", run_id)
            return {"status": "created", "consumer": "pagerduty", "run_id": run_id}
        else:
            logger.error(
                "PagerDuty API error: %s %s", response.status_code, response.text
            )
            return {"error": f"PagerDuty API error: {response.status_code}"}

    else:
        logger.warning("Unknown PagerDuty action: %s", action)
        return {"error": f"Unknown action: {action}"}
