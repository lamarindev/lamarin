"""Parser portal diuji dengan respons asli yang disimpan, bukan dengan tebakan.

Isi fixture diambil apa adanya dari API pada 2 Desember 2026, dengan satu perubahan:
alamat email pihak ketiga diganti domain contoh, supaya repo ini tidak menyimpan kontak
orang lain. Selain itu tidak ada yang dirapikan, supaya kalau bentuk responsnya berubah,
tesnya yang berteriak lebih dulu daripada pengguna.
"""

import json
import re
from pathlib import Path

import pytest

from lamarin.models import plain
from lamarin.portals.ats import Board, job_from_ashby, job_from_greenhouse, job_from_lever
from lamarin.portals.kalibrr import Kalibrr

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_kalibrr_membaca_semua_lowongan_di_fixture():
    jobs = [Kalibrr()._to_job(item) for item in load("kalibrr_search.json")["jobs"]]
    assert len(jobs) >= 2
    for job in jobs:
        assert job.title
        assert job.company
        assert job.url.startswith("https://www.kalibrr.com/")
        assert job.portal == "kalibrr"
        assert "<" not in job.description, "tag html bocor ke deskripsi"
        assert job.external_id


def test_kalibrr_mengisi_tanggal_tutup_dan_posting():
    job = Kalibrr()._to_job(load("kalibrr_search.json")["jobs"][0])
    assert job.posted_at.count("-") == 2 and len(job.posted_at) == 10
    assert job.closes_at.count("-") == 2 and len(job.closes_at) == 10
    assert job.closes_at > job.posted_at


def test_kalibrr_id_dan_url_tidak_bertabrakan():
    jobs = [Kalibrr()._to_job(item) for item in load("kalibrr_search.json")["jobs"]]
    assert len({job.id for job in jobs}) == len(jobs)
    assert len({job.url for job in jobs}) == len(jobs)


def test_greenhouse_membaca_lowongan():
    board = Board("greenhouse", "gitlab")
    items = load("greenhouse_gitlab.json")["jobs"]
    assert items
    for item in items:
        job = job_from_greenhouse(board, item)
        assert job.title
        assert job.url.startswith("http")
        assert job.external_id.startswith("gitlab:")
        assert job.portal == "ats"
        assert "<" not in job.description


def test_lever_membaca_lowongan():
    board = Board("lever", "leverdemo")
    items = load("lever_demo.json")
    assert items
    for item in items:
        job = job_from_lever(board, item)
        assert job.title
        assert job.url.startswith("http")
        assert job.external_id.startswith("leverdemo:")
        assert job.location, "lever selalu punya lokasi"


def test_lever_menyimpan_url_apply_terpisah():
    board = Board("lever", "leverdemo")
    job = job_from_lever(board, load("lever_demo.json")[0])
    assert job.raw["kind"] == "lever"
    assert job.raw["apply_url"].startswith("http")


def test_ashby_membaca_lowongan():
    board = Board("ashby", "linear")
    items = load("ashby_linear.json")["jobs"]
    assert items
    for item in items:
        job = job_from_ashby(board, item)
        assert job.title
        assert job.url.startswith("http")
        assert job.external_id.startswith("linear:")


def test_deskripsi_semua_portal_bebas_tag():
    kandidat = [Kalibrr()._to_job(item).description for item in load("kalibrr_search.json")["jobs"]]
    kandidat += [
        job_from_greenhouse(Board("greenhouse", "gitlab"), item).description
        for item in load("greenhouse_gitlab.json")["jobs"]
    ]
    for teks in kandidat:
        assert plain(teks) == teks.strip(), "deskripsi masih mengandung entitas yang belum dibuka"
        assert "<p>" not in teks and "&lt;" not in teks


@pytest.mark.parametrize(
    "nama",
    ["kalibrr_search.json", "greenhouse_gitlab.json", "lever_demo.json", "ashby_linear.json"],
)
def test_fixture_tidak_berisi_kontak_pribadi(nama):
    teks = (FIXTURES / nama).read_text(encoding="utf-8")
    assert "@gmail.com" not in teks
    assert "6281" not in teks
    for email in re.findall(r"[\w.+-]+@([\w-]+\.[\w.]+)", teks):
        bersih = email.rstrip(".")
        assert bersih.endswith(("contoh.id", "example.com")), f"email asing ikut: {bersih}"
