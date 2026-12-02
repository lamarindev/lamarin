"""CLI commands run through CliRunner, in the same process so coverage picks them up.

XDG directories point at tmp_path, so the real database is never touched.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lamarin import paths
from lamarin.cli import app
from lamarin.models import Job
from lamarin.store import Store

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


def invoke(*args: str):
    return runner.invoke(app, list(args), catch_exceptions=False)


def seed() -> Job:
    job = Job(
        portal="kalibrr",
        external_id="abc123",
        title="Backend Engineer",
        company="PT Contoh",
        url="https://www.kalibrr.com/jobs/1",
        location="Jakarta",
        description="python sql postgres",
        score=74,
        notes=["title match: backend"],
    )
    with Store() as store:
        store.upsert(job)
        store.score(job)
    return job


def test_help_mentions_tui(env):
    result = invoke("--help")
    assert result.exit_code == 0
    assert "TUI" in result.stdout


def test_no_args_on_a_pipe_prints_help(env):
    result = invoke()
    assert result.exit_code == 0
    assert "Usage" in result.stdout


def test_portals_lists_every_portal(env):
    result = invoke("portals")
    assert result.exit_code == 0
    for name in ("kalibrr", "glints", "dealls", "jobstreet", "linkedin", "ats"):
        assert name in result.stdout


def test_init_quickstart_writes_config(env):
    result = invoke("init", "--name", "Test Name", "--email", "nama@contoh.id", "--quick")
    assert result.exit_code == 0, result.stdout
    assert "nama@contoh.id" in paths.CONFIG_FILE.read_text()


def test_config_show_and_path(env):
    invoke("init", "--name", "Test Name", "--email", "nama@contoh.id", "--quick")
    assert invoke("config", "show").exit_code == 0
    path = invoke("config", "path")
    assert path.exit_code == 0
    assert "config.toml" in path.stdout


def test_answer_set_then_list(env):
    assert invoke("answer", "set", "notice period", "1 month").exit_code == 0
    assert "notice period" in invoke("answer", "list").stdout


def test_ats_add_list_rm(env):
    assert invoke("ats", "add", "greenhouse:gitlab").exit_code == 0
    assert "greenhouse:gitlab" in invoke("ats", "list").stdout
    assert invoke("ats", "rm", "greenhouse:gitlab").exit_code == 0
    assert "  greenhouse:gitlab" not in invoke("ats", "list").stdout


def test_list_shows_jobs_from_database(env):
    seed()
    result = invoke("list")
    assert result.exit_code == 0
    assert "Backend" in result.stdout
    assert "kalibrr" in result.stdout


def test_list_stays_one_line_in_narrow_terminal(env):
    seed()
    baris = [line for line in invoke("list").stdout.splitlines() if "Backend" in line]
    assert len(baris) == 1, "title wrapped onto more than one line"


def test_track_with_no_rows_still_runs(env):
    assert invoke("track").exit_code == 0


def test_status_shows_counts(env):
    seed()
    result = invoke("status")
    assert result.exit_code == 0
    assert "1" in result.stdout


def test_export_writes_csv(env):
    job = seed()
    with Store() as store:
        store.mark(job.id, "submitted", "sent by hand")
    assert invoke("export").exit_code == 0
    csv_file = paths.DATA_DIR / "applications.csv"
    assert csv_file.exists() and "submitted" in csv_file.read_text()


def test_panel_writes_html(env):
    seed()
    assert invoke("panel").exit_code == 0
    html = list(paths.STATE_DIR.glob("*.html"))
    assert html and "Backend Engineer" in html[0].read_text()


def test_doctor_reports_clean(env, monkeypatch):
    """A small repo built here, so the result does not depend on the real repo state."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    monkeypatch.setenv("LAMARIN_CHROME", str(Path(__file__).resolve()))
    root = env / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text(
        ".env\ndocs/design.md\nnotes/plan.md\nconfig.toml\nprofiles/x/Cookies\n"
    )
    (root / "sample.md").write_text("sample project, no secrets\n")
    result = invoke("doctor", str(root))
    assert result.exit_code == 0, result.stdout
    assert "PASS" in result.stdout


def test_answer_export_then_import(env):
    invoke("answer", "set", "notice period", "1 month")
    assert invoke("answer", "export").exit_code == 0
    file = paths.DATA_DIR / "answers.json"
    assert file.exists() and "notice period" in file.read_text()
    result = invoke("answer", "import", str(file))
    assert result.exit_code == 0
    assert "skipped" in result.stdout


def test_answer_import_rejects_junk_file(env):
    rusak = env / "broken.json"
    rusak.write_text("not json")
    assert invoke("answer", "import", str(rusak)).exit_code == 1
    assert invoke("answer", "import", str(env / "missing.json")).exit_code == 1


def test_apply_rejects_foreign_link(env):
    result = invoke("apply", "--url", "https://contoh.com/loker/1")
    assert result.exit_code == 1
    assert "not recognised" in result.stdout


def test_probe_without_args_explains_usage(env):
    result = invoke("probe")
    assert result.exit_code == 1
    assert "--url" in result.stdout
