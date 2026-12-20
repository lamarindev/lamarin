"""CLI side of update and changelog, without touching the network."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from lamarin import paths, update
from lamarin.cli import app

runner = CliRunner()


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg = tmp_path / "cfg" / "lamarin"
    data = tmp_path / "data" / "lamarin"
    state = tmp_path / "state" / "lamarin"
    for key, value in {
        "CONFIG_DIR": cfg,
        "DATA_DIR": data,
        "STATE_DIR": state,
        "CONFIG_FILE": cfg / "config.toml",
        "SECRETS_FILE": cfg / "secrets.env",
        "PROFILE_DIR": cfg / "profiles",
        "DB_FILE": data / "lamarin.db",
        "LETTER_DIR": data / "letters",
        "LOG_FILE": state / "lamarin.log",
        "RATE_FILE": state / "rate.json",
    }.items():
        monkeypatch.setattr(paths, key, value)
    return tmp_path


def test_update_check_says_when_behind(env, monkeypatch):
    monkeypatch.setattr(
        update, "latest_cached", lambda **kwargs: update.Release("9.9.9", "", "big changes")
    )
    monkeypatch.setattr(update, "detect_install", lambda: update.Install("uv", "/x", ["uv"]))
    result = runner.invoke(app, ["update", "--check"], catch_exceptions=False)
    assert result.exit_code == 1
    assert "9.9.9" in result.stdout
    assert "big changes" in result.stdout
    assert "lamarin update" in result.stdout


def test_update_exits_clean_when_current(env, monkeypatch):
    monkeypatch.setattr(update, "latest_cached", lambda **kwargs: update.Release("0.0.1"))
    result = runner.invoke(app, ["update", "--check"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "is the latest" in result.stdout


def test_update_without_a_terminal_demands_yes(env, monkeypatch):
    monkeypatch.setattr(update, "latest_cached", lambda **kwargs: update.Release("9.9.9"))
    monkeypatch.setattr(update, "detect_install", lambda: update.Install("uv", "/x", ["uv"]))
    monkeypatch.setattr(update, "other_instance_running", lambda: 0)
    result = runner.invoke(app, ["update"], catch_exceptions=False)
    assert result.exit_code == 2
    assert "--yes" in result.stdout


def test_update_stops_when_another_run_is_active(env, monkeypatch):
    monkeypatch.setattr(update, "latest_cached", lambda **kwargs: update.Release("9.9.9"))
    monkeypatch.setattr(update, "detect_install", lambda: update.Install("uv", "/x", ["uv"]))
    monkeypatch.setattr(update, "other_instance_running", lambda: 4242)
    result = runner.invoke(app, ["update", "--yes"], catch_exceptions=False)
    assert result.exit_code == 1
    assert "4242" in result.stdout


def test_update_refuses_to_guess_an_editable_copy(env, monkeypatch):
    monkeypatch.setattr(update, "latest_cached", lambda **kwargs: update.Release("9.9.9"))
    monkeypatch.setattr(
        update, "detect_install", lambda: update.Install("editable", "/repo", ["git"])
    )
    result = runner.invoke(app, ["update", "--yes"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "git -C /repo pull" in result.stdout


def test_update_reports_cannot_reach_github(env, monkeypatch):
    monkeypatch.setattr(update, "latest_cached", lambda **kwargs: None)
    result = runner.invoke(app, ["update"], catch_exceptions=False)
    assert result.exit_code == 1
    assert "cannot reach github" in result.stdout


def test_changelog_local_empty(env):
    result = runner.invoke(app, ["changelog", "--local"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "no updates recorded" in result.stdout


def test_changelog_local_lists_history(env):
    update.log_update("0.1.0", "0.2.0", "uv", True)
    result = runner.invoke(app, ["changelog", "--local"], catch_exceptions=False)
    assert "0.1.0" in result.stdout
    assert "0.2.0" in result.stdout
