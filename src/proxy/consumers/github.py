"""GitHub consumer — triggers workflow_dispatch events."""

import json
import logging
import os

import requests

from dbt_cloud import parse_cause

logger = logging.getLogger(__name__)


def handle(route: object, payload: dict, run_details: dict) -> dict:
    """Handle GitHub consumer actions."""
    github_token = os.environ.get("GITHUB_TOKEN", "")
    github_repo = os.environ.get("GITHUB_REPO", "")  # "owner/repo"

    if not github_token or not github_repo:
        logger.error("GITHUB_TOKEN or GITHUB_REPO not configured")
        return {"error": "GitHub not configured"}

    action = route.action
    event_type = payload.get("eventType", "")
    data = payload.get("data", {})
    cause_data = parse_cause(run_details)

    if action == "update_check_run":
        workflow_file = os.environ.get("GITHUB_WORKFLOW_UPDATE_CHECK", "dbt-cloud-update-check.yml")
        inputs = {
            "sha": cause_data.get("merge_group_sha", ""),
            "status": "success" if data.get("runStatus") == "Success" else "failure",
            "job_name": data.get("jobName", ""),
            "run_id": str(data.get("runId", "")),
            "run_url": f"https://{os.environ.get('DBT_HOST', 'cloud.getdbt.com')}/deploy/{payload.get('accountId')}/projects/{data.get('projectId')}/runs/{data.get('runId')}/",
        }
    elif action == "create_failure_issue":
        workflow_file = os.environ.get("GITHUB_WORKFLOW_CREATE_ISSUE", "dbt-cloud-create-issue.yml")
        inputs = {
            "run_id": str(data.get("runId", "")),
            "job_name": data.get("jobName", ""),
            "project_name": data.get("projectName", ""),
            "environment_name": data.get("environmentName", ""),
            "run_url": f"https://{os.environ.get('DBT_HOST', 'cloud.getdbt.com')}/deploy/{payload.get('accountId')}/projects/{data.get('projectId')}/runs/{data.get('runId')}/",
            "error_message": run_details.get("status_humanized", "Unknown error"),
        }
    else:
        logger.warning("Unknown action: %s", action)
        return {"error": f"Unknown action: {action}"}

    url = f"https://api.github.com/repos/{github_repo}/actions/workflows/{workflow_file}/dispatches"
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    body = {
        "ref": os.environ.get("GITHUB_DISPATCH_REF", "main"),
        "inputs": inputs,
    }

    response = requests.post(url, headers=headers, json=body, timeout=10)
    if response.status_code == 204:
        logger.info("Dispatched workflow %s with inputs %s", workflow_file, json.dumps(inputs))
        return {"status": "dispatched", "workflow": workflow_file}
    else:
        logger.error("Failed to dispatch workflow: %s %s", response.status_code, response.text)
        return {"error": f"Dispatch failed: {response.status_code}"}
