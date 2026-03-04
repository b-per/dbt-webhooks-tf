"""Tests for consumers/splunk.py."""

import os
from unittest.mock import patch, MagicMock

from consumers.splunk import handle


class TestSendModelInfo:
    @patch("consumers.splunk.get_model_info")
    @patch("consumers.splunk.requests.post")
    def test_sends_events(self, mock_post, mock_models, make_route, sample_payload, sample_run_details, sample_models):
        mock_models.return_value = sample_models
        mock_post.return_value = MagicMock(status_code=200)

        route = make_route(consumer="splunk", action="send_model_info")
        env = {
            "SPLUNK_HEC_URL": "https://splunk:8088/services/collector",
            "SPLUNK_HEC_TOKEN": "hec-tok",
            "DBT_HOST": "cloud.getdbt.com",
            "DBT_API_TOKEN": "tok",
        }

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "sent"
        assert result["sent"] == 2
        assert result["failed"] == 0
        # Verify HEC format
        payload = mock_post.call_args_list[0][1]["json"]
        assert "event" in payload
        assert payload["sourcetype"] == "_json"
        assert "source" in payload

    @patch("consumers.splunk.get_model_info")
    def test_no_models(self, mock_models, make_route, sample_payload, sample_run_details):
        mock_models.return_value = []
        route = make_route(consumer="splunk", action="send_model_info")
        env = {
            "SPLUNK_HEC_URL": "https://splunk:8088/services/collector",
            "SPLUNK_HEC_TOKEN": "hec-tok",
            "DBT_HOST": "cloud.getdbt.com",
            "DBT_API_TOKEN": "tok",
        }

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "no_models"

    @patch("consumers.splunk.get_model_info")
    @patch("consumers.splunk.requests.post")
    def test_mixed_hec_responses(self, mock_post, mock_models, make_route, sample_payload, sample_run_details, sample_models):
        mock_models.return_value = sample_models
        mock_post.side_effect = [
            MagicMock(status_code=200),
            MagicMock(status_code=500, text="Server Error"),
        ]

        route = make_route(consumer="splunk", action="send_model_info")
        env = {
            "SPLUNK_HEC_URL": "https://splunk:8088/services/collector",
            "SPLUNK_HEC_TOKEN": "hec-tok",
            "DBT_HOST": "cloud.getdbt.com",
            "DBT_API_TOKEN": "tok",
        }

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["sent"] == 1
        assert result["failed"] == 1

    def test_missing_env_vars(self, make_route, sample_payload, sample_run_details):
        route = make_route(consumer="splunk", action="send_model_info")

        with patch.dict(os.environ, {}, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "not configured" in result["error"]
