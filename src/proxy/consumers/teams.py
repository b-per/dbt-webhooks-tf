"""Microsoft Teams consumer — posts run summaries via incoming webhook."""

import logging
import os

import requests

from config import Route

logger = logging.getLogger(__name__)


def handle(route: Route, payload: dict, run_details: dict) -> dict:
    """Handle MS Teams consumer actions."""
    webhook_url = os.environ.get("TEAMS_WEBHOOK_URL", "")

    if not webhook_url:
        logger.error("TEAMS_WEBHOOK_URL not configured")
        return {"error": "Teams not configured"}

    action = route.action
    data = payload.get("data") or {}
    run_id = data.get("runId", 0)
    account_id = payload.get("accountId", 0)

    if action == "post_run_summary":
        dbt_host = os.environ.get("DBT_HOST", "cloud.getdbt.com")
        run_url = (
            f"https://{dbt_host}/deploy/{account_id}"
            f"/projects/{data.get('projectId')}/runs/{run_id}/"
        )

        run_status = data.get("runStatus", "Unknown")
        duration = run_details.get("duration_humanized", "N/A")
        error_message = run_details.get("status_humanized", "N/A")

        card = {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                        "type": "AdaptiveCard",
                        "version": "1.4",
                        "body": [
                            {
                                "type": "TextBlock",
                                "size": "Medium",
                                "weight": "Bolder",
                                "text": f"dbt Cloud Run {run_status}",
                            },
                            {
                                "type": "FactSet",
                                "facts": [
                                    {"title": "Job", "value": data.get("jobName", "N/A")},
                                    {"title": "Project", "value": data.get("projectName", "N/A")},
                                    {"title": "Environment", "value": data.get("environmentName", "N/A")},
                                    {"title": "Run ID", "value": str(run_id)},
                                    {"title": "Duration", "value": duration},
                                    {"title": "Status", "value": error_message},
                                ],
                            },
                        ],
                        "actions": [
                            {
                                "type": "Action.OpenUrl",
                                "title": "View Run in dbt Cloud",
                                "url": run_url,
                            }
                        ],
                    },
                }
            ],
        }

        response = requests.post(webhook_url, json=card, timeout=10)
        if response.status_code in (200, 202):
            logger.info("Posted Teams message for run_id=%s", run_id)
            return {"status": "posted", "consumer": "teams", "run_id": run_id}
        else:
            logger.error("Teams webhook error: %s %s", response.status_code, response.text)
            return {"error": f"Teams webhook error: {response.status_code}"}

    else:
        logger.warning("Unknown Teams action: %s", action)
        return {"error": f"Unknown action: {action}"}
