"""Update status must distinguish a known revision from an offline Pi."""

import subprocess
from unittest.mock import Mock

import pytest

from api import update_api
from dev_server import app

pytestmark = pytest.mark.integration
CURRENT = "a" * 40
LATEST = "b" * 40


@pytest.fixture
def repo(monkeypatch):
    outputs = {
        "fetch": "",
        "HEAD": CURRENT,
        "origin/main": LATEST,
        "log": "2026-12-31 12:00:00 -0800",
        "rev-list": "3",
        "merge-base": "",
    }

    def run(*args, **kwargs):
        del kwargs
        key = args[0]
        if key == "rev-parse":
            key = "HEAD" if "HEAD" in args[-1] else "origin/main"
        output = outputs[key]
        if output is None:
            return subprocess.CompletedProcess(args, 1, "", "unavailable")
        return subprocess.CompletedProcess(args, 0, output + "\n", "")

    monkeypatch.setattr(update_api, "_git", Mock(side_effect=run))
    return outputs


@pytest.mark.parametrize(
    ("key", "output"),
    [
        ("fetch", None),
        ("HEAD", None),
        ("HEAD", ""),
        ("origin/main", None),
        ("origin/main", "not a revision"),
        ("rev-list", None),
        ("rev-list", ""),
        ("rev-list", "-1"),
    ],
)
def test_unavailable_update_status_never_means_up_to_date(repo, key, output):
    repo[key] = output
    response = app.test_client().get("/api/update/status")
    assert response.status_code == 503
    assert response.json["error"]
    assert "update_available" not in response.json


def test_cached_status_compares_exact_revisions_without_fetching(repo):
    repo["fetch"] = None
    result = app.test_client().get("/api/update/status?cached=true")
    assert result.status_code == 200
    assert result.json["update_available"]
    assert result.json["commits_behind"] == 3
    assert result.json["current_revision"] == CURRENT
    assert result.json["latest_revision"] == LATEST
    assert result.json["current_date"] == "Dec 31, 2026"
    calls = [call.args for call in update_api._git.call_args_list]
    assert all(call[0] != "fetch" for call in calls)
    assert ("rev-list", "--count", f"{CURRENT}..{LATEST}") in calls


def test_matching_revisions_are_current(repo):
    repo.update({"origin/main": CURRENT, "rev-list": "0"})
    result = app.test_client().get("/api/update/status")
    assert result.status_code == 200
    assert not result.json["update_available"]
    assert result.json["current_commit"] == result.json["latest_commit"]


def test_update_check_timeout_is_distinct_from_no_updates(repo):
    update_api._git.side_effect = subprocess.TimeoutExpired("git", 30)
    result = app.test_client().get("/api/update/status")
    assert result.status_code == 504
    assert "update_available" not in result.json


@pytest.mark.parametrize("count", ["0", "2"])
def test_local_or_diverged_commits_are_neither_current_nor_upgradable(repo, count):
    repo.update({"rev-list": count, "merge-base": None})
    response = app.test_client().get("/api/update/status")
    assert response.status_code == 409
    assert "update_available" not in response.json
