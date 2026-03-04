"""dbt Cloud API client."""

import json
import logging

import requests

logger = logging.getLogger(__name__)


def get_run_details(host: str, token: str, account_id: int, run_id: int) -> dict:
    url = f"https://{host}/api/v2/accounts/{account_id}/runs/{run_id}/"
    headers = {
        "Authorization": f"Token {token}",
        "Content-Type": "application/json",
    }
    response = requests.get(url, headers=headers, timeout=10)
    response.raise_for_status()
    return response.json().get("data", {})


def parse_cause(run_details: dict) -> dict:
    """Parse JSON-encoded context from the cause field."""
    cause = run_details.get("cause", "")
    try:
        return json.loads(cause)
    except (json.JSONDecodeError, TypeError):
        pass
    start = cause.find("{")
    end = cause.rfind("}")
    if start != -1 and end != -1:
        try:
            return json.loads(cause[start : end + 1])
        except (json.JSONDecodeError, TypeError):
            pass
    logger.warning("Could not parse cause field: %s", cause)
    return {}
