"""Tests for config.py — Route matching and load_routes."""

import json
import os
from unittest.mock import patch

from config import Route, load_routes


class TestRouteMatches:
    def test_correct_event_type(self, make_route):
        route = make_route(event_type="job.run.completed")
        assert route.matches("job.run.completed", 1) is True

    def test_wrong_event_type(self, make_route):
        route = make_route(event_type="job.run.completed")
        assert route.matches("job.run.started", 1) is False

    def test_empty_job_ids_matches_all(self, make_route):
        route = make_route(job_ids=[])
        assert route.matches("job.run.completed", 999) is True

    def test_specific_job_ids_match(self, make_route):
        route = make_route(job_ids=[10, 20, 30])
        assert route.matches("job.run.completed", 20) is True

    def test_non_matching_job_id(self, make_route):
        route = make_route(job_ids=[10, 20, 30])
        assert route.matches("job.run.completed", 50) is False


class TestLoadRoutes:
    def test_valid_json(self):
        config = json.dumps({
            "routes": [
                {"event_type": "job.run.completed", "job_ids": [1], "consumer": "slack", "action": "post_run_summary"}
            ]
        })
        with patch.dict(os.environ, {"CONSUMER_CONFIG": config}):
            routes = load_routes()
            assert len(routes) == 1
            assert routes[0].consumer == "slack"
            assert routes[0].job_ids == [1]

    def test_empty_routes(self):
        with patch.dict(os.environ, {"CONSUMER_CONFIG": '{"routes": []}'}):
            routes = load_routes()
            assert routes == []

    def test_missing_env_var(self):
        with patch.dict(os.environ, {}, clear=True):
            routes = load_routes()
            assert routes == []

    def test_invalid_json_does_not_raise(self):
        with patch.dict(os.environ, {"CONSUMER_CONFIG": "not json{"}):
            assert load_routes() == []

    def test_unknown_keys_are_ignored(self):
        """Additive config from a newer Terraform module must not hard-fail an
        older proxy build."""
        config = json.dumps({
            "routes": [{
                "event_type": "job.run.completed",
                "job_ids": [],
                "consumer": "slack",
                "action": "post_run_summary",
                "some_future_field": "x",
            }]
        })
        with patch.dict(os.environ, {"CONSUMER_CONFIG": config}):
            routes = load_routes()
            assert len(routes) == 1
            assert routes[0].consumer == "slack"

    def test_malformed_entry_is_skipped(self):
        config = json.dumps({
            "routes": [
                {"event_type": "job.run.completed"},
                {"event_type": "job.run.errored", "job_ids": [], "consumer": "slack", "action": "post_run_summary"},
            ]
        })
        with patch.dict(os.environ, {"CONSUMER_CONFIG": config}):
            routes = load_routes()
            assert len(routes) == 1
            assert routes[0].event_type == "job.run.errored"


class TestRouteMatchesMissingJobId:
    def test_none_job_id_does_not_match_scoped_route(self, make_route):
        """A payload with no jobId must not match a job-scoped route."""
        route = make_route(job_ids=[10])
        assert route.matches("job.run.completed", None) is False

    def test_none_job_id_matches_catch_all_route(self, make_route):
        route = make_route(job_ids=[])
        assert route.matches("job.run.completed", None) is True
