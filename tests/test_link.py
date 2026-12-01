"""Tautan lowongan yang dibawa sendiri: dikenali portalnya, lalu jadi Job minimal."""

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
def test_portal_dikenali_dari_host(url, portal):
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
def test_tautan_ngawur_ditolak(url):
    assert job_from_url(url) is None


def test_job_dari_tautan_punya_bagian_yang_dibutuhkan_agent():
    job = job_from_url("https://www.kalibrr.com/c/acme/jobs/123/backend-engineer")
    assert job is not None
    assert job.portal == "kalibrr"
    assert job.url.startswith("https://")
    assert job.external_id == job.url
    assert len(job.id) == 16
    assert job.title
    assert job.raw["sumber"] == "tautan manual"


def test_dua_tautan_berbeda_jadi_dua_job_berbeda():
    satu = job_from_url("https://www.kalibrr.com/jobs/1")
    dua = job_from_url("https://www.kalibrr.com/jobs/2")
    assert satu and dua
    assert satu.id != dua.id
