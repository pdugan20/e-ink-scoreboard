"""Update status must distinguish a known revision from an offline Pi."""

import subprocess
from unittest.mock import Mock

import pytest

from api import auth, update_api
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

    monkeypatch.setattr(update_api, "RUNNING_REVISION", CURRENT, raising=False)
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


def test_checkout_alone_does_not_mean_the_web_service_updated(repo):
    repo.update({"HEAD": LATEST, "rev-list": "0"})
    response = app.test_client().get("/api/update/status?cached=true")
    assert response.json["update_available"]
    assert response.json["restart_pending"]
    assert response.json["running_revision"] == CURRENT
    assert response.json["current_revision"] == LATEST


@pytest.fixture
def updater(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "PASSWORD_FILE", tmp_path / "absent")
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(update_api, "_run_upgrade", run)
    return run


def apply(target=LATEST):
    return app.test_client().post("/api/update/apply", json={"target_revision": target})


def test_no_restart_or_success_when_checkout_did_not_advance(updater):
    result = apply()
    assert result.status_code == 500
    assert "error" in result.json
    assert updater.call_count == 1


def test_changed_update_target_requires_a_new_check(updater):
    assert apply("c" * 40).status_code == 409
    updater.assert_not_called()


def test_no_update_is_not_a_successful_upgrade(repo, updater):
    repo["origin/main"] = CURRENT
    assert apply(CURRENT).status_code == 409
    updater.assert_not_called()


def test_restart_is_last_and_is_not_itself_proof_of_success(repo, updater):
    def run(command, **kwargs):
        if command[0] == "/bin/bash":
            repo["HEAD"] = LATEST
        return subprocess.CompletedProcess(command, 0, "", "")

    updater.side_effect = run
    response = apply()
    assert response.status_code == 202
    assert response.json["status"] == "restarting"
    assert response.json["target_revision"] == LATEST
    upgrade, restart = [call.args[0] for call in updater.call_args_list]
    assert upgrade[-3:] == ["--web", LATEST, CURRENT]
    assert restart[-2:] == ["restart", "sports-server.service"]


def test_failed_verification_never_restarts_the_server(updater):
    updater.return_value = subprocess.CompletedProcess([], 1, "", "failed")
    result = apply()
    assert result.status_code == 500
    assert "error" in result.json
    assert updater.call_count == 1


def test_failed_server_restart_can_be_retried_without_another_commit(repo, updater):
    repo.update({"HEAD": LATEST, "rev-list": "0"})
    updater.side_effect = [
        subprocess.CompletedProcess([], 0, "", ""),
        subprocess.CompletedProcess([], 1, "", ""),
    ]
    assert apply().status_code == 500
    assert updater.call_count == 2
    assert (
        app.test_client().get("/api/update/status?cached=true").json["restart_pending"]
    )


def test_second_web_upgrade_cannot_race_the_first(updater):
    with update_api._upgrade_lock:
        assert apply().status_code == 409
    updater.assert_not_called()


def test_missing_startup_version_is_an_error(repo, monkeypatch):
    monkeypatch.setattr(update_api, "RUNNING_REVISION", None)
    assert app.test_client().get("/api/update/status?cached=true").status_code == 503


def test_timeout_stops_just_the_upgrade_process_group_before_unlock(
    repo, monkeypatch, tmp_path
):
    monkeypatch.setattr(auth, "PASSWORD_FILE", tmp_path / "absent")
    timeout = subprocess.TimeoutExpired("upgrade", 300)
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=timeout))
    process = Mock(pid=54321)
    process.wait.side_effect = [timeout, 0]
    launch = Mock(return_value=process)
    monkeypatch.setattr(subprocess, "Popen", launch)
    stop = Mock()
    monkeypatch.setattr(update_api.os, "killpg", stop)
    assert apply().status_code == 504
    stop.assert_called_once_with(process.pid, 9)
    assert launch.call_args.kwargs["start_new_session"]
    assert process.wait.call_count == 2
    assert not update_api._upgrade_lock.locked()


def test_browser_system_dependency_needs_local_setup(updater):
    updater.return_value = subprocess.CompletedProcess([], 15)
    result = apply()
    assert result.status_code == 409
    assert "scripts/upgrade.sh" in result.json["error"]
    assert updater.call_count == 1
