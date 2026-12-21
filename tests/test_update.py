"""Version checks, installer detection, and the upgrade log."""

import json
import sys
from pathlib import Path

import pytest

from lamarin import paths, update


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    state = tmp_path / "state" / "lamarin"
    monkeypatch.setattr(paths, "STATE_DIR", state)
    monkeypatch.setattr(paths, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(paths, "ensure", lambda: state.mkdir(parents=True, exist_ok=True))
    return tmp_path


def test_parse_version_handles_prefix_and_suffix():
    assert update.parse_version("v1.2.3") == (1, 2, 3)
    assert update.parse_version("0.2.0-rc1") == (0, 2, 0)
    assert update.parse_version("0.10.0") > update.parse_version("0.9.9")
    assert update.parse_version("") == (0,)


def test_newer():
    assert update.newer("0.2.0", "0.1.9")
    assert not update.newer("0.1.0", "0.1.0")
    assert not update.newer("0.1.0", "0.2.0")


def test_latest_cached_asks_once_a_day(env, monkeypatch):
    calls = []

    def fake(timeout=0):
        calls.append(timeout)
        return update.Release("9.9.9", "https://example.test", "notes", "release")

    monkeypatch.setattr(update, "fetch_latest", fake)
    first = update.latest_cached()
    second = update.latest_cached()
    assert first is not None and first.version == "9.9.9"
    assert second is not None and second.version == "9.9.9"
    assert len(calls) == 1
    update.latest_cached(force=True)
    assert len(calls) == 2


def test_latest_cached_falls_back_to_the_last_answer(env, monkeypatch):
    monkeypatch.setattr(update, "fetch_latest", lambda timeout=0: update.Release("9.9.9"))
    update.latest_cached()
    monkeypatch.setattr(update, "fetch_latest", lambda timeout=0: None)
    stale = update.latest_cached(force=True)
    assert stale is not None and stale.version == "9.9.9"


def test_fetch_latest_reads_the_release(env, monkeypatch):
    class Response:
        status_code = 200

        def json(self) -> dict:
            return {"tag_name": "v0.3.0", "html_url": "u", "body": "changes"}

        text = ""

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def get(self, url, headers=None):
            return Response()

    monkeypatch.setattr(update, "_client", lambda timeout: Client())
    release = update.fetch_latest()
    assert release is not None
    assert release.version == "0.3.0"
    assert release.notes == "changes"


def test_fetch_latest_falls_back_to_pyproject(env, monkeypatch):
    class Missing:
        status_code = 404
        text = ""

        def json(self) -> dict:
            return {}

    class Raw:
        status_code = 200
        text = '[project]\nversion = "0.4.0"\n'

        def json(self) -> dict:
            return {}

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def get(self, url, headers=None):
            return Raw() if "raw.githubusercontent" in url else Missing()

    monkeypatch.setattr(update, "_client", lambda timeout: Client())
    release = update.fetch_latest()
    assert release is not None
    assert release.version == "0.4.0"
    assert release.source == "pyproject"


class Dist:
    def __init__(self, base: str, direct: dict | None = None) -> None:
        self.base = base
        self.direct = direct

    def locate_file(self, name: str) -> Path:
        return Path(self.base) / name

    def read_text(self, name: str) -> str | None:
        return json.dumps(self.direct) if self.direct else None


def test_detect_install_uv(env, monkeypatch):
    import importlib.metadata

    monkeypatch.setattr(
        importlib.metadata,
        "distribution",
        lambda name: Dist("/home/u/.local/share/uv/tools/lamarin/lib/python3.12/site-packages"),
    )
    install = update.detect_install()
    assert install.method == "uv"
    assert install.command[:4] == ["uv", "tool", "install", "--force"]
    assert install.command[-1].startswith("git+")


def test_detect_install_pipx(env, monkeypatch):
    import importlib.metadata

    monkeypatch.setattr(
        importlib.metadata,
        "distribution",
        lambda name: Dist("/home/u/.local/pipx/venvs/lamarin/lib/python3.12/site-packages"),
    )
    assert update.detect_install().method == "pipx"


def test_detect_install_editable(env, monkeypatch):
    import importlib.metadata

    direct = {"url": "/home/u/Projects/lamarin", "dir_info": {"editable": True}}
    monkeypatch.setattr(
        importlib.metadata,
        "distribution",
        lambda name: Dist("/home/u/Projects/lamarin/src", direct),
    )
    install = update.detect_install()
    assert install.method == "editable"
    assert install.command == ["git", "-C", "/home/u/Projects/lamarin", "pull"]


def test_detect_install_without_the_package(env, monkeypatch):
    import importlib.metadata

    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "distribution", missing)
    assert update.detect_install().method == "unknown"


def test_upgrade_pins_the_release_tag(env, monkeypatch):
    seen = {}

    class Result:
        returncode = 0
        stdout = "installed"
        stderr = ""

    def fake_run(command, **kwargs):
        seen["command"] = command
        return Result()

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    install = update.Install("uv", "/x", ["uv", "tool", "install", "--force", "git+old@main"])
    ok, output = update.upgrade(install, "0.2.0")
    assert ok
    assert output == "installed"
    assert seen["command"][-1] == "git+https://github.com/lamarindev/lamarin@v0.2.0"


def test_editable_upgrade_refuses_to_guess(env):
    install = update.Install("editable", "/repo", ["git", "-C", "/repo", "pull"])
    ok, output = update.upgrade(install, "0.2.0")
    assert not ok
    assert "checkout" in output


def test_history_round_trip(env):
    update.log_update("0.1.0", "0.2.0", "uv", True)
    rows = update.history()
    assert rows[-1]["from"] == "0.1.0"
    assert rows[-1]["to"] == "0.2.0"
    assert rows[-1]["ok"] is True


def test_notice_is_silent_on_a_pipe(env, monkeypatch):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert update.notice() == ""


def test_notice_names_the_new_version(env, monkeypatch):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(update, "latest_cached", lambda: update.Release("9.9.9"))
    assert "9.9.9" in update.notice()
    assert "lamarin update" in update.notice()


def test_fetch_latest_survives_a_broken_client(env, monkeypatch):
    def broken_client(timeout):
        raise ImportError("Using SOCKS proxy, but the 'socksio' package is not installed.")

    monkeypatch.setattr(update, "_client", broken_client)
    assert update.fetch_latest() is None
    assert update.fetch_releases() == []


def test_notice_swallows_a_failed_check(env, monkeypatch):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    def broken():
        raise ImportError("Using SOCKS proxy, but the 'socksio' package is not installed.")

    monkeypatch.setattr(update, "latest_cached", broken)
    assert update.notice() == ""


def test_other_instance_ignores_itself(env):
    paths.ensure()
    (paths.STATE_DIR / "running.pid").write_text(str(__import__("os").getpid()))
    assert update.other_instance_running() == 0
