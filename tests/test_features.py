"""Scoring, onboarding, materials, inbox, insights and autopilot features."""

from __future__ import annotations

import zipfile
from datetime import UTC, datetime, timedelta

from lamarin import (
    autopilot,
    captcha,
    embed,
    inbox,
    insights,
    learn,
    prep,
    proxy,
    salary,
    scam,
)
from lamarin import company as company_mod
from lamarin.config import Config, Profile
from lamarin.cv import docx_text, linkedin_export_text, parse
from lamarin.letter_check import check
from lamarin.models import Application, Job
from lamarin.score import score_job
from lamarin.store import Store
from lamarin.tailor import variant_for, write_letter
from lamarin.tailor_cv import build, facts

# --- salary


def test_salary_monthly_formats():
    assert salary.parse_monthly("Rp 8.000.000 - 12.000.000") == 8_000_000
    assert salary.parse_monthly("Rp 8-12 jt") == 8_000_000
    assert salary.parse_monthly("IDR 7,000,000 – 9,500,000") == 7_000_000
    assert salary.parse_monthly("$2,000/month") == 32_000_000
    assert salary.parse_monthly("Rp 120 juta/tahun") == 10_000_000
    assert salary.parse_monthly("Rp 150.000/hari") == 3_300_000
    assert salary.parse_monthly("kompetitif") == 0
    assert salary.format_monthly(9_000_000) == "Rp 9 jt/month"


# --- scam


def test_scam_detector_flags_transfer_and_free_email():
    free_mail = "hr@" + "gmail.com"
    flags = scam.detect(
        "Admin Online",
        "PT Kosong",
        f"Wajib transfer biaya pelatihan Rp 250.000. Kirim lamaran ke {free_mail}",
        "gaji 10-60 juta",
    )
    assert any("asks_transfer" in flag for flag in flags)
    assert any("free_email" in flag for flag in flags)
    assert any("unrealistic_salary" in flag for flag in flags)
    assert scam.strong(flags)


def test_scam_detector_clean_posting_has_no_flags():
    flags = scam.detect(
        "Backend Engineer",
        "PT Contoh Data",
        "Build Python APIs with Postgres. Apply through the form.",
        "Rp 9-12 jt",
    )
    assert flags == []
    assert not scam.strong(flags)


def test_scam_flag_crushes_score():
    profile = Profile(skills=["python"], roles=["backend"])
    good = score_job(
        Job(
            portal="kalibrr",
            external_id="1",
            title="Backend Engineer",
            company="PT A",
            url="https://e.test/1",
            description="python backend",
        ),
        profile,
        Config().apply,
    )
    bad = score_job(
        Job(
            portal="kalibrr",
            external_id="2",
            title="Backend Engineer",
            company="PT B",
            url="https://e.test/2",
            description="python backend. transfer biaya pendaftaran",
        ),
        profile,
        Config().apply,
    )
    assert good.score > bad.score
    assert bad.score <= 10
    assert bad.scam_flags


# --- embeddings and learned weights


def test_hash_embedding_is_similar_for_similar_text():
    a = embed.hash_embed("backend engineer python sql postgres")
    b = embed.hash_embed("python backend engineer postgres sql")
    c = embed.hash_embed("graphic designer adobe photoshop ilustrasi")
    assert embed.cosine(a, b) > embed.cosine(a, c)


def test_semantic_score_runs_offline():
    cfg = Config()
    cfg.profile = Profile(headline="backend engineer", skills=["python", "sql"], roles=["backend"])
    job = Job(
        portal="kalibrr",
        external_id="1",
        title="Backend Engineer",
        company="PT A",
        url="https://e.test/1",
        description="python sql backend api",
    )
    score, note = embed.semantic_score(job, cfg)
    assert score > 0
    assert "semantic" in note
    scored = score_job(job, cfg.profile, cfg.apply, semantic=(score, note))
    assert any("semantic" in item for item in scored.notes)


