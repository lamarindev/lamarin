"""Company ATS: URL detection, payload parsing, and one search round
through a fake httpx client."""

import httpx
import pytest

from lamarin.config import Config
from lamarin.human import Human
from lamarin.portals import ats
from lamarin.portals.ats import Ats, Board, detect, parse_board
from lamarin.store import Store

GH_ITEM = {
    "id": 8771512002,
    "title": "Backend Engineer, Orbit",
    "absolute_url": "https://job-boards.greenhouse.io/gitlab/jobs/8771512002",
    "updated_at": "2026-11-28T10:00:00-05:00",
    "location": {"name": "Remote, Canada"},
    "company_name": "GitLab",
    "content": "<p>Ruby, Go, PostgreSQL, Kafka</p>",
    "departments": [{"name": "Engineering"}],
}

LEVER_ITEM = {
    "id": "ad208490-4052-4f91-a57e-433f2d1e484b",
    "text": "Customer Success Manager",
    "hostedUrl": "https://jobs.lever.co/leverdemo/ad208490",
    "applyUrl": "https://jobs.lever.co/leverdemo/ad208490/apply",
    "categories": {"location": "Atlanta, Georgia", "commitment": "Full Time", "team": "CS"},
    "createdAt": 1764000000000,
    "workplaceType": "remote",
    "descriptionPlain": "Own onboarding and renewal.",
}

ASHBY_ITEM = {
    "id": "34413f8d-26bf-4bbc-8ade-eb309a0e2245",
    "title": "Software Engineer, Security",
    "jobUrl": "https://jobs.ashbyhq.com/ramp/34413f8d",
    "applyUrl": "https://jobs.ashbyhq.com/ramp/34413f8d/application",
    "location": "New York, NY",
    "isRemote": False,
    "employmentType": "FullTime",
    "department": "Engineering",
    "descriptionPlain": "Go, AWS, Terraform",
}

WD_ITEM = {
    "title": "Staff Software Engineer, Backend",
    "externalPath": "/job/New-York/Staff-Software-Engineer_JR369137-2",
    "locationsText": "New York - New York",
    "postedOn": "Posted Yesterday",
    "bulletFields": ["JR369137"],
}


def test_detect_greenhouse():
    board = detect("https://job-boards.greenhouse.io/gitlab/jobs/8771512002")
    assert board == Board("greenhouse", "gitlab")


def test_detect_lever():
    assert detect("https://jobs.lever.co/leverdemo/ad208490") == Board("lever", "leverdemo")


def test_detect_ashby():
    assert detect("https://jobs.ashbyhq.com/ramp/34413f8d") == Board("ashby", "ramp")


def test_detect_workday():
    url = "https://salesforce.wd12.myworkdayjobs.com/en-US/External_Career_Site/job/New-York/x_JR1"
    board = detect(url)
    assert board == Board(
        "workday", "salesforce.wd12.myworkdayjobs.com/salesforce/External_Career_Site"
    )


def test_detect_icims_known_but_unsupported():
    board = detect("https://careers-acme.icims.com/jobs/123/job")
    assert board is not None
    assert board.kind == "icims"
    with pytest.raises(ValueError):
        parse_board("https://careers-acme.icims.com/jobs/123/job")


def test_parse_spec():
    assert parse_board("greenhouse:gitlab") == Board("greenhouse", "gitlab")


def test_parse_spec_rejects_malformed_spec():
    with pytest.raises(ValueError):
        parse_board("greenhouse")
    with pytest.raises(ValueError):
        parse_board("monster:acme")


def test_workday_spec_needs_three_parts():
    with pytest.raises(ValueError):
        parse_board("workday:salesforce.wd12.myworkdayjobs.com")


def test_job_greenhouse():
    job = ats.job_from_greenhouse(Board("greenhouse", "gitlab"), GH_ITEM)
    assert job.portal == "ats"
    assert job.company == "GitLab"
    assert job.remote is True
    assert job.posted_at == "2026-11-28"
    assert "Ruby" in job.description
    assert job.id == ats.job_from_greenhouse(Board("greenhouse", "gitlab"), GH_ITEM).id


def test_job_lever():
    job = ats.job_from_lever(Board("lever", "leverdemo"), LEVER_ITEM)
    assert job.title == "Customer Success Manager"
    assert job.employment == "Full Time"
    assert job.location == "Atlanta, Georgia"
    assert job.raw["apply_url"].endswith("/apply")


def test_job_ashby():
    job = ats.job_from_ashby(Board("ashby", "ramp"), ASHBY_ITEM)
    assert job.company == "Ramp"
    assert job.remote is False
    assert job.employment == "FullTime"


def test_job_workday():
    board = Board("workday", "salesforce.wd12.myworkdayjobs.com/salesforce/External_Career_Site")
    job = ats.job_from_workday(board, WD_ITEM)
    assert job.company == "Salesforce"
    assert job.raw["req"] == "JR369137"
    assert job.url.startswith(
        "https://salesforce.wd12.myworkdayjobs.com/en-US/External_Career_Site/job/"
    )


def make_ctx(tmp_path, payload, host="boards-api.greenhouse.io"):
    def handler(request: httpx.Request) -> httpx.Response:
        if host in str(request.url):
            return httpx.Response(200, json=payload)
        return httpx.Response(404, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    cfg = Config()
    cfg.pacing.min_delay = 0
    cfg.pacing.max_delay = 0
    return ats.Ctx(
        cfg=cfg,
        store=Store(tmp_path / "t.db"),
        human=Human(min_delay=0, max_delay=0, seed=1),
        client=client,
    )


def test_search_greenhouse(tmp_path):
    ctx = make_ctx(tmp_path, {"jobs": [GH_ITEM]})
    ctx.cfg.ats.boards = ["greenhouse:gitlab"]
    jobs = Ats().search(ctx, "backend", 5)
    assert len(jobs) == 1
    assert jobs[0].title == "Backend Engineer, Orbit"
    ctx.client.close()


def test_search_drops_non_matching_keyword(tmp_path):
    ctx = make_ctx(tmp_path, {"jobs": [GH_ITEM]})
    ctx.cfg.ats.boards = ["greenhouse:gitlab"]
    assert Ats().search(ctx, "tidak-ada-yang-cocok", 5) == []
    ctx.client.close()


def test_search_with_no_boards_returns_nothing(tmp_path):
    ctx = make_ctx(tmp_path, {"jobs": [GH_ITEM]})
    ctx.cfg.ats.boards = []
    assert Ats().search(ctx, "backend", 5) == []
    ctx.client.close()
