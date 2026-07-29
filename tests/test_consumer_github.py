"""Tests for consumers/github.py."""

import os
from unittest.mock import patch, MagicMock

from consumers.github import handle


class TestUpdateCheckRun:
    @patch("consumers.github.requests.post")
    @patch("consumers.github.parse_cause")
    def test_dispatches_workflow(self, mock_cause, mock_post, make_route, sample_payload, sample_run_details):
        mock_cause.return_value = {"merge_group_sha": "abc123"}
        mock_resp = MagicMock(status_code=204)
        mock_post.return_value = mock_resp

        route = make_route(consumer="github", action="update_check_run")
        env = {"GITHUB_TOKEN": "ghp_test", "GITHUB_REPO": "owner/repo", "DBT_HOST": "cloud.getdbt.com"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "dispatched"
        assert "dbt-cloud-update-check.yml" in result["workflow"]
        body = mock_post.call_args[1]["json"]
        assert body["inputs"]["sha"] == "abc123"
        assert body["inputs"]["status"] == "success"

    @patch("consumers.github.requests.post")
    @patch("consumers.github.parse_cause")
    def test_failure_status(self, mock_cause, mock_post, make_route, sample_payload, sample_run_details):
        mock_cause.return_value = {"merge_group_sha": "abc123"}
        mock_resp = MagicMock(status_code=204)
        mock_post.return_value = mock_resp
        sample_payload["data"]["runStatus"] = "Error"

        route = make_route(consumer="github", action="update_check_run")
        env = {"GITHUB_TOKEN": "ghp_test", "GITHUB_REPO": "owner/repo"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        body = mock_post.call_args[1]["json"]
        assert body["inputs"]["status"] == "failure"

    @patch("consumers.github.requests.post")
    @patch("consumers.github.parse_cause")
    def test_skips_dispatch_without_merge_group_sha(
        self, mock_cause, mock_post, make_route, sample_payload, sample_run_details
    ):
        """Dispatching with an empty sha only produces a confusing failure in
        the downstream workflow, which cannot address a check run without one."""
        mock_cause.return_value = {}

        route = make_route(consumer="github", action="update_check_run")
        env = {"GITHUB_TOKEN": "ghp_test", "GITHUB_REPO": "owner/repo"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "skipped"
        mock_post.assert_not_called()


class TestCreateFailureIssue:
    @patch("consumers.github.requests.post")
    def test_dispatches_issue_workflow(self, mock_post, make_route, sample_payload, sample_run_details):
        mock_resp = MagicMock(status_code=204)
        mock_post.return_value = mock_resp

        route = make_route(consumer="github", action="create_failure_issue")
        env = {"GITHUB_TOKEN": "ghp_test", "GITHUB_REPO": "owner/repo"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert result["status"] == "dispatched"
        body = mock_post.call_args[1]["json"]
        assert body["inputs"]["job_name"] == "Daily Build"
        assert body["inputs"]["error_message"] == "Success"


class TestEdgeCases:
    def test_unknown_action(self, make_route, sample_payload, sample_run_details):
        route = make_route(consumer="github", action="nonexistent")
        env = {"GITHUB_TOKEN": "ghp_test", "GITHUB_REPO": "owner/repo"}

        with patch.dict(os.environ, env, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "Unknown action" in result["error"]

    def test_missing_env_vars(self, make_route, sample_payload, sample_run_details):
        route = make_route(consumer="github", action="update_check_run")

        with patch.dict(os.environ, {}, clear=True):
            result = handle(route=route, payload=sample_payload, run_details=sample_run_details)

        assert "error" in result
        assert "not configured" in result["error"]
