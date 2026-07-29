"""Tests for consumers/splunk.py."""

import json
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

        # Both models go in a single HEC request as newline-delimited JSON.
        # One request per model does not fit in a function timeout once a
        # project has a few hundred models.
        assert mock_post.call_count == 1
        lines = mock_post.call_args[1]["data"].split("\n")
        assert len(lines) == 2
        first = json.loads(lines[0])
        assert first["sourcetype"] == "_json"
        assert "source" in first
        assert first["event"]["name"] == "orders"
        # Enrichment must not mutate the caller's model dicts.
        assert first["event"]["jobName"] == "Daily Build"
        assert sample_models[0].get("jobName") is None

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

    @patch("consumers.splunk.BATCH_SIZE", 1)
    @patch("consumers.splunk.get_model_info")
    @patch("consumers.splunk.requests.post")
    def test_mixed_hec_responses(self, mock_post, mock_models, make_route, sample_payload, sample_run_details, sample_models):
        """A failing batch is counted without aborting the remaining batches."""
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

    @patch("consumers.splunk.BATCH_SIZE", 2)
    @patch("consumers.splunk.get_model_info")
    @patch("consumers.splunk.requests.post")
    def test_batches_large_model_sets(self, mock_post, mock_models, make_route, sample_payload, sample_run_details):
        mock_models.return_value = [{"name": f"model_{i}"} for i in range(5)]
        mock_post.return_value = MagicMock(status_code=200)

        route = make_route(consumer="splunk", action="send_model_info")
        env = {
            "SPLUNK_HEC_URL": "https://splunk:8088/services/collector",
            "SPLUNK_HEC_TOKEN": "hec-tok",
            "DBT_API_TOKEN": "tok",
        }

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["sent"] == 5
        assert mock_post.call_count == 3  # ceil(5 / 2)

    def test_missing_env_vars(self, make_route, sample_payload, sample_run_details):
        route = make_route(consumer="splunk", action="send_model_info")

        with patch.dict(os.environ, {}, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "not configured" in result["error"]