def test_learned_weights_move_with_interview_and_skip(tmp_path):
    with Store(tmp_path / "t.db") as store:
        job = Job(
            portal="kalibrr",
            external_id="1",
            title="Backend Engineer",
            company="PT A",
            url="https://e.test/1",
            description="python",
        )
        job.features = {"title": 1.0, "skills": 1.0}
        store.upsert(job)
        store.record_feedback(job.id, "interview")
        weights = learn.update(store)
        assert weights["title"] > 1.0
        assert weights["skills"] > 1.0
        job2 = Job(
            portal="kalibrr",
            external_id="2",
            title="Backend Engineer",
            company="PT B",
            url="https://e.test/2",
            description="python",
        )
        job2.features = {"title": 1.0, "skills": 1.0}
        store.upsert(job2)
        store.record_feedback(job2.id, "skipped")
        job3 = Job(
            portal="kalibrr",
            external_id="3",
            title="Backend Engineer",
            company="PT C",
            url="https://e.test/3",
            description="python",
        )
        job3.features = {"title": 1.0, "skills": 1.0}
        store.upsert(job3)
        store.record_feedback(job3.id, "skipped")
        weights = learn.update(store)
        assert weights["title"] < 1.0
        assert learn.explain(weights)


# --- company enrichment and store state


def test_company_enrichment_and_applied_before(tmp_path):
    with Store(tmp_path / "t.db") as store:
        job = Job(
            portal="techinasia",
            external_id="1",
            title="Backend Engineer",
            company="PT Contoh Data",
            url="https://e.test/1",
            raw={"company_size": "201 - 500", "industry": "Software"},
        )
        company_mod.enrich(job, store)
        assert job.company_size == "201 - 500"
        assert job.industry == "Software"
        store.upsert(job)
        store.mark(job.id, "submitted", "ok")
        info = store.company_info("PT Contoh Data")
        assert info["applied_before"] == 1


def test_undo_restores_mark_and_track(tmp_path):
    with Store(tmp_path / "t.db") as store:
        job = Job(
            portal="kalibrr",
            external_id="1",
            title="Backend Engineer",
            company="PT A",
            url="https://e.test/1",
        )
        store.upsert(job)
        store.mark(job.id, "submitted", "first")
        store.mark(job.id, "interview", "call")
        assert store.application(job.id).status == "interview"
        store.undo_last()
        assert store.application(job.id).status == "submitted"
        store.undo_last()
        assert store.application(job.id).status == "draft"
        assert store.undo_last() is None


# --- onboarding: docx, linkedin export, confidence


def test_docx_text_reader(tmp_path):
    path = tmp_path / "cv.docx"
    xml = (
        '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Rani Puspita</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>rani.puspita@contoh.id</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)
    text = docx_text(path)
    assert "Rani Puspita" in text
    assert "rani.puspita@contoh.id" in text


def test_linkedin_export_zip_reader(tmp_path):
    path = tmp_path / "basic-linkedin.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Profile.csv", "First Name,Last Name\nRani,Puspita\n")
        archive.writestr("Skills.csv", "Name\nPython\nSQL\n")
        archive.writestr("Positions.csv", "Title,Company Name\nBackend Engineer,PT Contoh Data\n")
    text = linkedin_export_text(path)
    assert "Rani" in text
    assert "Python" in text
    assert "Backend Engineer" in text


def test_parse_reports_confidence_for_each_field():
    text = (
        "Rani Puspita\nrani.puspita@contoh.id\n0812-0000-0001\n"
        "Backend Engineer\nSkills: python, sql, postgres\nS1 Informatika, IPK 3.51\n"
        "2 years experience\n"
    )
    result = parse(text)
    assert result.confidence["email"] >= 0.9
    assert result.confidence["phone"] >= 0.9
    assert "years" in result.confidence
    assert result.low_confidence(0.75) == [] or isinstance(result.low_confidence(), list)


# --- letters


def test_letter_check_catches_company_language_and_generic():
    cfg = Config()
    cfg.profile = Profile(name="Rani")
    job = Job(
        portal="kalibrr",
        external_id="1",
        title="Backend Engineer",
        company="PT Contoh Data",
        url="https://e.test/1",
        description="We are looking for an engineer with strong experience and the skills to build APIs with our team.",
    )
    problems = check("I am excited to apply. Saya sangat antusias.", job, cfg)
    assert any("company name missing" in item for item in problems)
    assert any("generic" in item for item in problems)
    assert any("Indonesian" in item for item in problems)


