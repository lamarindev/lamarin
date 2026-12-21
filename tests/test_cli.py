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


def test_config_set_and_get_keep_the_type(env):
    invoke("init", "--name", "Test Name", "--email", "nama@contoh.id", "--quick")
    assert invoke("config", "set", "apply.auto_ack", "true").exit_code == 0
    assert invoke("config", "get", "apply.auto_ack").stdout.strip().endswith("True")
    assert invoke("config", "set", "apply.daily_cap", "3").exit_code == 0
    assert invoke("config", "get", "apply.daily_cap").stdout.strip().endswith("3")


def test_config_set_rejects_an_unknown_field(env):
    invoke("init", "--name", "Test Name", "--email", "nama@contoh.id", "--quick")
    result = invoke("config", "set", "apply.nope", "1")
    assert result.exit_code == 1
    assert "unknown field" in result.stdout


def test_apply_url_scores_the_job_before_the_threshold(env, monkeypatch):
    """The link path used to store score 0, so every link was skipped."""
    import lamarin.link as link_module

    invoke(
        "init", "--name", "Test Name", "--email", "nama@contoh.id", "--skill", "python", "--quick"
    )
    monkeypatch.setattr(link_module, "enrich", lambda job, client, timeout=10.0: job)
    captured = {}

    class FakeRunner:
        def __init__(self, cfg, store, **kwargs):
            self.cfg = cfg
            self.store = store
            self.keep_open = kwargs.get("keep_open", False)
            self.ctx = type("Ctx", (), {"chrome": None})()

        def apply(self, jobs, mode=None, min_score=None):
            captured["jobs"] = jobs
            captured["min_score"] = min_score
            return []

        def close(self):
            pass

    monkeypatch.setattr("lamarin.cli.Runner", FakeRunner)
    result = invoke("apply", "--url", "https://www.kalibrr.com/c/acme/jobs/1/backend-engineer")
    assert result.exit_code == 0, result.stdout
    job = captured["jobs"][0]
    assert "backend engineer" in job.title
    # a link the user brought is not held back by a score it cannot earn
    assert captured["min_score"] == 0


def test_list_shows_jobs_from_database(env):
    seed()
    result = invoke("list")
    assert result.exit_code == 0
    assert "Backend" in result.stdout
    assert "kalibrr" in result.stdout


def test_track_json_is_one_parseable_line(env):
    import json as json_module

    job = seed()
    from lamarin.models import Application

    with Store() as store:
        store.save_application(
            Application(job_id=job.id, portal="kalibrr", mode="assisted", status="submitted")
        )
    result = invoke("track", "--json")
    assert result.exit_code == 0
    line = result.stdout.strip().splitlines()[0]
    payload = json_module.loads(line)
    assert payload["job"] == job.id[:8]
    assert payload["status"] == "submitted"


def test_track_set_records_an_interview(env):
    job = seed()
    result = invoke("track", "--set", job.id[:6], "--to", "interview", "--note", "HR call")
    assert result.exit_code == 0, result.stdout
    with Store() as store:
        app = store.application(job.id)
    assert app is not None
    assert app.status == "interview"
    assert app.note == "HR call"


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


SAMPLE_CV = """CURRICULUM VITAE

Rani Puspita
Domisili: Bandung
rani.puspita@contoh.id | 0812-0000-0001

RINGKASAN
Backend developer dengan 3 tahun pengalaman membangun layanan Python.

PENDIDIKAN
S1 Informatika, Universitas Contoh
IPK 3.51, lulus 2021
"""


def test_init_reads_the_cv_without_questions(env):
    file = env / "cv-rani.txt"
    file.write_text(SAMPLE_CV, encoding="utf-8")
    result = invoke("init", "--cv", str(file))
    assert result.exit_code == 0, result.stdout
    from lamarin.config import load

    profile = load().profile
    assert profile.name == "Rani Puspita"
    assert profile.phone == "6281200000001"
    assert profile.city == "Bandung"
    assert "python" in profile.skills
    assert profile.education == "S1"
    assert "Rani" in result.stdout


def test_init_without_a_cv_says_what_to_do(env, monkeypatch):
    monkeypatch.setattr("lamarin.cv.find_cv", lambda *a, **k: None)
    result = invoke("init")
    assert result.exit_code == 2
    assert "--cv" in result.stdout
    assert "--manual" in result.stdout


def test_cv_command_shows_what_it_read(env):
    file = env / "cv-rani.txt"
    file.write_text(SAMPLE_CV, encoding="utf-8")
    assert invoke("init", "--cv", str(file)).exit_code == 0
    again = invoke("cv", "--path", str(file))
    assert again.exit_code == 0
    assert "Rani Puspita" in again.stdout
    assert "fields filled" in again.stdout


def test_today_guides_an_empty_install(env):
    invoke(
        "init", "--name", "Test Name", "--email", "nama@contoh.id", "--skill", "python", "--quick"
    )
    result = invoke("today")
    assert result.exit_code == 0, result.stdout
    assert "Needs you" in result.stdout or "no jobs saved yet" in result.stdout
    assert "lamarin search" in result.stdout or "lamarin init" in result.stdout


