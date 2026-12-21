"""LinkedIn apply variants and email drafts, tested without a browser."""

from __future__ import annotations

import email
from pathlib import Path
from urllib.parse import quote

from lamarin.config import Config, Profile
from lamarin.models import Job
from lamarin.portals.base import apply_label_matches
from lamarin.portals.linkedin import (
    classify_application,
    decode_redirect,
    draft_email_application,
    email_application_address,
)


def _job() -> Job:
    return Job(
        portal="linkedin",
        external_id="4483530600",
        title="Software Engineer - Fullstack",
        company="Krom",
        url="https://www.linkedin.com/jobs/view/4483530600",
    )


def _config() -> Config:
    cfg = Config()
    cfg.profile = Profile(
        name="Rani Puspita",
        email="rani@contoh.id",
        phone="6281200000001",
        cv_path="/tmp/rani-cv.pdf",
    )
    return cfg


def test_decode_redirect_unwraps_linkedin_safety_go():
    target = "https://boards.greenhouse.io/acme/jobs/123?gh_src=linkedin"
    href = "https://www.linkedin.com/safety/go/?url=" + quote(target, safe="") + "&urlhash=x"
    assert decode_redirect(href) == target
    assert decode_redirect("https://www.linkedin.com/jobs/view/123") == ""
    assert (
        decode_redirect("https://careers-page.com/company/jobs/1")
        == "https://careers-page.com/company/jobs/1"
    )


def test_classify_prefers_applied_then_easy_apply():
    applied = classify_application([{"name": "Applied"}], "")
    assert applied["variant"] == "applied"
    easy = classify_application(
        [
            {"name": "Apply on company website"},
            {"name": "Easy Apply", "aria": "Easy Apply to this job"},
        ],
        "",
    )
    assert easy["variant"] == "easy_apply"
    assert easy["channel"] == "easy_apply"


def test_classify_external_ats_board_and_unknown():
    ats = classify_application(
        [
            {
                "name": "Apply on company website",
                "href": "https://www.linkedin.com/safety/go/?url="
                + quote("https://job-boards.greenhouse.io/acme/jobs/123", safe=""),
            }
        ],
        "",
    )
    assert ats["variant"] == "external"
    assert ats["channel"] == "ats"
    assert ats["kind"] == "greenhouse"
    assert ats["target"] == "https://job-boards.greenhouse.io/acme/jobs/123"

    board = classify_application(
        [
            {
                "name": "Apply on company website",
                "href": "https://www.linkedin.com/safety/go/?url="
                + quote("https://www.kalibrr.com/c/acme/jobs/42/fullstack", safe=""),
            }
        ],
        "",
    )
    assert board["variant"] == "external"
    assert board["channel"] == "board"
    assert board["portal"] == "kalibrr"

    unknown = classify_application(
        [
            {
                "name": "Apply on company website",
                "href": "https://www.linkedin.com/safety/go/?url="
                + quote("https://acme.careers-page.com/jobs/42", safe=""),
            }
        ],
        "",
    )
    assert unknown["variant"] == "external"
    assert unknown["channel"] == "unknown"
    assert unknown["target"] == "https://acme.careers-page.com/jobs/42"


def test_classify_email_instruction_and_ignore_contact_only_email():
    posting = (
        "How To Apply\nIf you're interested in this role, please send your CV and "
        "Cover Letter to ame@contoh.id."
    )
    result = classify_application(
        [
            {
                "name": "Apply",
                "href": "https://www.linkedin.com/safety/go/?url="
                + quote("https://acme.example/jobs/1", safe=""),
            }
        ],
        posting,
    )
    assert result["variant"] == "email"
    assert result["email"] == "ame@contoh.id"
    assert email_application_address("Questions? Email hr@contoh.id") == ""
    assert email_application_address(posting) == "ame@contoh.id"


def test_classify_manual_without_controls():
    result = classify_application([], "No apply button here")
    assert result["variant"] == "manual"
    assert result["channel"] == "manual"


def test_apply_label_matches_short_controls_only():
    assert apply_label_matches("Apply", "Apply")
    assert apply_label_matches("Easy Apply to this job", "Apply")
    assert apply_label_matches("Apply on company website", "Apply")
    assert not apply_label_matches(
        "Software Engineer - Fullstack Krom Jakarta, Indonesia Apply with ease", "Apply"
    )
    assert not apply_label_matches("", "Apply")


def test_email_draft_is_ready_to_send_without_smtp(tmp_path: Path):
    job = _job()
    cfg = _config()
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF-1.4\ncontoh\n")
    draft = draft_email_application(
        job,
        cfg,
        "Halo Tim Rekrutmen,\n\nSaya berminat pada posisi ini.",
        "hr@contoh.id",
        str(cv),
        folder=tmp_path / "drafts",
    )
    assert draft.exists()
    message = email.message_from_bytes(draft.read_bytes())
    assert message["To"] == "hr@contoh.id"
    assert message["From"] == "rani@contoh.id"
    assert message["X-Unsent"] == "1"
    assert "Software Engineer - Fullstack" in message["Subject"]
    parts = [part.get_filename() for part in message.walk() if part.get_filename()]
    assert parts == ["cv.pdf"]
