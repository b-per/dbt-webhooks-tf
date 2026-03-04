"""Tests for consumers/teams.py."""

import os
from unittest.mock import patch, MagicMock

from consumers.teams import handle


class TestPostRunSummary:
    @patch("consumers.teams.requests.post")
    def test_posts_adaptive_card(self, mock_post, make_route, sample_payload, sample_run_details):
        mock_post.return_value = MagicMock(status_code=200)

        route = make_route(consumer="teams", action="post_run_summary")
        env = {"TEAMS_WEBHOOK_URL": "https://outlook.webhook.office.com/test", "DBT_HOST": "cloud.getdbt.com"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "posted"
        body = mock_post.call_args[1]["json"]
        card_content = body["attachments"][0]["content"]
        assert card_content["type"] == "AdaptiveCard"
        # FactSet
        facts = card_content["body"][1]["facts"]
        fact_titles = [f["title"] for f in facts]
        assert "Job" in fact_titles
        assert "Duration" in fact_titles
        # Duration from run_details
        duration_fact = next(f for f in facts if f["title"] == "Duration")
        assert duration_fact["value"] == "2 minutes, 30 seconds"
        # OpenUrl action
        actions = card_content["actions"]
        assert actions[0]["type"] == "Action.OpenUrl"
        assert "runs/999" in actions[0]["url"]

    def test_missing_env_vars(self, make_route, sample_payload, sample_run_details):
        route = make_route(consumer="teams", action="post_run_summary")

        with patch.dict(os.environ, {}, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "not configured" in result["error"]