def test_cv_check_prints_score_and_json(env):
    invoke(
        "init",
        "--name",
        "Test Name",
        "--email",
        "nama@contoh.id",
        "--phone",
        "6281200000001",
        "--skill",
        "python, sql",
        "--quick",
    )
    job = seed()
    text = invoke("cv-check", job.id[:8])
    assert text.exit_code == 0, text.stdout
    assert "ATS check" in text.stdout
    assert "Keyword coverage" in text.stdout
    data = invoke("cv-check", job.id[:8], "--json")
    assert data.exit_code == 0
    import json

    payload = json.loads(data.stdout)
    assert 0 <= payload["score"] <= 100
    assert payload["keywords"]["total"] >= 1


def test_followup_mark_and_snooze_cli(env):
    from datetime import UTC, datetime, timedelta

    job = seed()
    with Store() as store:
        store.mark(job.id, "submitted", "sent")
        store.db.execute(
            "UPDATE applications SET submitted_at = ?",
            ((datetime.now(UTC) - timedelta(days=12)).isoformat(),),
        )
        store.db.commit()
    marked = invoke("followup", "--mark", job.id[:8])
    assert marked.exit_code == 0, marked.stdout
    assert "followed up" in marked.stdout
    with Store() as store:
        assert store.due_followups(7) == []
        store.mark_followup(job.id, when=(datetime.now(UTC) - timedelta(days=12)).isoformat())
    snoozed = invoke("followup", "--snooze", job.id[:8], "--days", "3")
    assert snoozed.exit_code == 0, snoozed.stdout
    assert "snoozed until" in snoozed.stdout
    with Store() as store:
        assert store.followup_state(job.id)["snooze_until"] >= datetime.now(UTC).date().isoformat()


def _capture_apply(monkeypatch, job):
    seen = {}

    class FakeRunner:
        def __init__(self, cfg, store, **kwargs):
            self.cfg = cfg
            self.store = store
            self.keep_open = False
            self.ctx = type("Ctx", (), {"chrome": None})()

        def apply(self, jobs, mode=None, min_score=None):
            seen["mode"] = mode
            seen["never_submit"] = self.cfg.apply.never_submit
            seen["auto_ack"] = self.cfg.apply.auto_ack
            seen["jobs"] = [item.id for item in jobs]
            return []

        def close(self):
            pass

    monkeypatch.setattr("lamarin.cli.Runner", FakeRunner)
    return seen


def test_apply_sends_by_default_when_submit_on_apply_is_true(env, monkeypatch):
    invoke("init", "--name", "Test Name", "--email", "nama@contoh.id", "--quick")
    job = seed()
    seen = _capture_apply(monkeypatch, job)
    result = invoke("apply", job.id[:8])
    assert result.exit_code == 0, result.stdout
    assert seen["mode"] == "auto"
    assert seen["never_submit"] is False
    assert seen["auto_ack"] is True
    assert seen["jobs"] == [job.id]


def test_apply_assist_holds_the_send(env, monkeypatch):
    invoke("init", "--name", "Test Name", "--email", "nama@contoh.id", "--quick")
    job = seed()
    seen = _capture_apply(monkeypatch, job)
    result = invoke("apply", job.id[:8], "--assist")
    assert result.exit_code == 0, result.stdout
    assert seen["mode"] == "assisted"
    assert seen["never_submit"] is True
    assert seen["auto_ack"] is False


def test_apply_honours_submit_on_apply_false(env, monkeypatch):
    invoke("init", "--name", "Test Name", "--email", "nama@contoh.id", "--quick")
    assert invoke("config", "set", "apply.submit_on_apply", "false").exit_code == 0
    job = seed()
    seen = _capture_apply(monkeypatch, job)
    result = invoke("apply", job.id[:8])
    assert result.exit_code == 0, result.stdout
    assert seen["mode"] == "assisted"
    assert seen["never_submit"] is True


def test_go_sends_by_default_after_confirmation(env, monkeypatch):
    invoke(
        "init", "--name", "Test Name", "--email", "nama@contoh.id", "--skill", "python", "--quick"
    )
    job = seed()
    seen = {}

    class FakeRunner:
        def __init__(self, cfg, store, **kwargs):
            self.cfg = cfg
            self.keep_open = False

        def search(self, query, portal, limit, min_score):
            return [job]

        def apply(self, jobs, mode=None, min_score=None):
            seen["mode"] = mode
            seen["never_submit"] = self.cfg.apply.never_submit
            return []

        def close(self):
            pass

    monkeypatch.setattr("lamarin.cli.Runner", FakeRunner)
    result = runner.invoke(app, ["go", "backend", "-j", "1"], input="y\n", catch_exceptions=False)
    assert result.exit_code == 0, result.stdout
    assert seen["mode"] == "auto"
    assert seen["never_submit"] is False
