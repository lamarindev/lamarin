"""Portal parsers, tested with data shaped like the real payload but
with invented contents."""

from lamarin.config import Config, Profile
from lamarin.portals.base import auto_status
from lamarin.portals.dealls import Dealls
from lamarin.portals.glints import Glints, slugify
from lamarin.portals.jobstreet import Jobstreet
from lamarin.portals.kalibrr import Kalibrr
from lamarin.portals.linkedin import Linkedin

KALIBRR_ITEM = {
    "id": 999001,
    "name": "Backend Engineer",
    "slug": "backend-engineer",
    "company": {"code": "pt-contoh"},
    "company_name": "PT Contoh Data",
    "google_location": {"address_components": {"city": "Jakarta Selatan"}},
    "is_work_from_home": True,
    "salary_shown": True,
    "base_salary": 9000000,
    "maximum_salary": 14000000,
    "tenure": "Full time",
    "activation_date": "2026-11-28T03:00:00+00:00",
    "description": "<p>Bangun API dengan Python</p>",
    "qualifications": "<ol><li>SQL</li></ol>",
    "job_sds_skills": ["python", "sql"],
}

DEALLS_DOC = {
    "id": "6ab0fe7bf3e62a0013955b85",
    "slug": "software-engineer-backend",
    "role": "Software Engineer Backend",
    "company": {"name": "PT Contoh Digital"},
    "city": {"name": "Jakarta Timur"},
    "workplaceType": "remote",
    "employmentTypes": ["fullTime"],
    "publishedAt": "2026-09-21T09:52:59.197Z",
    "salaryRange": {"start": 8000000, "end": 12000000},
    "skills": [{"name": "SQL"}, {"name": "Docker"}],
}

GLINTS_HTML = """
<html><body><script id="__NEXT_DATA__" type="application/json">
{"props":{"pageProps":{"initialJobs":{"jobsInPage":[
 {"id":"d29535e0-6471-4440-ad2e-0926231ef5c6","title":"Backend Golang",
  "workArrangementOption":"REMOTE","type":"FULL_TIME","createdAt":"2026-12-01T10:49:14Z",
  "skills":["Golang"],"company":{"name":"PT Contoh Teknologi","industry":{"name":"Software"}},
  "location":{"formattedName":"Tanah Abang, Jakarta Pusat"}}
]}}}}</script></body></html>
"""

LINKEDIN_HTML = """
<ul>
<li>
  <a class="base-card__full-link" href="https://id.linkedin.com/jobs/view/backend-engineer-at-pt-contoh-3901234567?trk=abc"></a>
  <h3 class="base-search-card__title">Backend Engineer</h3>
  <h4 class="base-search-card__subtitle"><a href="/company/contoh">PT Contoh Data</a></h4>
  <span class="job-search-card__location">Jakarta, Indonesia</span>
  <time datetime="2026-11-29">2 days ago</time>
</li>
</ul>
"""

JOBSTREET_CARD = {
    "title": "Backend Engineer",
    "href": "/job/96184568?type=standard&ref=search-standalone",
    "company": "PT Contoh Digital",
    "location": "Jakarta",
    "listed": "2d ago",
    "salary": "Rp 9.000.000",
    "teaser": "Bangun layanan pembayaran.",
}


def test_kalibrr_mapping():
    job = Kalibrr()._to_job(KALIBRR_ITEM)
    assert job.external_id == "999001"
    assert job.url == "https://www.kalibrr.com/c/pt-contoh/jobs/999001/backend-engineer"
    assert job.company == "PT Contoh Data"
    assert job.location == "Jakarta Selatan"
    assert job.remote is True
    assert job.salary == "Rp 9-14 jt"
    assert "<p>" not in job.description
    assert job.posted_at == "2026-11-28"


def test_dealls_mapping():
    job = Dealls()._to_job(DEALLS_DOC)
    assert job.company == "PT Contoh Digital"
    assert job.remote is True
    assert job.employment == "Full time"
    assert job.url == "https://dealls.com/loker/software-engineer-backend"
    assert job.skills == ["SQL", "Docker"]


def test_glints_page_satu():
    items = Glints._page_one(GLINTS_HTML)
    assert len(items) == 1
    job = Glints()._to_job(items[0])
    assert job.title == "Backend Golang"
    assert job.company == "PT Contoh Teknologi"
    assert (
        job.url
        == "https://glints.com/id/opportunities/jobs/backend-golang/d29535e0-6471-4440-ad2e-0926231ef5c6"
    )
    assert job.remote is True
    assert job.posted_at == "2026-12-01"


def test_glints_slug():
    assert slugify("Backend Golang (Remote)") == "backend-golang-remote"


def test_linkedin_parse():
    jobs = Linkedin()._parse(LINKEDIN_HTML)
    assert len(jobs) == 1
    assert jobs[0].external_id == "3901234567"
    assert jobs[0].company == "PT Contoh Data"
    assert jobs[0].posted_at == "2026-11-29"


def test_jobstreet_card():
    job = Jobstreet()._to_job(JOBSTREET_CARD)
    assert job.external_id == "96184568"
    assert job.url == "https://id.jobstreet.com/job/96184568"
    assert job.title == "Backend Engineer"


def test_letter_template_not_uniform():
    import random

    from lamarin.tailor import template_letter

    cfg = Config()
    cfg.profile = Profile(
        name="Nama Contoh",
        skills=["python", "sql"],
        highlights=["menurunkan waktu respons endpoint dari 900ms ke 180ms"],
    )
    job = Kalibrr()._to_job(KALIBRR_ITEM)
    first = template_letter(job, cfg, random.Random(1))
    second = template_letter(job, cfg, random.Random(2))
    assert first != second
    assert "Nama Contoh" in first
    assert "\u2014" not in first


def test_auto_status_only_claims_a_real_submission():
    assert auto_status("submit clicked", True) == "submitted"
    assert auto_status("submit clicked", False) == "failed"
    assert auto_status("captcha present", True) == "failed"
    assert auto_status("form filled, submit left to you", True) == "failed"
