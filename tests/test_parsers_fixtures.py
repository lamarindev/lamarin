"""Portal parsers are tested against saved real responses, not guesses.

Fixture contents come from the API as is, dated 2 December 2026, with one change:
third party email addresses are swapped for example domains, so this repo keeps no
personal contacts. Nothing else is tidied, so if a response shape changes
the test fails before a user does.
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


def test_kalibrr_reads_every_job_in_fixture():
    jobs = [Kalibrr()._to_job(item) for item in load("kalibrr_search.json")["jobs"]]
    assert len(jobs) >= 2
    for job in jobs:
        assert job.title
        assert job.company
        assert job.url.startswith("https://www.kalibrr.com/")
        assert job.portal == "kalibrr"
        assert "<" not in job.description, "html tags leaked into the description"
        assert job.external_id


def test_kalibrr_fills_close_and_posted_dates():
    job = Kalibrr()._to_job(load("kalibrr_search.json")["jobs"][0])
    assert job.posted_at.count("-") == 2 and len(job.posted_at) == 10
    assert job.closes_at.count("-") == 2 and len(job.closes_at) == 10
    assert job.closes_at > job.posted_at


def test_kalibrr_ids_and_urls_do_not_collide():
    jobs = [Kalibrr()._to_job(item) for item in load("kalibrr_search.json")["jobs"]]
    assert len({job.id for job in jobs}) == len(jobs)
    assert len({job.url for job in jobs}) == len(jobs)


def test_greenhouse_reads_jobs():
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


def test_lever_reads_jobs():
    board = Board("lever", "leverdemo")
    items = load("lever_demo.json")
    assert items
    for item in items:
        job = job_from_lever(board, item)
        assert job.title
        assert job.url.startswith("http")
        assert job.external_id.startswith("leverdemo:")
        assert job.location, "lever always has a location"


def test_lever_keeps_apply_url_separate():
    board = Board("lever", "leverdemo")
    job = job_from_lever(board, load("lever_demo.json")[0])
    assert job.raw["kind"] == "lever"
    assert job.raw["apply_url"].startswith("http")


def test_ashby_reads_jobs():
    board = Board("ashby", "linear")
    items = load("ashby_linear.json")["jobs"]
    assert items
    for item in items:
        job = job_from_ashby(board, item)
        assert job.title
        assert job.url.startswith("http")
        assert job.external_id.startswith("linear:")


def test_every_portal_description_is_tag_free():
    kandidat = [Kalibrr()._to_job(item).description for item in load("kalibrr_search.json")["jobs"]]
    kandidat += [
        job_from_greenhouse(Board("greenhouse", "gitlab"), item).description
        for item in load("greenhouse_gitlab.json")["jobs"]
    ]
    for teks in kandidat:
        assert plain(teks) == teks.strip(), "description still holds escaped entities"
        assert "<p>" not in teks and "&lt;" not in teks


@pytest.mark.parametrize(
    "nama",
    ["kalibrr_search.json", "greenhouse_gitlab.json", "lever_demo.json", "ashby_linear.json"],
)
def test_fixtures_hold_no_personal_contacts(nama):
    teks = (FIXTURES / nama).read_text(encoding="utf-8")
    assert "@gmail.com" not in teks
    assert "6281" not in teks
    for email in re.findall(r"[\w.+-]+@([\w-]+\.[\w.]+)", teks):
        bersih = email.rstrip(".")
        assert bersih.endswith(("contoh.id", "example.com")), f"foreign email included: {bersih}"
