"""Model binding: presets, key storage, probe, and the CLI around them."""

import stat
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lamarin import paths, providers
from lamarin.cli import app
from lamarin.config import load, secret_source, set_secret
from lamarin.llm import LLM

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
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    return tmp_path


def test_presets_are_case_insensitive():
    lookup = providers.get("DeepSeek")
    assert lookup is not None and lookup.model == "deepseek-chat"
    local = providers.get(" OLLAMA ")
    assert local is not None and local.needs_key is False


def test_spec_fills_the_gaps_from_the_preset():
    spec = providers.spec("deepseek", model="deepseek-reasoner")
    assert spec.base_url == "https://api.deepseek.com/v1"
    assert spec.model == "deepseek-reasoner"
    assert spec.key_env == "DEEPSEEK_API_KEY"


def test_unknown_provider_keeps_what_was_typed():
    spec = providers.spec("my-endpoint", base_url="https://x.test/v1", model="m", key_env="K")
    assert (spec.name, spec.base_url, spec.model, spec.key_env) == (
        "my-endpoint",
        "https://x.test/v1",
        "m",
        "K",
    )


def test_set_secret_replaces_the_line_and_locks_the_file(env):
    set_secret("DEEPSEEK_API_KEY", "first")
    set_secret("OTHER", "keep")
    set_secret("DEEPSEEK_API_KEY", "second")
    text = paths.SECRETS_FILE.read_text()
    assert text.count("DEEPSEEK_API_KEY=") == 1
    assert "DEEPSEEK_API_KEY=second" in text
    assert "OTHER=keep" in text
    assert stat.S_IMODE(paths.SECRETS_FILE.stat().st_mode) == 0o600


def test_environment_wins_over_the_file(env, monkeypatch):
    set_secret("DEEPSEEK_API_KEY", "from-file")
    assert secret_source("DEEPSEEK_API_KEY") == "secrets.env"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "from-env")
    assert secret_source("DEEPSEEK_API_KEY") == "environment"


def test_model_set_then_show(env):
    assert runner.invoke(app, ["init", "--name", "Test", "--quick"]).exit_code == 0
    result = runner.invoke(
        app, ["model", "set", "-p", "deepseek", "--no-test"], catch_exceptions=False
    )
    assert result.exit_code == 0, result.stdout
    cfg = load()
    assert (cfg.llm.provider, cfg.llm.model) == ("deepseek", "deepseek-chat")
    shown = runner.invoke(app, ["model", "show"], catch_exceptions=False)
    assert "deepseek-chat" in shown.stdout
    assert "missing" in shown.stdout


def test_model_set_reads_a_key_from_stdin(env):
    result = runner.invoke(
        app,
        ["model", "set", "-p", "groq", "--key-stdin", "--no-test"],
        input="placeholder-key\n",
        catch_exceptions=False,
    )
    assert result.exit_code == 0, result.stdout
    assert "GROQ_API_KEY=placeholder-key" in paths.SECRETS_FILE.read_text()
    assert stat.S_IMODE(paths.SECRETS_FILE.stat().st_mode) == 0o600


def test_model_set_without_a_provider_on_a_pipe_fails(env):
    result = runner.invoke(app, ["model", "set"], catch_exceptions=False)
    assert result.exit_code == 2
    assert "name a provider" in result.stdout


def test_model_off(env):
    runner.invoke(app, ["model", "set", "-p", "deepseek", "--no-test"])
    result = runner.invoke(app, ["model", "off"], catch_exceptions=False)
    assert result.exit_code == 0
    assert load().llm.provider == "none"


def test_probe_reports_success(env, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "placeholder")
    spec = providers.spec("deepseek")

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": "ok"}}]}

    class Client:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

        def __enter__(self) -> "Client":
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def post(self, *args: object, **kwargs: object) -> Response:
            return Response()

    from lamarin.config import LLM as LLMConfig

    monkeypatch.setattr("lamarin.llm.httpx.Client", Client)
    llm = LLM(
        LLMConfig(
            provider=spec.name,
            base_url=spec.base_url,
            model=spec.model,
            api_key_env=spec.key_env,
        )
    )
    ok, detail = llm.probe()
    assert ok, detail
    assert "answered" in detail
