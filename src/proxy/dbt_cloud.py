"""dbt Cloud API client."""

import json
import logging

import requests

logger = logging.getLogger(__name__)

DISCOVERY_API_URL = "https://metadata.{host}/graphql"

MODEL_INFO_QUERY = """
query JobModelInfo($jobId: BigInt!, $runId: BigInt) {
    job(id: $jobId, runId: $runId) {
        models {
            name
            alias
            uniqueId
            executeStartedAt
            executeCompletedAt
            executionTime
            status
            jobId
            runId
        }
    }
}
"""


def get_run_details(host: str, token: str, account_id: int, run_id: int) -> dict:
    url = f"https://{host}/api/v2/accounts/{account_id}/runs/{run_id}/"
    headers = {
        "Authorization": f"Token {token}",
        "Content-Type": "application/json",
    }
    response = requests.get(url, headers=headers, timeout=10)
    response.raise_for_status()
    return response.json().get("data", {})


def get_model_info(host: str, token: str, job_id: int, run_id: int) -> list[dict]:
    """Fetch model execution info from dbt Cloud Discovery API."""
    url = DISCOVERY_API_URL.format(host=host)
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    body = {
        "query": MODEL_INFO_QUERY,
        "variables": {"jobId": job_id, "runId": run_id},
    }

    response = requests.post(url, headers=headers, json=body, timeout=30)
    response.raise_for_status()

    data = response.json().get("data", {})
    return data.get("job", {}).get("models", [])


def parse_cause(run_details: dict) -> dict:
    """Parse JSON-encoded context from the cause field."""
    cause = run_details.get("cause") or ""
    if not isinstance(cause, str):
        logger.warning("Unexpected cause field type: %s", type(cause).__name__)
        return {}
    # The cause is free text that may be pure JSON, or prose with an embedded
    # JSON object (the merge-queue action writes the latter).
    candidates = [cause]
    start = cause.find("{")
    end = cause.rfind("}")
    if start != -1 and end > start:
        candidates.append(cause[start : end + 1])

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed

    logger.warning("Could not parse cause field: %s", cause)
    return {}
