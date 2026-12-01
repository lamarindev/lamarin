"""Database: dedupe, filter, dan hitungan harian."""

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


def test_skor_tersimpan(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        item.score = 88
        item.notes = ["judul cocok: backend"]
        store.score(item)
        back = store.job(item.id)
        assert back is not None
        assert back.score == 88
        assert back.notes == ["judul cocok: backend"]


def test_cari_id_pendek(tmp_path):
    with Store(tmp_path / "t.db") as store:
        item = job()
        store.upsert(item)
        assert store.job(item.id[:6]) is not None


def test_filter_skor_dan_portal(tmp_path):
    with Store(tmp_path / "t.db") as store:
        store.upsert(job("1", 30))
        store.upsert(job("2", 90))
        assert [j.score for j in store.jobs(min_score=50)] == [90]
        assert store.jobs(portal="glints") == []


def test_lamaran_tersembunyi_dari_daftar(tmp_path):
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
        assert stats["lowongan"] == 1
        assert stats["lamaran"] == 1
