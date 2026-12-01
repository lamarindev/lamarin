"""Tanggal tutup lowongan, dedupe antar portal, dan migrasi database lama."""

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


def test_tanggal_tutup_kosong_berarti_tidak_tahu():
    assert job().closed() is False


def test_tanggal_tutup_kemarin_berarti_tutup():
    assert job(closes_at="2026-01-01").closed(today="2026-01-02") is True


def test_tanggal_tutup_hari_ini_masih_buka():
    assert job(closes_at="2026-01-02").closed(today="2026-01-02") is False


def test_tanggal_tutup_dengan_jam_dipotong():
    assert job(closes_at="2026-01-01T23:59:00Z").closed(today="2026-01-02") is True


def test_kalibrr_membaca_tanggal_tutup():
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


def test_dedupe_antar_portal_sisakan_skor_tertinggi():
    runner = Runner.__new__(Runner)
    runner.ctx = cast(Ctx, FakeCtx())
    low = job(portal="glints", external_id="a", score=40)
    high = job(portal="dealls", external_id="b", score=80)
    other = job(portal="kalibrr", external_id="c", title="Data Analyst", score=60)
    kept = runner.unique([high, low, other])
    assert [j.id for j in kept] == [high.id, other.id]
    assert any("duplikat" in line for line in runner.ctx.log)


def test_dedupe_judul_beda_spasi_dianggap_sama():
    runner = Runner.__new__(Runner)
    runner.ctx = cast(Ctx, FakeCtx())
    one = job(portal="glints", external_id="a", title="Backend  Engineer", score=70)
    two = job(portal="kalibrr", external_id="b", title="backend engineer", score=50)
    assert len(runner.unique([one, two])) == 1


def test_dedupe_membuang_lowongan_tutup():
    runner = Runner.__new__(Runner)
    runner.ctx = cast(Ctx, FakeCtx())
    fresh = job(external_id="a", closes_at="2999-01-01")
    gone = job(external_id="b", title="Lain", closes_at="2020-01-01")
    kept = runner.unique([fresh, gone])
    assert [j.id for j in kept] == [fresh.id]


def test_remote_dihukum_kalau_tidak_minat_remote():
    profile = Profile(skills=["python"], roles=["backend"], remote_ok=False)
    remote = job(description="python backend", remote=True)
    scored = score_job(remote, profile, Apply())
    assert any("remote" in note for note in scored.notes)


def test_bahasa_inggris_dapat_poin_kalau_diisi():
    profile = Profile(skills=["python"], roles=["backend"], languages=["id", "en"])
    english_job = job(description="python backend, fluent in english required")
    scored = score_job(english_job, profile, Apply())
    assert any("bahasa inggris" in note for note in scored.notes)
    assert scored.score > score_job(job(description="python backend"), profile, Apply()).score


def test_bahasa_inggris_dihukum_kalau_tidak_diisi():
    profile = Profile(skills=["python"], roles=["backend"], languages=["id"])
    scored = score_job(job(description="python backend, english required"), profile, Apply())
    assert any("tidak ada di profil" in note for note in scored.notes)


def test_migrasi_menambah_kolom_di_database_lama(tmp_path):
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
