"""Job close dates, dedupe across portals, and migration of an old database."""

import sqlite3
from typing import Any, cast

from lamarin.config import Apply, Profile
from lamarin.models import Job
from lamarin.portals.base import Ctx
from lamarin.portals.kalibrr import Kalibrr
from lamarin.runner import Runner
from lamarin.score import score_job
from lamarin.store import Store


def job(**kwargs: Any) -> Job:
    base: dict[str, Any] = dict(
        portal="kalibrr",
        external_id="1",
        title="Backend Engineer",
        company="PT Contoh",
        url="https://example.test/1",
        location="Jakarta",
    )
    base.update(kwargs)
    return Job(**base)


def test_empty_close_date_means_unknown():
    assert job().closed() is False


def test_close_date_yesterday_means_closed():
    assert job(closes_at="2026-01-01").closed(today="2026-01-02") is True


def test_close_date_today_still_open():
    assert job(closes_at="2026-01-02").closed(today="2026-01-02") is False


def test_close_date_with_time_is_trimmed():
    assert job(closes_at="2026-01-01T23:59:00Z").closed(today="2026-01-02") is True


def test_kalibrr_reads_close_date():
    parsed = Kalibrr()._to_job(
        {
            "id": 9,
            "slug": "backend",
            "name": "Backend Engineer",
            "company_name": "PT Contoh",
            "application_end_date": "2026-03-31T23:59:59Z",
            "activation_date": "2026-03-01T00:00:00Z",
        }
    )
    assert parsed.closes_at == "2026-03-31"
    assert parsed.posted_at == "2026-03-01"


class FakeCtx:
    def __init__(self) -> None:
        self.log: list[str] = []

    def note(self, message: str) -> None:
        self.log.append(message)


def test_dedupe_across_portals_keeps_highest_score():
    runner = Runner.__new__(Runner)
    runner.ctx = cast(Ctx, FakeCtx())
    low = job(portal="glints", external_id="a", score=40)
    high = job(portal="dealls", external_id="b", score=80)
    other = job(portal="kalibrr", external_id="c", title="Data Analyst", score=60)
    kept = runner.unique([high, low, other])
    assert [j.id for j in kept] == [high.id, other.id]
    assert any("duplicate" in line for line in runner.ctx.log)


def test_dedupe_ignores_spacing_in_title():
    runner = Runner.__new__(Runner)
    runner.ctx = cast(Ctx, FakeCtx())
    one = job(portal="glints", external_id="a", title="Backend  Engineer", score=70)
    two = job(portal="kalibrr", external_id="b", title="backend engineer", score=50)
    assert len(runner.unique([one, two])) == 1


def test_dedupe_drops_closed_jobs():
    runner = Runner.__new__(Runner)
    runner.ctx = cast(Ctx, FakeCtx())
    fresh = job(external_id="a", closes_at="2999-01-01")
    gone = job(external_id="b", title="Lain", closes_at="2020-01-01")
    kept = runner.unique([fresh, gone])
    assert [j.id for j in kept] == [fresh.id]


def test_remote_penalised_when_remote_not_wanted():
    profile = Profile(skills=["python"], roles=["backend"], remote_ok=False)
    remote = job(description="python backend", remote=True)
    scored = score_job(remote, profile, Apply())
    assert any("remote" in note for note in scored.notes)


def test_english_scores_when_in_profile():
    profile = Profile(skills=["python"], roles=["backend"], languages=["id", "en"])
    english_job = job(description="python backend, fluent in english required")
    scored = score_job(english_job, profile, Apply())
    assert any("needs English, you list it" in note for note in scored.notes)
    assert scored.score > score_job(job(description="python backend"), profile, Apply()).score


def test_english_penalised_when_not_in_profile():
    profile = Profile(skills=["python"], roles=["backend"], languages=["id"])
    scored = score_job(job(description="python backend, english required"), profile, Apply())
    assert any("needs English, not in profile" in note for note in scored.notes)


def test_migration_adds_column_to_old_database(tmp_path):
    path = tmp_path / "lama.db"
    raw = sqlite3.connect(path)
    raw.execute(
        "CREATE TABLE jobs (id TEXT PRIMARY KEY, portal TEXT, external_id TEXT, title TEXT,"
        " company TEXT, url TEXT, location TEXT, remote INTEGER, salary TEXT, employment TEXT,"
        " posted_at TEXT, description TEXT, skills TEXT, score INTEGER, notes TEXT, raw TEXT,"
        " seen_at TEXT, UNIQUE(portal, external_id))"
    )
    raw.commit()
    raw.close()
    with Store(path) as store:
        columns = {row["name"] for row in store.db.execute("PRAGMA table_info(jobs)")}
    assert "closes_at" in columns
