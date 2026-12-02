"""Scoring must be explainable: what raised the score, what lowered it."""

from dataclasses import replace

from lamarin.config import Apply, Profile
from lamarin.models import Job
from lamarin.score import job_level, parse_salary, rank, score_job


def make_job(**kwargs) -> Job:
    base = Job(
        portal="kalibrr",
        external_id="1",
        title="Backend Engineer",
        company="PT Contoh Data",
        url="https://example.test/job/1",
        description="python sql postgres rest api",
    )
    return replace(base, **kwargs)


def test_parse_salary_full_rupiah():
    assert parse_salary("Rp 8.000.000 - 12.000.000") == 8.0


def test_parse_salary_millions():
    assert parse_salary("gaji 9-11 juta") == 9.0


def test_parse_salary_empty():
    assert parse_salary("") is None
    assert parse_salary("kompetitif") is None


def test_job_level_detected():
    assert job_level(make_job(title="Senior Backend Engineer")) == 3
    assert job_level(make_job(title="Magang Data Analyst")) == 0
    assert job_level(make_job(title="Backend Engineer")) is None


def test_score_high_on_good_match():
    profile = Profile(
        skills=["python", "sql", "postgres"],
        roles=["backend"],
        locations=["jakarta"],
        seniority="junior",
    )
    job = score_job(make_job(location="Jakarta"), profile, Apply())
    assert job.score >= 60
    assert any("title match" in note for note in job.notes)


def test_score_drops_on_blacklist():
    profile = Profile(skills=["python"], roles=["backend"])
    job = score_job(make_job(title="Sales Kanvas Backend"), profile, Apply())
    assert job.score < 40
    assert any("blacklist" in note for note in job.notes)


def test_too_many_levels_lower_score():
    profile = Profile(skills=["python"], roles=["backend"], seniority="junior")
    junior = score_job(make_job(title="Junior Backend Engineer"), profile, Apply())
    senior = score_job(make_job(title="Senior Backend Engineer"), profile, Apply())
    assert junior.score > senior.score


def test_rank_sorted_descending():
    profile = Profile(skills=["python"], roles=["backend"])
    jobs = rank(
        [
            make_job(external_id="a", title="Marketing"),
            make_job(external_id="b", title="Backend Engineer"),
        ],
        profile,
        Apply(),
    )
    assert jobs[0].title == "Backend Engineer"
