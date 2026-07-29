"""Tests for dbt_cloud.py — API clients and cause parsing."""

from unittest.mock import patch, MagicMock

from dbt_cloud import get_run_details, get_model_info, parse_cause


class TestGetRunDetails:
    @patch("dbt_cloud.requests.get")
    def test_returns_data(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"data": {"id": 999, "status": 10}}
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        result = get_run_details("cloud.getdbt.com", "tok123", 100, 999)

        assert result == {"id": 999, "status": 10}
        mock_get.assert_called_once()
        url = mock_get.call_args[0][0]
        assert "/accounts/100/runs/999/" in url
        assert mock_get.call_args[1]["headers"]["Authorization"] == "Token tok123"


class TestGetModelInfo:
    @patch("dbt_cloud.requests.post")
    def test_returns_models(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "data": {"job": {"models": [{"name": "orders"}]}}
        }
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        result = get_model_info("cloud.getdbt.com", "tok123", 42, 999)

        assert result == [{"name": "orders"}]
        body = mock_post.call_args[1]["json"]
        assert body["variables"]["jobId"] == 42
        assert body["variables"]["runId"] == 999
        assert "Bearer tok123" in mock_post.call_args[1]["headers"]["Authorization"]


class TestParseCause:
    def test_valid_json(self):
        details = {"cause": '{"pr_number": 42}'}
        assert parse_cause(details) == {"pr_number": 42}

    def test_nested_json_in_string(self):
        details = {"cause": 'Triggered by PR {"pr_number": 42} in repo'}
        assert parse_cause(details) == {"pr_number": 42}

    def test_unparseable(self):
        details = {"cause": "Manual trigger by user"}
        assert parse_cause(details) == {}

    def test_empty_cause(self):
        details = {"cause": ""}
        assert parse_cause(details) == {}

    def test_missing_cause(self):
        assert parse_cause({}) == {}

    def test_none_cause(self):
        assert parse_cause({"cause": None}) == {}

    def test_non_string_cause(self):
        assert parse_cause({"cause": 12345}) == {}

    def test_json_scalar_cause_is_not_a_dict(self):
        """json.loads("42") returns an int; consumers call .get() on the result."""
        assert parse_cause({"cause": "42"}) == {}
