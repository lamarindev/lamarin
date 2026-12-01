"""Batas di runner: tidak ada submit diam-diam, kuota dihormati, jam tenang ditahan."""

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

    def search(self, ctx, query, limit):  # pragma: no cover - tidak dipakai di tes ini
        return []

    def apply(self, ctx, job, mode, letter):
        self.modes.append(mode)
        return Application(job_id=job.id, portal="stub", mode=mode, status="ready", note="stub")


def make_job(score: int = 80) -> Job:
    return Job(
        portal="stub",
        external_id="1",
        title="Backend Engineer",
        company="PT Contoh",
        url="https://example.test/1",
        score=score,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "RATE_FILE", tmp_path / "rate.json")
    monkeypatch.setattr(paths, "LETTER_DIR", tmp_path / "lamaran")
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


def test_never_submit_menahan_auto(env):
    runner, stub = env
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "auto")
    assert stub.modes == ["assisted"]


def test_auto_butuh_ack(env):
    runner, stub = env
    runner.cfg.apply.never_submit = False
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "auto")
    assert stub.modes == ["assisted"]


def test_auto_jalan_kalau_diizinkan(env):
    runner, stub = env
    runner.cfg.apply.never_submit = False
    runner.cfg.apply.auto_ack = True
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "auto")
    assert stub.modes == ["auto"]


def test_skor_di_bawah_ambang_dilewati(env):
    runner, stub = env
    job = make_job(score=10)
    runner.store.upsert(job)
    runner.apply([job], "assisted", min_score=50)
    assert stub.modes == []


def test_jam_tenang_menolak(env):
    runner, stub = env
    runner.cfg.apply.quiet_hours = "00:00-23:59"
    runner.quiet = True
    with pytest.raises(RuntimeError):
        runner.apply([make_job()], "assisted")


def test_kuota_harian_berhenti(env):
    runner, stub = env
    runner.cfg.apply.daily_cap = 0
    job = make_job()
    runner.store.upsert(job)
    runner.apply([job], "assisted")
    assert stub.modes == []