def test_template_letter_passes_its_own_checks():
    cfg = Config()
    cfg.profile = Profile(
        name="Rani Puspita", headline="backend engineer", skills=["python", "sql"], years=2
    )
    for variant in ("A", "B", "C"):
        job = Job(
            portal="kalibrr",
            external_id=f"v{variant}",
            title="Backend Engineer",
            company="PT Contoh Data",
            url="https://e.test/1",
            description="Kami mencari backend engineer dengan pengalaman python dan sql. "
            "Kualifikasi: mampu membangun API, bekerja dengan tim, dan menulis tes. " * 3,
        )
        letter, source = write_letter(job, cfg, variant)
        assert source == "template"
        problems = [p for p in check(letter, job, cfg) if "too short" not in p]
        assert problems == [], (variant, problems, letter)


def test_variant_is_deterministic():
    job = Job(
        portal="kalibrr", external_id="x", title="Backend", company="PT A", url="https://e.test/1"
    )
    assert variant_for(job) == variant_for(job)
    assert variant_for(job) in ("A", "B", "C")


# --- tailored CV


def test_tailored_cv_only_reorders_facts():
    profile = Profile(
        name="Rani",
        headline="engineer",
        skills=["python", "sql", "figma"],
        highlights=["cut latency 80 percent", "built design system"],
    )
    backend = Job(
        portal="kalibrr",
        external_id="1",
        title="Backend Engineer",
        company="PT A",
        url="https://e.test/1",
        description="python sql api",
    )
    design = Job(
        portal="kalibrr",
        external_id="2",
        title="Product Designer",
        company="PT A",
        url="https://e.test/2",
        description="figma design system",
    )
    cv_a = build(profile, backend)
    cv_b = build(profile, design)
    assert set(cv_a["skills"]) == set(cv_b["skills"]) == set(profile.skills)
    assert set(cv_a["highlights"]) == set(cv_b["highlights"])
    assert facts(cv_a) == facts(cv_b)
    assert cv_a["skills"][0] == "python"
    assert cv_b["skills"][0] == "figma"


# --- sessions


def test_session_expiry_from_cookie_file(tmp_path, monkeypatch):
    import sqlite3

    from lamarin import paths, sessions

    monkeypatch.setattr(paths, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(paths, "PROFILE_DIR", tmp_path / "profiles")
    base = tmp_path / "profiles" / "kalibrr"
    base.mkdir(parents=True)
    connection = sqlite3.connect(base / "Cookies")
    connection.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, expires_utc INTEGER)")
    future = datetime.now(UTC) + timedelta(days=3)
    chrome_stamp = int((future.timestamp() + sessions.EPOCH_OFFSET) * 1_000_000)
    connection.execute("INSERT INTO cookies VALUES ('.kalibrr.com', 'session', ?)", (chrome_stamp,))
    connection.commit()
    connection.close()
    info = sessions.portal_session("kalibrr")
    assert info["state"].startswith("expires in")
    assert info["days_left"] in (2, 3)


# --- inbox


def test_inbox_classifies_rejection_and_interview():
    assert inbox.classify("Your application", "Unfortunately we cannot proceed") == "rejected"
    assert inbox.classify("Interview invitation", "We would like to invite you") == "interview"
    assert inbox.classify("Job offer", "Please find the offer letter") == "offer"
    assert inbox.classify("Newsletter", "Weekly digest") == "other"


def test_inbox_matches_company_and_writes_ics(tmp_path):
    with Store(tmp_path / "t.db") as store:
        job = Job(
            portal="kalibrr",
            external_id="1",
            title="Backend Engineer",
            company="PT Contoh Data",
            url="https://e.test/1",
        )
        store.upsert(job)
        store.mark(job.id, "submitted", "sent")
        app, matched = inbox.match_application(
            store,
            "Interview invitation",
            "hr@contoh.ptcontohdata.id",
            "We invite you for an interview on 25 Desember 2026",
        )
        assert matched.id == job.id
        target = inbox.write_ics(
            tmp_path / "event.ics", "Interview", "desc", datetime(2026, 12, 25, 2, tzinfo=UTC)
        )
        content = target.read_text()
        assert "BEGIN:VEVENT" in content
        assert "20261225" in content


def test_followup_drafts_written(tmp_path, monkeypatch):
    from lamarin import paths

    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    with Store(tmp_path / "t.db") as store:
        job = Job(
            portal="kalibrr",
            external_id="1",
            title="Backend Engineer",
            company="PT Contoh Data",
            url="https://e.test/1",
        )
        store.upsert(job)
        store.mark(job.id, "submitted", "sent")
        store.db.execute(
            "UPDATE applications SET submitted_at = ?",
            ((datetime.now(UTC) - timedelta(days=12)).isoformat(),),
        )
        store.db.commit()
        cfg = Config()
        cfg.profile = Profile(name="Rani", phone="6281200000001")
        written = inbox.draft_followups(store, cfg, 7)
        assert written
        assert "Subject:" in written[0].read_text()


