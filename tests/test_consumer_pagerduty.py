"""Tests for consumers/pagerduty.py."""

import os
from unittest.mock import patch, MagicMock

from consumers.pagerduty import handle


class TestCreateIncident:
    @patch("consumers.pagerduty.requests.post")
    def test_creates_incident(self, mock_post, make_route, sample_payload, sample_run_details):
        mock_post.return_value = MagicMock(status_code=202)

        route = make_route(consumer="pagerduty", action="create_incident")
        env = {"PAGERDUTY_ROUTING_KEY": "pd-key", "DBT_HOST": "cloud.getdbt.com"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "created"
        body = mock_post.call_args[1]["json"]
        assert body["dedup_key"] == "dbt-cloud-run-999"
        assert body["payload"]["severity"] == "error"
        assert body["routing_key"] == "pd-key"
        assert len(body["links"]) == 1
        assert "runs/999" in body["links"][0]["href"]

    @patch("consumers.pagerduty.requests.post")
    def test_api_error(self, mock_post, make_route, sample_payload, sample_run_details):
        mock_post.return_value = MagicMock(status_code=500)

        route = make_route(consumer="pagerduty", action="create_incident")
        env = {"PAGERDUTY_ROUTING_KEY": "pd-key"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "500" in result["error"]

    def test_missing_env_vars(self, make_route, sample_payload, sample_run_details):
        route = make_route(consumer="pagerduty", action="create_incident")

        with patch.dict(os.environ, {}, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "not configured" in result["error"]
