"""Tests for consumers/slack.py."""

import os
from unittest.mock import patch, MagicMock

from consumers.slack import handle


class TestPostRunSummary:
    @patch("consumers.slack.requests.post")
    def test_posts_block_kit(self, mock_post, make_route, sample_payload, sample_run_details):
        mock_post.return_value = MagicMock(status_code=200)

        route = make_route(consumer="slack", action="post_run_summary")
        env = {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/test", "DBT_HOST": "cloud.getdbt.com"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "posted"
        body = mock_post.call_args[1]["json"]
        blocks = body["blocks"]
        assert blocks[0]["type"] == "header"
        assert blocks[1]["type"] == "section"
        assert len(blocks[1]["fields"]) == 4
        assert blocks[2]["type"] == "actions"
        assert "button" in blocks[2]["elements"][0]["type"]

    @patch("consumers.slack.requests.post")
    def test_success_emoji(self, mock_post, make_route, sample_payload, sample_run_details):
        mock_post.return_value = MagicMock(status_code=200)
        route = make_route(consumer="slack", action="post_run_summary")
        env = {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/test"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        header_text = mock_post.call_args[1]["json"]["blocks"][0]["text"]["text"]
        assert ":white_check_mark:" in header_text

    @patch("consumers.slack.requests.post")
    def test_error_emoji(self, mock_post, make_route, sample_payload, sample_run_details):
        mock_post.return_value = MagicMock(status_code=200)
        sample_payload["data"]["runStatus"] = "Error"
        route = make_route(consumer="slack", action="post_run_summary")
        env = {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/test"}

        with patch.dict(os.environ, env, clear=True):
            handle(route=route, payload=sample_payload, run_details=sample_run_details)

        header_text = mock_post.call_args[1]["json"]["blocks"][0]["text"]["text"]
        assert ":x:" in header_text

    def test_missing_env_vars(self, make_route, sample_payload, sample_run_details):
        route = make_route(consumer="slack", action="post_run_summary")

        with patch.dict(os.environ, {}, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "not configured" in result["error"]
