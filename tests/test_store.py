"""Database: dedupe, filters, and daily counts."""

from lamarin.models import Job
from lamarin.store import Store


def job(external_id: str = "1", score: int = 50) -> Job:
    return Job(
        portal="kalibrr",
        external_id=external_id,
        title="Backend Engineer",
        company="PT Contoh",
        url="https://example.test/1",
        score=score,
    )


def test_upsert_dedup(tmp_path):
    with Store(tmp_path / "t.db") as store:
        assert store.upsert(job()) is True
        assert store.upsert(job()) is False
        assert len(store.jobs()) == 1


def test_score_persisted(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        item.score = 88
        item.notes = ["title match: backend"]
        store.score(item)
        back = store.job(item.id)
        assert back is not None
        assert back.score == 88
        assert back.notes == ["title match: backend"]


def test_find_by_short_id(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        assert store.job(item.id[:6]) is not None


def test_filter_by_score_and_portal(tmp_path):
    with Store(tmp_path / "t.db") as store:
        store.upsert(job("1", 30))
        store.upsert(job("2", 90))
        assert [j.score for j in store.jobs(min_score=50)] == [90]
        assert store.jobs(portal="glints") == []


def test_applied_jobs_hidden_from_list(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        store.mark(item.id, "submitted")
        assert store.jobs(unapplied=True) == []
        assert len(store.jobs(unapplied=False)) == 1
        assert store.counts_today() == 1


def test_stats(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        store.mark(item.id, "ready")
        stats = store.stats()
        assert stats["jobs"] == 1
        assert stats["applications"] == 1


def test_counts_today_includes_a_filled_form(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        store.mark(item.id, "ready")
        assert store.counts_today() == 1


def test_counts_today_ignores_skips(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        store.mark(item.id, "skipped")
        assert store.counts_today() == 0


def test_same_posting_on_another_board_is_found(tmp_path):
    with Store(tmp_path / "t.db") as store:
        first = job("a")
        store.upsert(first)
        store.mark(first.id, "submitted")
        twin = Job(
            portal="glints",
            external_id="b",
            title="backend  engineer",
            company="pt contoh",
            url="https://example.test/b",
        )
        store.upsert(twin)
        found = store.applied_elsewhere(twin)
        assert found is not None
        assert found[0].portal == "kalibrr"


def test_list_shows_one_row_per_posting(tmp_path):
    with Store(tmp_path / "t.db") as store:
        first = job("a", 60)
        twin = Job(
            portal="glints",
            external_id="b",
            title="Backend Engineer",
            company="PT Contoh",
            url="https://example.test/b",
            score=90,
        )
        store.upsert(first)
        store.upsert(twin)
        rows = store.jobs(unapplied=False)
        assert len(rows) == 1
        assert rows[0].score == 90
        assert rows[0].portal == "glints"


def test_applied_elsewhere_ignores_a_failed_attempt(tmp_path):
    with Store(tmp_path / "t.db") as store:
        first = job("a")
        store.upsert(first)
        store.mark(first.id, "failed")
        twin = job("b")
        store.upsert(twin)
        assert store.applied_elsewhere(twin) is None


def test_status_after_submit_is_recorded(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        store.mark(item.id, "submitted")
        store.mark(item.id, "interview", "HR call on Tuesday")
        app = store.application(item.id)
        assert app is not None
        assert app.status == "interview"
        assert "Tuesday" in app.note


def test_followups_are_the_ones_that_went_quiet(tmp_path):
    with Store(tmp_path / "t.db") as store:
        old = job("old")
        fresh = job("fresh")
        store.upsert(old)
        store.upsert(fresh)
        store.mark(old.id, "submitted")
        store.mark(fresh.id, "submitted")
        store.db.execute(
            "UPDATE applications SET submitted_at = '2026-01-01T00:00:00+00:00' WHERE job_id = ?",
            (old.id,),
        )
        store.db.commit()
        due = store.due_followups(7)
        assert [pair[1].id for pair in due] == [old.id]
