"""Self supplied job links: the portal is recognised, then turned into a minimal Job."""

import httpx
import pytest

from lamarin.link import enrich, job_from_url, page_description, page_identity, portal_for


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


def test_link_job_does_not_use_the_hostname_as_the_company():
    job = job_from_url("https://www.kalibrr.com/c/acme/jobs/123/backend-engineer")
    assert job is not None
    assert job.company == ""


def test_page_identity_reads_open_graph():
    html = (
        '<html><head><meta property="og:title" content="Backend Engineer">'
        '<meta property="og:site_name" content="PT Contoh"></head></html>'
    )
    assert page_identity(html) == ("Backend Engineer", "PT Contoh")


def test_page_identity_splits_role_from_company():
    title, company = page_identity(
        "<head><title>Backend Engineer at PT Contoh | Kalibrr</title></head>"
    )
    assert title == "Backend Engineer"
    assert company == "PT Contoh"


def test_page_identity_drops_the_brand_suffix():
    title, _ = page_identity("<head><title>Data Engineer - Kalibrr</title></head>")
    assert title == "Data Engineer"


def test_page_identity_ignores_placeholder_titles():
    assert page_identity("<head><title>Job Application</title></head>")[0] == ""


def test_page_description_is_read_and_cleaned():
    html = '<head><meta name="description" content="  Build   backend services in Python. "></head>'
    assert page_description(html) == "Build backend services in Python."


def test_enrich_fills_title_and_company():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text='<head><meta property="og:title" content="Data Engineer">'
            '<meta property="og:site_name" content="PT Data">'
            '<meta name="description" content="Build data pipelines."></head>',
        )

    job = job_from_url("https://www.kalibrr.com/c/acme/jobs/1/unknown-slug")
    assert job is not None
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        enrich(job, client)
    assert job.title == "Data Engineer"
    assert job.company == "PT Data"
    assert job.description == "Build data pipelines."


def test_enrich_keeps_the_job_when_the_page_refuses():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="nope")

    job = job_from_url("https://www.kalibrr.com/c/acme/jobs/1/backend-engineer")
    assert job is not None
    before = job.title
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        enrich(job, client)
    assert job.title == before
    assert job.company == ""


def test_greenhouse_link_reads_the_board_api():
    """The page has no company name; the board API has the company and the description."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "/boards-api.greenhouse.io/" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "title": "Backend Engineer, Orbit",
                    "company_name": "GitLab",
                    "content": "&lt;p&gt;Build &lt;b&gt;Python&lt;/b&gt; services.&lt;/p&gt;",
                    "application_deadline": "2026-12-31",
                },
            )
        return httpx.Response(200, text="<head><title>Backend Engineer, Orbit</title></head>")

    job = job_from_url("https://job-boards.greenhouse.io/gitlab/jobs/8771512002")
    assert job is not None
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        enrich(job, client)
    assert job.title == "Backend Engineer, Orbit"
    assert job.company == "GitLab"
    assert "Python" in job.description
    assert "<" not in job.description
    assert job.closes_at == "2026-12-31"
