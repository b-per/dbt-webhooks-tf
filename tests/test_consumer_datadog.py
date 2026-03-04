"""Tests for consumers/datadog.py."""

import os
from unittest.mock import patch, MagicMock

from consumers.datadog import handle


class TestSendModelInfo:
    @patch("consumers.datadog.get_model_info")
    @patch("consumers.datadog.requests.post")
    def test_sends_batch(self, mock_post, mock_models, make_route, sample_payload, sample_run_details, sample_models):
        mock_models.return_value = sample_models
        mock_post.return_value = MagicMock(status_code=202)

        route = make_route(consumer="datadog", action="send_model_info")
        env = {
            "DATADOG_API_KEY": "dd-key",
            "DATADOG_SITE": "datadoghq.com",
            "DBT_HOST": "cloud.getdbt.com",
            "DBT_API_TOKEN": "tok",
        }

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "sent"
        assert result["sent"] == 2
        # Verify Logs API payload format
        events = mock_post.call_args[1]["json"]
        assert len(events) == 2
        assert events[0]["ddsource"] == "dbt-cloud"
        assert "job_id:42" in events[0]["ddtags"]
        assert "run_id:999" in events[0]["ddtags"]
        assert events[0]["service"] == "dbt-cloud"

    @patch("consumers.datadog.get_model_info")
    @patch("consumers.datadog.requests.post")
    def test_api_error(self, mock_post, mock_models, make_route, sample_payload, sample_run_details, sample_models):
        mock_models.return_value = sample_models
        mock_post.return_value = MagicMock(status_code=403)

        route = make_route(consumer="datadog", action="send_model_info")
        env = {"DATADOG_API_KEY": "dd-key", "DBT_HOST": "cloud.getdbt.com", "DBT_API_TOKEN": "tok"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "403" in result["error"]

    def test_missing_env_vars(self, make_route, sample_payload, sample_run_details):
        route = make_route(consumer="datadog", action="send_model_info")

        with patch.dict(os.environ, {}, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "not configured" in result["error"]
