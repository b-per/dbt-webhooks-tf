"""Slack consumer — posts run summaries via incoming webhook."""

import logging
import os

import requests

from config import Route

logger = logging.getLogger(__name__)


def handle(route: Route, payload: dict, run_details: dict) -> dict:
    """Handle Slack consumer actions."""
    webhook_url = os.environ.get("SLACK_WEBHOOK_URL", "")

    if not webhook_url:
        logger.error("SLACK_WEBHOOK_URL not configured")
        return {"error": "Slack not configured"}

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
        status_emoji = ":white_check_mark:" if run_status == "Success" else ":x:"

        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"{status_emoji} dbt Cloud Run {run_status}",
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Job:*\n{data.get('jobName', 'N/A')}"},
                    {"type": "mrkdwn", "text": f"*Project:*\n{data.get('projectName', 'N/A')}"},
                    {"type": "mrkdwn", "text": f"*Environment:*\n{data.get('environmentName', 'N/A')}"},
                    {"type": "mrkdwn", "text": f"*Run ID:*\n{run_id}"},
                ],
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "View Run in dbt Cloud"},
                        "url": run_url,
                    }
                ],
            },
        ]

        message = {"blocks": blocks}
        response = requests.post(webhook_url, json=message, timeout=10)
        if response.status_code == 200:
            logger.info("Posted Slack message for run_id=%s", run_id)
            return {"status": "posted", "consumer": "slack", "run_id": run_id}
        else:
            logger.error("Slack webhook error: %s %s", response.status_code, response.text)
            return {"error": f"Slack webhook error: {response.status_code}"}

    else:
        logger.warning("Unknown Slack action: %s", action)
        return {"error": f"Unknown action: {action}"}
