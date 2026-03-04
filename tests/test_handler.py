"""Tests for handler.py — HMAC verification and event dispatch."""

import hashlib
import hmac
import json
import os
from unittest.mock import patch, MagicMock

from handler import verify_hmac, handle_event, CONSUMER_HANDLERS


class TestVerifyHmac:
    def test_valid_signature(self):
        secret = "my-secret"
        payload = b'{"test": true}'
        sig = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        assert verify_hmac(payload, sig, secret) is True

    def test_invalid_signature(self):
        assert verify_hmac(b"data", "badsig", "secret") is False


class TestHandleEvent:
    def _make_env(self, **overrides):
        base = {
            "DBT_WEBHOOK_HMAC_SECRET": "secret",
            "DBT_HOST": "cloud.getdbt.com",
            "DBT_API_TOKEN": "tok",
            "CONSUMER_CONFIG": json.dumps({"routes": []}),
        }
        base.update(overrides)
        return base

    def _sign(self, body: bytes, secret: str = "secret") -> str:
        return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    def test_invalid_hmac_returns_401(self, sample_payload):
        env = self._make_env()
        with patch.dict(os.environ, env, clear=True):
            result = handle_event(sample_payload, b"raw", "bad-sig")
            assert result["statusCode"] == 401

    def test_no_matching_routes_returns_200(self, sample_payload):
        body = json.dumps(sample_payload).encode()
        env = self._make_env()
        with patch.dict(os.environ, env, clear=True):
            result = handle_event(sample_payload, body, self._sign(body))
            assert result["statusCode"] == 200
            assert "No matching routes" in result["body"]

    @patch("handler.get_run_details")
    def test_matched_route_dispatches(self, mock_run_details, sample_payload):
        mock_run_details.return_value = {"id": 999}
        config = json.dumps({
            "routes": [
                {"event_type": "job.run.completed", "job_ids": [], "consumer": "slack", "action": "post_run_summary"}
            ]
        })
        body = json.dumps(sample_payload).encode()
        env = self._make_env(CONSUMER_CONFIG=config)
        mock_slack = MagicMock(return_value={"status": "posted"})

        with patch.dict(os.environ, env, clear=True), \
             patch.dict(CONSUMER_HANDLERS, {"slack": mock_slack}):
            result = handle_event(sample_payload, body, self._sign(body))
            assert result["statusCode"] == 200
            mock_slack.assert_called_once()
            call_kwargs = mock_slack.call_args[1]
            assert call_kwargs["payload"] == sample_payload
            assert call_kwargs["run_details"] == {"id": 999}

    @patch("handler.get_run_details")
    def test_multiple_routes(self, mock_run_details, sample_payload):
        mock_run_details.return_value = {}
        config = json.dumps({
            "routes": [
                {"event_type": "job.run.completed", "job_ids": [], "consumer": "slack", "action": "post_run_summary"},
                {"event_type": "job.run.completed", "job_ids": [], "consumer": "teams", "action": "post_run_summary"},
            ]
        })
        body = json.dumps(sample_payload).encode()
        env = self._make_env(CONSUMER_CONFIG=config)
        mock_slack = MagicMock(return_value={"status": "posted"})
        mock_teams = MagicMock(return_value={"status": "posted"})

        with patch.dict(os.environ, env, clear=True), \
             patch.dict(CONSUMER_HANDLERS, {"slack": mock_slack, "teams": mock_teams}):
            result = handle_event(sample_payload, body, self._sign(body))
            assert result["statusCode"] == 200
            mock_slack.assert_called_once()
            mock_teams.assert_called_once()