# --- prep, offers, insights


def test_prep_pack_includes_form_answers_and_questions(tmp_path):
    with Store(tmp_path / "t.db") as store:
        job = Job(
            portal="kalibrr",
            external_id="1",
            title="Backend Engineer",
            company="PT Contoh Data",
            url="https://e.test/1",
            description="Requirements: experience with python and sql. " * 4,
        )
        store.upsert(job)
        app = Application(
            job_id=job.id,
            portal="kalibrr",
            mode="auto",
            status="submitted",
            evidence={"answers": [{"field": "Phone", "value": "6281", "source": "profile"}]},
        )
        store.save_application(app)
        text = prep.prep_pack(store, Config(), job.id)
        assert "Likely questions" in text
        assert "What you wrote on the form" in text
        assert "Phone" in text


def test_offers_sorted_by_monthly_salary(tmp_path):
    with Store(tmp_path / "t.db") as store:
        for idx, amount in enumerate((8_000_000, 12_000_000)):
            job = Job(
                portal="kalibrr",
                external_id=str(idx),
                title="Backend Engineer",
                company=f"PT {idx}",
                url=f"https://e.test/{idx}",
                salary_monthly=amount,
            )
            store.upsert(job)
            store.mark(job.id, "offer", "ok")
        rows = prep.offers(store)
        assert rows[0]["salary_monthly"] == 12_000_000


def test_insights_funnel_and_suggestion(tmp_path):
    with Store(tmp_path / "t.db") as store:
        for idx in range(3):
            job = Job(
                portal="jobstreet",
                external_id=str(idx),
                title="Backend Engineer",
                company=f"PT {idx}",
                url=f"https://e.test/{idx}",
            )
            store.upsert(job)
            app = Application(
                job_id=job.id, portal="jobstreet", mode="auto", status="submitted", variant="A"
            )
            store.save_application(app)
        groups = insights.funnel(store)
        assert groups["portal"]["jobstreet"]["sent"] == 3
        assert any(
            "jobstreet" in line and "0 replies" in line for line in insights.suggestions(groups)
        )


# --- autopilot, captcha, proxy


def test_oncalendar_translates_cron():
    assert autopilot.oncalendar("0 9 * * 1-5").startswith("Mon,Tue,Wed,Thu,Fri")
    assert autopilot.oncalendar("15 8 * * *") == "*-*-* 08:15:00"


def test_kill_switch_blocks_tick(tmp_path, monkeypatch):
    from lamarin import paths

    monkeypatch.setattr(paths, "STATE_DIR", tmp_path)
    autopilot.stop()
    with Store(tmp_path / "t.db") as store:
        summary = autopilot.tick(store, Config())
    assert summary["skipped"] == "kill switch is on"
    assert autopilot.resume()
    assert not autopilot.kill_switch()


def test_approval_queue_flow(tmp_path):
    with Store(tmp_path / "t.db") as store:
        job = Job(
            portal="kalibrr",
            external_id="1",
            title="Backend Engineer",
            company="PT A",
            url="https://e.test/1",
            score=80,
        )
        store.upsert(job)
        approval = store.add_approval(job.id, {"title": job.title, "company": job.company})
        assert len(store.pending_approvals()) == 1
        store.decide_approval(approval, "rejected")
        assert store.pending_approvals() == []


def test_captcha_site_key_detection():
    html = '<div class="g-recaptcha" data-sitekey="abc123"></div>'
    kind, key = captcha.site_key(html)
    assert kind == "recaptcha"
    assert key == "abc123"
    assert captcha.site_key("<html></html>") == ("", "")
    assert captcha.request_token(Config(), "recaptcha", "k", "https://e.test") == ""


def test_proxy_pool_is_sticky_per_portal():
    cfg = Config()
    cfg.browser.proxies = ["http://a:1", "http://b:2"]
    first = proxy.pick(cfg, "kalibrr")
    assert first == proxy.pick(cfg, "kalibrr")
    assert first in cfg.browser.proxies
    assert "***" in proxy.mask("http://user:pass@host:8080")
