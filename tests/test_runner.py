"""Limits in the runner: no silent submit, quota respected, quiet hours held back."""

import pytest

from lamarin import paths
from lamarin import runner as runner_module
from lamarin.config import Config, Profile
from lamarin.models import Application, Job
from lamarin.portals.base import Portal
from lamarin.runner import Runner
from lamarin.store import Store


class Stub(Portal):
    name = "stub"
    label = "Stub"
    needs_login = False
    allows_auto = True

    def __init__(self) -> None:
        self.modes: list[str] = []

    def search(self, ctx, query, limit):  # pragma: no cover - not used in this test
        return []

    def apply(self, ctx, job, mode, letter):
        self.modes.append(mode)
        return Application(job_id=job.id, portal="stub", mode=mode, status="ready", note="stub")


def make_job(score: int = 80, key: str = "1", portal: str = "stub") -> Job:
    return Job(
        portal=portal,
        external_id=key,
        title="Backend Engineer",
        company="PT Contoh",
        url=f"https://example.test/{key}",
        score=score,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "RATE_FILE", tmp_path / "rate.json")
    monkeypatch.setattr(paths, "LETTER_DIR", tmp_path / "letters")
    stub = Stub()
    monkeypatch.setitem(runner_module.PORTALS, "stub", stub)
    cfg = Config()
    cfg.profile = Profile(name="Nama Contoh", skills=["python"], roles=["backend"])
    cfg.pacing.min_delay = 0
    cfg.pacing.max_delay = 0
    cfg.apply.skip_probability = 0
    cfg.apply.daily_cap = 10
    cfg.apply.hourly_cap = 10
    cfg.apply.min_score = 0
    cfg.apply.quiet_hours = "00:00-00:00"
    store = Store(tmp_path / "t.db")
    runner = Runner(cfg, store, quiet=False)
    yield runner, stub
    runner.close()


def test_never_submit_holds_back_auto(env):
    runner, stub = env
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "auto")
    assert stub.modes == ["assisted"]


def test_auto_needs_ack(env):
    runner, stub = env
    runner.cfg.apply.never_submit = False
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "auto")
    assert stub.modes == ["assisted"]


def test_auto_runs_when_allowed(env):
    runner, stub = env
    runner.cfg.apply.never_submit = False
    runner.cfg.apply.auto_ack = True
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "auto")
    assert stub.modes == ["auto"]


def test_score_below_threshold_skipped(env):
    runner, stub = env
    job = make_job(score=10)
    runner.store.upsert(job)
    runner.apply([job], "assisted", min_score=50)
    assert stub.modes == []


def test_quiet_hours_refuse(env):
    runner, stub = env
    runner.cfg.apply.quiet_hours = "00:00-23:59"
    runner.quiet = True
    with pytest.raises(RuntimeError):
        runner.apply([make_job()], "assisted")


def test_daily_quota_stops(env):
    runner, stub = env
    runner.cfg.apply.daily_cap = 0
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "assisted")
    assert stub.modes == []


def test_cap_counts_filled_forms_not_only_submits(env):
    """A filled form is an attempt. The cap has to bind before the last click."""
    runner, stub = env
    runner.cfg.apply.daily_cap = 1
    runner.cfg.apply.hourly_cap = 1
    jobs = [make_job(key="cap-a"), make_job(key="cap-b"), make_job(key="cap-c")]
    for job in jobs:
        runner.store.upsert(job)
    runner.apply(jobs, "assisted")
    assert len(stub.modes) == 1
    assert runner.store.counts_today() == 1


def test_already_applied_is_skipped(env):
    runner, stub = env
    job = make_job()
    runner.store.upsert(job)
    runner.store.save_application(
        Application(job_id=job.id, portal="stub", mode="assisted", status="submitted")
    )
    runner.apply([job], "assisted")
    assert stub.modes == []


def test_again_flag_repeats_a_posting(env):
    runner, stub = env
    runner.again = True
    job = make_job()
    runner.store.upsert(job)
    runner.store.save_application(
        Application(job_id=job.id, portal="stub", mode="assisted", status="submitted")
    )
    runner.apply([job], "assisted")
    assert stub.modes == ["assisted"]


def test_same_posting_from_another_portal_is_skipped(env):
    runner, stub = env
    first = make_job(key="portal-a", portal="stub")
    twin = make_job(key="portal-b", portal="other")
    runner.store.upsert(first)
    runner.store.upsert(twin)
    runner.apply([first], "assisted")
    runner.apply([twin], "assisted")
    assert len(stub.modes) == 1


def test_safe_mode_caps_a_session(env):
    runner, stub = env
    runner.cfg.apply.safe_mode = True
    runner.cfg.apply.session_cap = 2
    jobs = []
    for i in range(4):
        job = make_job(key=f"safe-{i}")
        job.title = f"Backend Engineer {i}"
        job.company = f"PT Contoh {i}"
        jobs.append(job)
        runner.store.upsert(job)
    runner.apply(jobs, "assisted")
    assert len(stub.modes) == 2


def test_stop_reason_ends_the_run(env):
    runner, stub = env
    runner.ctx.stop_reason = "captcha"
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "assisted")
    assert stub.modes == []
