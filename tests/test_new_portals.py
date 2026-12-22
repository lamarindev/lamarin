"""New boards: parsers run against recorded responses, no network."""

from __future__ import annotations

import json
from pathlib import Path

from lamarin.models import Job
from lamarin.portals.dealls import Dealls
from lamarin.portals.glints import Glints, draft_text, salary_text
from lamarin.portals.glints import parse_detail as glints_detail
from lamarin.portals.indeed import parse_cards as indeed_cards
from lamarin.portals.karir import Karir
from lamarin.portals.kitalulus import parse_cards as kitalulus_cards
from lamarin.portals.lokerid import parse_cards as loker_cards
from lamarin.portals.lokerid import parse_detail as loker_detail
from lamarin.portals.techinasia import Techinasia

FIXTURES = Path(__file__).parent / "fixtures"


def test_karir_search_fixture_becomes_jobs():
    data = json.loads((FIXTURES / "karir_search.json").read_text())
    items = data["data"]["opportunities"]
    jobs = [Karir()._to_job(item) for item in items]
    assert jobs
    assert all(job.portal == "karir" for job in jobs)
    assert all(job.url.startswith("https://karir.com/opportunities/") for job in jobs)
    assert jobs[0].title and jobs[0].company


def test_karir_detail_fixture_has_description():
    raw = json.loads((FIXTURES / "karir_detail.json").read_text())
    data = raw.get("data") or {}
    assert data.get("responsibilities") or data.get("requirements")


def test_kitalulus_cards_from_html():
    html = (FIXTURES / "kitalulus_search.html").read_text()
    cards = kitalulus_cards(html)
    assert cards
    assert cards[0]["title"]
    assert cards[0]["slug"]
    assert all(card["href"].startswith("/lowongan/detail/") for card in cards)


def test_kitalulus_detail_fixture_has_description():
    data = json.loads((FIXTURES / "kitalulus_detail.json").read_text())
    vacancy = data["data"]["vacancyBySlug"]
    assert vacancy["positionName"]
    assert len(vacancy.get("description") or "") > 50
    assert vacancy["company"]["name"]


def test_lokerid_cards_from_html():
    html = (FIXTURES / "lokerid_search.html").read_text()
    cards = loker_cards(html)
    assert cards
    assert cards[0]["title"] and cards[0]["company"]
    assert all(card["href"].endswith(".html") for card in cards)


def test_lokerid_detail_fixture_parses_ld_json():
    records = json.loads((FIXTURES / "lokerid_detail.json").read_text())
    if not records:
        return
    html = '<html><script type="application/ld+json">' + json.dumps(records[0]) + "</script></html>"
    data = loker_detail(html)
    assert data["description"]
    assert data["company"]


def test_techinasia_fixture_maps_salary_and_size():
    data = json.loads((FIXTURES / "techinasia_search.json").read_text())
    hits = data["results"][0]["hits"]
    assert hits
    job = Techinasia()._to_job(hits[0])
    assert job.portal == "techinasia"
    assert job.title and job.company
    assert job.url.startswith("https://www.techinasia.com/jobs/")
    assert job.description
    assert job.company_size
    assert job.raw.get("industry")


def test_indeed_fixture_parses_card():
    cards = indeed_cards((FIXTURES / "indeed_search.html").read_text())
    assert cards
    assert cards[0]["jk"] == "abc123"
    assert cards[0]["title"] == "Backend Engineer"
    assert cards[0]["company"] == "PT Contoh Data"


def test_glints_detail_fixture_reads_draft_blocks():
    html = (FIXTURES / "glints_detail.html").read_text()
    data = glints_detail(html)
    assert data["description"]
    assert len(data["description"]) > 40
    assert data["title"]


def test_glints_draft_text_keeps_list_markers():
    raw = json.dumps(
        {
            "blocks": [
                {"text": "Responsibilities", "type": "unstyled"},
                {"text": "Build APIs", "type": "unordered-list-item"},
            ]
        }
    )
    assert "Responsibilities" in draft_text(raw)
    assert "- Build APIs" in draft_text(raw)


def test_dealls_fixture_maps_company_and_salary():
    data = json.loads((FIXTURES / "dealls_search.json").read_text())
    doc = data["data"]["docs"][0]
    job = Dealls()._to_job(doc)
    assert job.portal == "dealls"
    assert job.title
    assert job.company
    assert job.url.startswith("https://dealls.com/loker/")
    assert job.raw.get("slug")


def test_every_new_portal_registered():
    from lamarin.portals import PORTALS

    for name in ("karir", "kitalulus", "lokerid", "techinasia", "indeed"):
        assert name in PORTALS, name
        assert isinstance(PORTALS[name], type(Karir())) or PORTALS[name].name == name


def test_job_defaults_for_new_fields():
    job = Job(portal="karir", external_id="1", title="X", company="Y", url="https://e.test")
    assert job.salary_monthly == 0
    assert job.scam_flags == []
    assert job.features == {}
    assert job.short_description is True


def test_glints_salary_list_becomes_a_readable_range():
    salaries = [
        {
            "CurrencyCode": "IDR",
            "salaryMode": "MONTH",
            "minAmount": 5000000,
            "maxAmount": 6500000,
        }
    ]
    assert salary_text(salaries) == "Rp 5-6,5 jt"
    assert salary_text(salaries[0]) == "Rp 5-6,5 jt"
    assert salary_text([{"CurrencyCode": "USD", "maxAmount": 1000}]) == ""
    assert salary_text([]) == ""


def test_glints_skill_matrix_levels_follow_the_cv():
    from lamarin.config import Profile

    portal = Glints()
    profile = Profile(skills=["react", "python"], roles=["full stack developer"])
    assert portal._skill_level("React.js", profile)[:2] == ("INTERMEDIATE", "Menengah")
    assert portal._skill_level("Laravel", profile)[:2] == (
        "NO_EXPERIENCE",
        "Tidak Berpengalaman",
    )
    assert portal._skill_level("Inggris", profile)[:2] == ("PROFESSIONAL", "Profesional")
    assert portal._skill_level("Indonesia", profile)[:2] == ("NATIVE", "Mahir-Fasih")
    assert portal._progress("Lamar posisi X\n2/6\n") == (2, 6)
