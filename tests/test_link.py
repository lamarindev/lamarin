"""Self supplied job links: the portal is recognised, then turned into a minimal Job."""

import pytest

from lamarin.link import job_from_url, portal_for


@pytest.mark.parametrize(
    ("url", "portal"),
    [
        ("https://www.kalibrr.com/c/acme/jobs/123/backend", "kalibrr"),
        ("https://glints.com/id/opportunities/jobs/backend/abc-123", "glints"),
        ("https://dealls.com/loker/backend", "dealls"),
        ("https://id.jobstreet.com/id/job/12345", "jobstreet"),
        ("https://www.linkedin.com/jobs/view/123456", "linkedin"),
        ("https://boards.greenhouse.io/gitlab/jobs/7000001", "ats"),
        ("https://jobs.lever.co/leverdemo/abc", "ats"),
        ("https://jobs.ashbyhq.com/linear/3f2a1c", "ats"),
    ],
)
def test_portal_recognised_from_host(url, portal):
    assert portal_for(url) == portal


@pytest.mark.parametrize(
    "url",
    [
        "https://contoh.com/lowongan/1",
        "ftp://kalibrr.com/jobs/1",
        "bukan url",
        "",
    ],
)
def test_garbage_link_rejected(url):
    assert job_from_url(url) is None


def test_job_from_link_has_fields_the_agent_needs():
    job = job_from_url("https://www.kalibrr.com/c/acme/jobs/123/backend-engineer")
    assert job is not None
    assert job.portal == "kalibrr"
    assert job.url.startswith("https://")
    assert job.external_id == job.url
    assert len(job.id) == 16
    assert job.title
    assert job.raw["source"] == "manual link"


def test_two_different_links_become_two_jobs():
    satu = job_from_url("https://www.kalibrr.com/jobs/1")
    dua = job_from_url("https://www.kalibrr.com/jobs/2")
    assert satu and dua
    assert satu.id != dua.id
