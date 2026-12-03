"""Tables have to survive a normal 80 column terminal."""

from lamarin.models import Application, Job
from lamarin.report import apps_table, jobs_table


def make_job(score: int = 74) -> Job:
    return Job(
        portal="kalibrr",
        external_id="1",
        title="Backend Engineer",
        company="PT Contoh",
        url="https://example.test/1",
        location="Jakarta Selatan",
        posted_at="2026-12-01",
        score=score,
    )


def test_narrow_table_keeps_the_score_column():
    table = jobs_table([make_job()], "jobs", width=80)
    headers = [column.header for column in table.columns]
    assert headers == ["id", "score", "title", "company", "portal"]


def test_wide_table_keeps_location_and_date():
    table = jobs_table([make_job()], "jobs", width=120)
    headers = [column.header for column in table.columns]
    assert headers[-2:] == ["location", "posted"]


def test_score_header_has_room_for_the_word():
    table = jobs_table([make_job()], "jobs", width=80)
    score = [column for column in table.columns if column.header == "score"][0]
    assert score.width is not None
    assert score.width >= len("score")


def test_application_table_survives_a_narrow_terminal():
    row = (
        Application(job_id=make_job().id, portal="kalibrr", mode="assisted", status="ready"),
        make_job(),
    )
    table = apps_table([row], width=80)
    assert "created" not in [column.header for column in table.columns]
    assert "status" in [column.header for column in table.columns]
