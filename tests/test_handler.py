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

    def test_empty_secret_never_matches(self):
        """An empty secret makes the expected digest publicly computable."""
        payload = b'{"test": true}'
        forged = hmac.new(b"", payload, hashlib.sha256).hexdigest()
        assert verify_hmac(payload, forged, "") is False

    def test_empty_signature(self):
        assert verify_hmac(b"data", "", "secret") is False

    def test_non_ascii_signature_does_not_raise(self):
        """compare_digest rejects non-ASCII str; that must not become a 500."""
        assert verify_hmac(b"data", "sig-é", "secret") is False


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
        # github is in CONSUMERS_NEEDING_RUN_DETAILS, so the Admin API is called
        # and the result handed to the consumer.
        mock_run_details.return_value = {"id": 999}
        config = json.dumps({
            "routes": [
                {"event_type": "job.run.completed", "job_ids": [], "consumer": "github", "action": "update_check_run"}
            ]
        })
        body = json.dumps(sample_payload).encode()
        env = self._make_env(CONSUMER_CONFIG=config)
        mock_github = MagicMock(return_value={"status": "dispatched"})

        with patch.dict(os.environ, env, clear=True), \
             patch.dict(CONSUMER_HANDLERS, {"github": mock_github}):
            result = handle_event(sample_payload, body, self._sign(body))
            assert result["statusCode"] == 200
            mock_github.assert_called_once()
            call_kwargs = mock_github.call_args[1]
            assert call_kwargs["payload"] == sample_payload
            assert call_kwargs["run_details"] == {"id": 999}

    def test_missing_hmac_secret_returns_500(self, sample_payload):
        """Fail closed: without a secret every signature would be forgeable."""
        body = json.dumps(sample_payload).encode()
        env = self._make_env()
        del env["DBT_WEBHOOK_HMAC_SECRET"]
        with patch.dict(os.environ, env, clear=True):
            result = handle_event(sample_payload, body, self._sign(body))
            assert result["statusCode"] == 500

    @patch("handler.get_run_details")
    def test_run_details_not_fetched_when_no_consumer_needs_it(
        self, mock_run_details, sample_payload
    ):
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
            handle_event(sample_payload, body, self._sign(body))

        mock_run_details.assert_not_called()
        assert mock_slack.call_args[1]["run_details"] == {}

    @patch("handler.get_run_details")
    def test_run_details_failure_does_not_fail_request(self, mock_run_details, sample_payload):
        """A dbt Cloud API error must not turn into a webhook retry loop."""
        mock_run_details.side_effect = RuntimeError("502 Bad Gateway")
        config = json.dumps({
            "routes": [
                {"event_type": "job.run.completed", "job_ids": [], "consumer": "github", "action": "update_check_run"}
            ]
        })
        body = json.dumps(sample_payload).encode()
        env = self._make_env(CONSUMER_CONFIG=config)
        mock_github = MagicMock(return_value={"status": "dispatched"})

        with patch.dict(os.environ, env, clear=True), \
             patch.dict(CONSUMER_HANDLERS, {"github": mock_github}):
            result = handle_event(sample_payload, body, self._sign(body))

        assert result["statusCode"] == 200
        assert mock_github.call_args[1]["run_details"] == {}

    @patch("handler.get_run_details")
    def test_one_failing_consumer_does_not_abort_the_batch(
        self, mock_run_details, sample_payload
    ):
        """Returning non-2xx makes dbt Cloud retry and re-fire every consumer
        that already succeeded -- duplicate issues, duplicate Slack posts."""
        mock_run_details.return_value = {}
        config = json.dumps({
            "routes": [
                {"event_type": "job.run.completed", "job_ids": [], "consumer": "slack", "action": "post_run_summary"},
                {"event_type": "job.run.completed", "job_ids": [], "consumer": "teams", "action": "post_run_summary"},
            ]
        })
        body = json.dumps(sample_payload).encode()
        env = self._make_env(CONSUMER_CONFIG=config)
        mock_slack = MagicMock(side_effect=RuntimeError("connection reset"))
        mock_teams = MagicMock(return_value={"status": "posted"})

        with patch.dict(os.environ, env, clear=True), \
             patch.dict(CONSUMER_HANDLERS, {"slack": mock_slack, "teams": mock_teams}):
            result = handle_event(sample_payload, body, self._sign(body))

        assert result["statusCode"] == 200
        mock_teams.assert_called_once()
        assert any("error" in r for r in json.loads(result["body"]))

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
