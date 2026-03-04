"""Shared fixtures for webhook proxy tests."""

import sys
import os
from pathlib import Path

import pytest

# Make src/proxy importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "proxy"))


@pytest.fixture()
def sample_payload():
    return {
        "eventType": "job.run.completed",
        "accountId": 100,
        "data": {
            "jobId": 42,
            "runId": 999,
            "jobName": "Daily Build",
            "projectId": 10,
            "projectName": "Analytics",
            "environmentName": "Production",
            "runStatus": "Success",
        },
    }


@pytest.fixture()
def sample_run_details():
    return {
        "id": 999,
        "status": 10,
        "status_humanized": "Success",
        "duration_humanized": "2 minutes, 30 seconds",
        "cause": '{"merge_group_sha": "abc123", "pr_number": 42}',
    }


@pytest.fixture()
def make_route():
    from config import Route

    def _make(event_type="job.run.completed", job_ids=None, consumer="github", action="update_check_run"):
        return Route(
            event_type=event_type,
            job_ids=job_ids or [],
            consumer=consumer,
            action=action,
        )

    return _make


@pytest.fixture()
def sample_models():
    return [
        {
            "name": "orders",
            "alias": "orders",
            "uniqueId": "model.project.orders",
            "executeStartedAt": "2024-01-01T00:00:00Z",
            "executeCompletedAt": "2024-01-01T00:01:00Z",
            "executionTime": 60.0,
            "status": "success",
            "jobId": 42,
            "runId": 999,
        },
        {
            "name": "customers",
            "alias": "customers",
            "uniqueId": "model.project.customers",
            "executeStartedAt": "2024-01-01T00:00:00Z",
            "executeCompletedAt": "2024-01-01T00:02:00Z",
            "executionTime": 120.0,
            "status": "success",
            "jobId": 42,
            "runId": 999,
        },
    ]
