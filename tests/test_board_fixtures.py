"""Every board's form, frozen as HTML, filled without and with a real browser.

The fixture is what the board asked last time it was recorded. When a board
redesigns, refresh its fixture and these tests catch a field the agent can no
longer fill before a real application does.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from lamarin.agent import Plan, parse_fields, plan_fields
from lamarin.config import Config, Profile
from lamarin.formsnapshot import fields_from_html
from lamarin.models import Job

FORMS = sorted((Path(__file__).parent / "fixtures" / "forms").glob("*.html"))
LETTER = "Saya melamar posisi ini dan siap menjelaskan pengalaman saya lebih lanjut."


def profile() -> Profile:
    return Profile(
        name="Rani Puspita",
        first_name="Rani",
        last_name="Puspita",
        email="rani.puspita@contoh.id",
        phone="6281200000001",
        city="Jakarta",
        headline="backend engineer, 2 years",
        years=2.0,
        seniority="junior",
        skills=["python", "sql", "postgres"],
        roles=["backend"],
        locations=["jakarta"],
        birth_date="2002-05-17",
        gender="Male",
        marital_status="Single",
        education="S1",
        major="Informatics",
        gpa="3.51",
        grad_year="2025",
        expected_salary="Rp 9.000.000",
        availability="1 month",
        relocate=True,
        shift_ok=True,
        linkedin="https://linkedin.com/in/rani",
        github="https://github.com/rani",
        cv_path="/tmp/cv.pdf",
    )


def job(portal: str = "ats") -> Job:
    return Job(
        portal=portal,
        external_id="fixture-1",
        title="Backend Engineer",
        company="PT Contoh Data",
        url="https://example.test/job/1",
        description="python sql postgres",
    )


def config() -> Config:
    return Config(profile=profile())


def filled_required(plans: list[Plan], fields) -> set[str]:
    filled = {
        item.field.caption
        for item in plans
        if item.action in ("fill", "select", "choose", "check", "upload")
    }
    required = {field.caption for field in fields if field.required and field.writable}
    return required - filled


@pytest.mark.parametrize("path", FORMS, ids=lambda item: item.stem)
def test_fixture_is_answerable_from_profile(path: Path):
    raw = fields_from_html(path.read_text(encoding="utf-8"))
    fields = parse_fields(raw)
    assert fields, f"fixture {path.name} has no fields"
    plans, unknown = plan_fields(fields, config(), {}, LETTER, job(path.stem))
    missing = filled_required(plans, fields)
    assert not missing, f"{path.name}: required fields not planned: {sorted(missing)}"
    assert not unknown, f"{path.name}: unknown fields: {unknown}"
    assert all(item.confidence >= 0.75 for item in plans if item.field.required)


def test_fixture_has_text_inputs_in_every_board():
    for path in FORMS:
        raw = fields_from_html(path.read_text(encoding="utf-8"))
        types = {field["type"] for field in raw}
        assert "text" in types or "email" in types, path.name


@pytest.mark.skipif(shutil.which("google-chrome") is None, reason="Chrome not installed")
def test_live_snapshot_js_matches_python_parser_on_every_fixture():
    """The JavaScript snapshot and the offline parser must see the same fields."""
    from playwright.sync_api import sync_playwright

    from lamarin.agent import SNAPSHOT_JS

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=shutil.which("google-chrome"), headless=True, args=["--no-sandbox"]
        )
        page = browser.new_page()
        for path in FORMS:
            html = path.read_text(encoding="utf-8")
            page.set_content(html)
            raw = page.evaluate(SNAPSHOT_JS) or []
            fields = parse_fields([{**item, "frame": 0} for item in raw])
            plans, unknown = plan_fields(fields, config(), {}, LETTER, job(path.stem))
            missing = filled_required(plans, fields)
            assert not missing, f"{path.name} (live snapshot): not planned: {sorted(missing)}"
            assert not unknown, f"{path.name} (live snapshot): unknown: {unknown}"
        browser.close()
