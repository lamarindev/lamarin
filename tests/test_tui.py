"""TUI: panel layout, detail content, and an app that can actually start."""

import asyncio

from lamarin.models import Job
from lamarin.tui import ACCENT, MUTED, WARN, LamarinApp, detail_text, score_style


def sample(score: int = 72) -> Job:
    return Job(
        portal="kalibrr",
        external_id="1",
        title="Backend Engineer",
        company="PT Contoh",
        url="https://example.test/1",
        location="Jakarta",
        posted_at="2026-11-25",
        description="python sql postgres",
        score=score,
        notes=["title match: backend", "skill: python, sql"],
    )


def test_score_colour():
    assert score_style(80) == ACCENT
    assert score_style(60) == WARN
    assert score_style(10) == MUTED


def test_detail_has_title_score_and_url():
    plain = detail_text(sample()).plain
    assert "Backend Engineer" in plain
    assert "score" in plain and "72" in plain
    assert "title match: backend" in plain
    assert "example.test/1" in plain


def test_detail_without_description_still_works():
    job = sample()
    job.description = ""
    job.url = ""
    assert "Backend Engineer" in detail_text(job).plain


def test_app_mounts_and_lists_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr("lamarin.paths.DB_FILE", tmp_path / "t.db")
    monkeypatch.setattr("lamarin.config.paths.CONFIG_FILE", tmp_path / "config.toml")

    app = LamarinApp()

    async def run() -> tuple[int, str]:
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.query_one("#jobs")
            counters = app.query_one("#counters").render()
            return len(table.columns), str(counters)

    columns, counters = asyncio.run(run())
    assert columns >= 4
    assert "jobs" in counters
