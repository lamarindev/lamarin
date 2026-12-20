"""ATS CV check, daily dashboard, and follow-up cadence."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

from lamarin import cvcheck, daily
from lamarin.config import Config, Profile
from lamarin.models import Application, Job
from lamarin.store import Store


def make_job(**overrides) -> Job:
    data = {
        "portal": "kalibrr",
        "external_id": "ats-1",
        "title": "Backend Engineer",
        "company": "PT Contoh Data",
        "url": "https://e.test/1",
        "location": "Jakarta",
        "description": (
            "We need a Backend Engineer with Python, SQL, PostgreSQL, Docker, Kubernetes and "
            "Terraform. Build REST APIs and own the service in production. Kubernetes runs on AWS."
        ),
        "skills": ["Python", "SQL", "Kubernetes"],
        "score": 74,
    }
    data.update(overrides)
    return Job(**data)


def make_profile(**overrides) -> Profile:
    data = {
        "name": "Rani Puspita",
        "email": "rani@contoh.id",
        "phone": "6281200000001",
        "skills": ["python", "sql", "postgres", "docker"],
        "roles": ["backend"],
        "highlights": [
            "cut endpoint response time from 900ms to 180ms for 12k users",
            "built an internal job scraper used by 3 teams every week",
        ],
        "education": "S1",
        "major": "Informatics",
        "cv_path": "/tmp/lamarin-cv-test.pdf",
    }
    data.update(overrides)
    return Profile(**data)


# --- ATS check


def test_cvcheck_reports_missing_keywords_and_valid_shape():
    result = cvcheck.audit(make_profile(), make_job())
    assert 0 <= result["score"] <= 100
    assert result["label"] in ("strong", "fair", "weak")
    assert "python" in result["keywords"]["matched"]
    assert "kubernetes" in result["keywords"]["missing"]
    assert "terraform" in result["keywords"]["missing"]
    assert result["keywords"]["total"] >= 4
    assert all({"id", "label", "status", "detail"} <= set(item) for item in result["checks"])
    json.dumps(result)


def test_cvcheck_score_rises_when_true_skills_are_added():
    before = cvcheck.audit(make_profile(), make_job())
    after = cvcheck.audit(
        make_profile(skills=["python", "sql", "postgres", "docker", "kubernetes", "terraform"]),
        make_job(),
    )
    assert after["score"] > before["score"]
    assert "kubernetes" not in after["keywords"]["missing"]
    assert "terraform" not in after["keywords"]["missing"]
    assert after["coverage"] > before["coverage"]


def test_cvcheck_flags_contact_gaps_with_a_fix_command():
    result = cvcheck.audit(make_profile(phone="", email=""), make_job())
    contact = next(item for item in result["checks"] if item["id"] == "contact")
    assert contact["status"] == "fail"
    assert "phone" in contact["detail"] or "email" in contact["detail"]
    assert "lamarin config set profile." in contact["fix"]


def test_cvcheck_flags_unmeasured_and_wrong_length_highlights():
    weak = cvcheck.audit(make_profile(highlights=["did work"]), make_job())
    impact = next(item for item in weak["checks"] if item["id"] == "impact")
    bullets = next(item for item in weak["checks"] if item["id"] == "bullets")
    assert impact["status"] == "fail"
    assert bullets["status"] == "warn"
    strong = cvcheck.audit(
        make_profile(highlights=["cut API latency by 40 percent across 3 services"]), make_job()
    )
    assert next(item for item in strong["checks"] if item["id"] == "impact")["status"] == "pass"
    assert next(item for item in strong["checks"] if item["id"] == "bullets")["status"] == "pass"


def test_cvcheck_flags_cv_past_one_page():
    many = [
        f"built service {index} that cut latency by {index + 10} percent across teams"
        for index in range(8)
    ]
    result = cvcheck.audit(make_profile(highlights=many), make_job())
    length = next(item for item in result["checks"] if item["id"] == "length")
    assert length["status"] == "warn"
    assert "past one page" in length["detail"]


def test_cvcheck_handles_a_posting_with_no_keywords():
    job = make_job(title="Staff", description="", skills=[])
    result = cvcheck.audit(make_profile(), job)
    keywords = next(item for item in result["checks"] if item["id"] == "keywords")
    assert keywords["status"] == "pass"
    assert result["keywords"]["total"] == 0


# --- daily snapshot


def test_today_on_empty_profile_points_to_init(tmp_path):
    with Store(tmp_path / "t.db") as store:
        snap = daily.snapshot(store, Config(), sessions=[])
    assert snap["needs"][0]["kind"] == "profile"
    assert snap["needs"][0]["command"] == "lamarin init"
    assert snap["ready"] == []


def test_today_collects_approvals_questions_followups_and_ready_jobs(tmp_path):
    cv_file = tmp_path / "cv.pdf"
    cv_file.write_bytes(b"%PDF-1.4 test")
    cfg = Config()
    cfg.profile = make_profile(cv_path=str(cv_file))
    with Store(tmp_path / "t.db") as store:
        job = make_job()
        store.upsert(job)
        store.score(job)
        store.add_approval(job.id, {"title": job.title, "company": job.company, "score": job.score})
        store.remember_question("What is your expected salary?")
        old = (datetime.now(UTC) - timedelta(days=12)).isoformat()
        done = make_job(external_id="old-1", title="Data Engineer", score=70)
        store.upsert(done)
        store.save_application(
            Application(
                job_id=done.id,
                portal=done.portal,
                mode="auto",
                status="submitted",
                submitted_at=old,
            )
        )
        snap = daily.snapshot(store, cfg, sessions=[])

    kinds = {item["kind"] for item in snap["needs"]}
    assert {"approvals", "questions", "followups"} <= kinds
    assert any(item["command"] == "lamarin approvals list" for item in snap["needs"])
    assert any("lamarin answer set" in item["command"] for item in snap["needs"])
    assert any(item["command"] == "lamarin followup --draft" for item in snap["needs"])
    assert snap["ready"][0]["id"] == job.id[:8]
    assert snap["ready"][0]["command"].startswith("lamarin apply ")
    assert snap["waiting"]["approvals_pending"] == 1
    assert snap["waiting"]["followups_due"] == 1
    assert snap["waiting"]["questions_waiting"] == 1
    assert snap["quota"]["used_today"] == 1
    json.dumps(snap)


def test_today_flags_expired_session_and_skips_closed_or_scam_jobs(tmp_path):
    cv_file = tmp_path / "cv.pdf"
    cv_file.write_bytes(b"%PDF-1.4 test")
    cfg = Config()
    cfg.profile = make_profile(cv_path=str(cv_file))
    with Store(tmp_path / "t.db") as store:
        good = make_job(score=70, title="Backend Engineer")
        closed = make_job(
            external_id="closed", score=90, title="Closed Role", closes_at="2020-01-01"
        )
        scam = make_job(external_id="scam", score=85, title="Scam Role", company="PT Lain")
        scam.scam_flags = ["asks_transfer"]
        for job in (good, closed, scam):
            store.upsert(job)
            store.score(job)
        snap = daily.snapshot(
            store, cfg, sessions=[{"portal": "kalibrr", "state": "expired", "days_left": -1}]
        )
    assert any(item["kind"] == "sessions" and "kalibrr" in item["text"] for item in snap["needs"])
    assert [item["id"] for item in snap["ready"]] == [good.id[:8]]


def test_today_no_jobs_suggests_search(tmp_path):
    cv_file = tmp_path / "cv.pdf"
    cv_file.write_bytes(b"%PDF-1.4 test")
    cfg = Config()
    cfg.profile = make_profile(cv_path=str(cv_file), roles=["data engineer"])
    with Store(tmp_path / "t.db") as store:
        snap = daily.snapshot(store, cfg, sessions=[])
    item = next(item for item in snap["needs"] if item["kind"] == "search")
    assert item["command"] == 'lamarin search "data engineer"'


# --- follow-up cadence


def test_followup_mark_and_snooze_remove_it_from_due(tmp_path):
    with Store(tmp_path / "t.db") as store:
        job = make_job()
        store.upsert(job)
        old = (datetime.now(UTC) - timedelta(days=12)).isoformat()
        store.save_application(
            Application(
                job_id=job.id, portal=job.portal, mode="auto", status="submitted", submitted_at=old
            )
        )
        assert len(store.due_followups(7)) == 1

        store.mark_followup(job.id)
        assert store.followup_state(job.id)["sent_at"]
        assert store.due_followups(7) == []

        store.mark_followup(job.id, when=old)
        store.snooze_followup(job.id, (date.today() + timedelta(days=3)).isoformat())
        assert store.due_followups(7) == []

        store.snooze_followup(job.id, (date.today() - timedelta(days=1)).isoformat())
        assert len(store.due_followups(7)) == 1
