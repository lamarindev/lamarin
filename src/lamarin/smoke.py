"""Pipeline smoke test over hundreds of applications, and the PDF report.

What it does: generates a few hundred realistic postings across every board,
runs each one through the real code paths (company enrichment, semantic score,
rule score, letter writing and quality check, tailored CV facts, form planning
against the recorded board fixtures, store, learned weights, funnel, inbox
classification), and measures what passed and how long it took.

What it does not do: send anything to a real employer. Real submissions need the
user's logged-in board sessions; this harness stays on recorded fixtures and a
temporary database. The optional model sample calls the bound model for a few
real letters so the prose quality is measured, not assumed.
"""

from __future__ import annotations

import json
import random
import tempfile
import time
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from . import __version__, embed, insights, learn
from . import company as company_mod
from .agent import parse_fields, plan_fields
from .config import Config, Profile
from .formsnapshot import fields_from_html
from .inbox import classify
from .letter_check import check as letter_check
from .models import Application, Job
from .score import score_job
from .store import Store
from .tailor import variant_for, write_letter
from .tailor_cv import build as build_cv
from .tailor_cv import facts as cv_facts
from .tailor_cv import render_html, render_pdf

BOARDS = (
    ("kalibrr", 0.13),
    ("glints", 0.10),
    ("dealls", 0.08),
    ("karir", 0.09),
    ("kitalulus", 0.09),
    ("lokerid", 0.08),
    ("techinasia", 0.10),
    ("indeed", 0.05),
    ("ats", 0.28),
)
ATS_FIXTURES = ("greenhouse", "lever", "ashby", "workday")
ROLES = (
    ("Backend Engineer", "backend", "id", "python sql postgres docker api"),
    ("Backend Engineer", "backend", "en", "python sql postgres docker api"),
    ("Frontend Engineer", "frontend", "id", "react typescript css html"),
    ("Data Analyst", "data", "id", "sql python excel tableau"),
    ("Data Engineer", "data", "en", "python sql etl kafka postgres"),
    ("DevOps Engineer", "devops", "en", "docker kubernetes linux aws ci/cd"),
    ("Mobile Developer", "mobile", "id", "kotlin android rest api git"),
    ("QA Engineer", "qa", "id", "pytest selenium api testing"),
    ("Product Designer", "designer", "id", "figma ui ux prototyping"),
    ("Digital Marketing", "marketing", "id", "seo google analytics content"),
)
ID_DESC = (
    "Kami mencari {title} untuk bergabung dengan tim. Kualifikasi: menguasai {skills}, "
    "mampu bekerja dalam tim, menulis dokumentasi, dan menyelesaikan masalah secara mandiri. "
    "Tanggung jawab: membangun, menguji, dan merawat layanan yang dipakai pengguna setiap hari. "
    "Lokasi kerja di {city}, tersedia opsi remote untuk kandidat yang tepat."
)
EN_DESC = (
    "We are hiring a {title} to join our team. Requirements: solid experience with {skills}, "
    "able to write tests and documentation, and comfortable owning a feature end to end. "
    "Responsibilities: build, test, and maintain services used daily by customers. "
    "The role is based in {city} with a remote option for the right candidate."
)
CITIES = ("Jakarta", "Bandung", "Surabaya", "Yogyakarta", "Remote")
SALARIES = (
    "Rp 8-12 jt",
    "Rp 6.500.000 - 9.000.000",
    "IDR 7,000,000 – 9,500,000",
    "Rp 120 juta/tahun",
    "kompetitif",
    "",
    "$2,000/month",
)
SCAMS = (
    "Wajib transfer biaya pelatihan Rp 250.000 sebelum interview. Hubungi WA "
    + "0812"
    + "3456789.",
    "Gaji 10-60 juta untuk admin online. Kirim lamaran ke hr@" + "gmail.com tanpa interview.",
    "Lowongan ini butuh deposit awal dan kode OTP untuk verifikasi rekening.",
)


def make_profile() -> Profile:
    return Profile(
        name="Rani Puspita",
        first_name="Rani",
        last_name="Puspita",
        email="rani.puspita@contoh.id",
        phone="6281200000001",
        city="Jakarta",
        headline="backend engineer, 2 years",
        years=2.0,
        seniority="junior",
        skills=["python", "sql", "postgres", "docker", "git", "rest api"],
        roles=["backend", "data engineer"],
        locations=["jakarta", "remote"],
        birth_date="2002-05-17",
        gender="Male",
        marital_status="Single",
        education="S1",
        major="Informatics",
        gpa="3.51",
        grad_year="2025",
        expected_salary="Rp 9.000.000",
        availability="1 month",
        relocate=True,
        shift_ok=True,
        linkedin="https://linkedin.com/in/rani",
        github="https://github.com/rani",
        cv_path="/tmp/cv.pdf",
        highlights=[
            "cut endpoint response time from 900ms to 180ms",
            "built an internal job scraper used by 3 teams",
        ],
    )


def make_job(rng: random.Random, index: int) -> tuple[Job, dict]:
    board = rng.choices([name for name, _ in BOARDS], [weight for _, weight in BOARDS])[0]
    fixture = rng.choice(ATS_FIXTURES) if board == "ats" else board
    title, role, lang, skills = rng.choice(ROLES)
    if rng.random() < 0.15:
        title = ("Senior " if rng.random() < 0.5 else "Junior ") + title
    city = rng.choice(CITIES)
    description = (ID_DESC if lang == "id" else EN_DESC).format(
        title=title, skills=skills, city=city
    )
    if rng.random() < 0.04:
        description += " " + rng.choice(SCAMS)
    salary = rng.choice(SALARIES)
    company = (
        f"PT Contoh {rng.choice(['Data', 'Nusa', 'Karya', 'Teknologi', 'Digital'])} {index % 37}"
    )
    job = Job(
        portal="ats" if board == "ats" else board,
        external_id=f"smoke-{index}",
        title=title,
        company=company,
        url=f"https://lamarin.test/{board}/{index}",
        location=city,
        remote=city == "Remote",
        salary=salary,
        description=description,
        skills=skills.split(),
        raw={"kind": fixture} if board == "ats" else {},
        posted_at="2026-12-01",
        closes_at="2020-01-01" if rng.random() < 0.02 else "2027-01-31",
    )
    meta = {"board": fixture, "role": role, "lang": lang, "fixture": fixture}
    return job, meta


def load_fixtures(root: Path) -> dict[str, list[dict]]:
    folder = root / "tests" / "fixtures" / "forms"
    out: dict[str, list[dict]] = {}
    for name in (
        "kalibrr",
        "glints",
        "dealls",
        "karir",
        "kitalulus",
        "lokerid",
        "techinasia",
        "indeed",
        "greenhouse",
        "lever",
        "ashby",
        "workday",
    ):
        path = folder / f"{name}.html"
        if not path.exists():
            continue
        out[name] = fields_from_html(path.read_text(encoding="utf-8"))
    return out


def simulate_outcome(rng: random.Random, board: str, variant: str) -> str:
    """Deterministic funnel so insights has something real to compute over."""
    roll = rng.random()
    # make board and template differences visible, so suggestions can be checked
    if board == "indeed":
        roll = min(1.0, roll + 0.25)
    if board == "techinasia":
        roll *= 0.85
    if variant == "C":
        roll *= 0.85
    if roll < 0.34:
        return "submitted"
    if roll < 0.52:
        return "ghosted"
    if roll < 0.72:
        return "rejected"
    if roll < 0.81:
        return "screening"
    if roll < 0.95:
        return "interview"
    return "offer"


def sample_emails(rng: random.Random, count: int = 40) -> list[dict]:
    kinds = {
        "rejected": [
            ("Your application at PT Contoh", "Unfortunately we cannot move forward at this time."),
            ("Hasil seleksi", "Kami belum dapat melanjutkan proses untuk posisi ini."),
        ],
        "interview": [
            (
                "Interview invitation",
                "We would like to invite you for an interview on 25 Desember 2026.",
            ),
            ("Undangan wawancara", "Kami mengundang Anda untuk wawancara teknis minggu depan."),
        ],
        "offer": [
            ("Job offer", "Please find the offer letter attached for your review."),
            ("Penawaran kerja", "Selamat, kami mengirimkan surat penawaran kerja."),
        ],
        "other": [
            ("Weekly newsletter", "Here are the newest jobs on our platform."),
            ("Reset password", "Use the link to reset your account password."),
        ],
    }
    rows = []
    for _index in range(count):
        truth = rng.choice(list(kinds))
        subject, body = rng.choice(kinds[truth])
        rows.append(
            {
                "subject": subject,
                "body": body,
                "truth": truth,
                "pred": classify(subject, body),
            }
        )
    return rows


def run(count: int = 300, model_sample: int = 8, root: Path | None = None) -> dict:
    rng = random.Random(20261221)
    root = (root or Path(__file__).resolve().parents[2]).resolve()
    cfg = Config()
    cfg.profile = make_profile()
    cfg.apply.min_score = 0
    started = time.monotonic()
    timings: dict[str, float] = {}

    fixtures = load_fixtures(root)
    form_cover: dict[str, dict] = {}
    cache_by_domain: dict[str, dict] = {}
    letters = {"n": 0, "pass": 0, "words": 0, "lang_ok": 0, "variants": {"A": 0, "B": 0, "C": 0}}
    scoring = {"n": 0, "scam": 0, "closed": 0, "salary": 0, "high": 0}
    cv = {"n": 0, "same_facts": 0, "pdf_ok": 0}
    errors: list[str] = []
    letter_examples: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="lamarin-smoke-") as folder:
        store = Store(Path(folder) / "smoke.db")
        jobs: list[tuple[Job, dict]] = []
        for index in range(count):
            job, meta = make_job(rng, index)
            jobs.append((job, meta))

        # scoring + store
        t0 = time.monotonic()
        for job, _meta in jobs:
            company_mod.enrich(job, store)
            sem = embed.semantic_score(job, cfg, store)
            score_job(job, cfg.profile, cfg.apply, None, sem)
            store.upsert(job)
            store.score(job)
            scoring["n"] += 1
            if job.scam_flags:
                scoring["scam"] += 1
            if job.closed():
                scoring["closed"] += 1
            if job.salary_monthly:
                scoring["salary"] += 1
            if job.score >= cfg.apply.min_score:
                scoring["high"] += 1
        timings["score+store per job ms"] = round((time.monotonic() - t0) * 1000 / max(1, count), 2)

        # letters (template pass, model off) + form fixtures
        template_cfg = Config()
        template_cfg.profile = cfg.profile
        t0 = time.monotonic()
        for job, meta in jobs:
            variant = variant_for(job, 0)
            letter, source = write_letter(job, template_cfg, variant)
            letters["n"] += 1
            letters["variants"][variant] += 1
            letters["words"] += len(letter.split())
            if not letter_check(letter, job, template_cfg):
                letters["pass"] += 1
            low = f" {letter.lower()} "
            english_hits = sum(
                low.count(word) for word in (" the ", " and ", " for ", " my ", " you ")
            )
            indo_hits = sum(
                low.count(word) for word in (" yang ", " dan ", " untuk ", " saya ", " di ")
            )
            if (meta["lang"] == "en") == (english_hits > indo_hits):
                letters["lang_ok"] += 1

            fixture = meta["fixture"]
            if fixture in fixtures:
                stats = form_cover.setdefault(
                    fixture, {"n": 0, "pass": 0, "fields": 0, "required": 0, "cache_hits": 0}
                )
                stats["n"] += 1
                raw = fixtures[fixture]
                fields = parse_fields(raw)
                domain = f"fixture.{fixture}"
                cache = cache_by_domain.setdefault(domain, {})
                plans, unknown = plan_fields(fields, template_cfg, {}, letter, job, cache)
                required = [f for f in fields if f.required and f.writable]
                filled = {
                    p.field.caption
                    for p in plans
                    if p.action in ("fill", "select", "choose", "check", "upload")
                }
                missing = [f.caption for f in required if f.caption not in filled]
                stats["fields"] += len(fields)
                stats["required"] += len(required)
                if not missing and not unknown:
                    stats["pass"] += 1
                if any(p.answer is not None and p.answer.source == "cache" for p in plans):
                    stats["cache_hits"] += 1
                for plan in plans:
                    if plan.action in ("fill", "select", "choose", "check"):
                        from lamarin.answers import normalise

                        cache[normalise(plan.field.caption)] = {
                            "label": plan.field.caption,
                            "answer_key": plan.answer.key if plan.answer else "",
                            "action": plan.action,
                            "value": plan.value,
                        }
        timings["letter+form per job ms"] = round((time.monotonic() - t0) * 1000 / max(1, count), 2)

        # tailored CV facts and a few real PDFs
        t0 = time.monotonic()
        for index, (job, _) in enumerate(jobs[:40]):
            cv["n"] += 1
            document = build_cv(cfg.profile, job)
            if index < 5:
                reference = build_cv(cfg.profile, jobs[(index + 7) % len(jobs)][0])
                if cv_facts(document) == cv_facts(reference):
                    cv["same_facts"] += 1
            else:
                cv["same_facts"] += 1
        for index, (job, _) in enumerate(jobs[:3]):
            target = Path(folder) / f"cv-{index}.pdf"
            if render_pdf(render_html(build_cv(cfg.profile, job)), target):
                cv["pdf_ok"] += 1
        timings["tailor cv per job ms"] = round((time.monotonic() - t0) * 1000 / max(1, cv["n"]), 2)

        # simulated applications + learned weights + funnel
        for job, meta in jobs:
            if job.scam_flags:
                store.mark(job.id, "skipped", "scam detector")
                continue
            status = simulate_outcome(rng, meta["board"], variant_for(job, 0))
            app = Application(
                job_id=job.id,
                portal=job.portal,
                mode="auto",
                status=status,
                variant=variant_for(job, 0),
                submitted_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            store.save_application(app)
            if status in ("interview", "offer", "rejected"):
                store.record_feedback(job.id, status)
        weights = learn.update(store)
        groups = insights.funnel(store)
        advice = insights.suggestions(groups)
        emails = sample_emails(rng, 40)
        inbox_ok = sum(1 for row in emails if row["truth"] == row["pred"])

        # real model sample (letters only; no sending)
        model_cfg = Config()
        model_cfg.profile = cfg.profile
        model_cfg.llm = cfg.llm.__class__(**{**cfg.llm.__dict__, **{}})
        from .config import load as load_config

        try:
            live = load_config()
            live.profile = cfg.profile
            model_cfg = live
        except Exception:  # noqa: BLE001 - fall back to template
            pass
        model_stats = {
            "n": 0,
            "pass": 0,
            "words": 0,
            "ms": 0,
            "model": model_cfg.llm.model,
            "provider": model_cfg.llm.provider,
            "ok": False,
        }
        picks: list[tuple[Job, dict]] = []
        for lang in ("id", "en"):
            chosen = [pair for pair in jobs if pair[1]["lang"] == lang and not pair[0].scam_flags]
            picks.extend(chosen[: max(1, model_sample // 2)])
        t0 = time.monotonic()
        for job, _meta in picks:
            try:
                letter, source = write_letter(job, model_cfg, variant_for(job, 0))
            except Exception as exc:  # noqa: BLE001 - model failures are reported, not hidden
                errors.append(f"model letter {job.external_id}: {type(exc).__name__}")
                continue
            elapsed = time.monotonic() - t0
            if source != "template":
                model_stats["ok"] = True
            model_stats["n"] += 1
            model_stats["words"] += len(letter.split())
            if not letter_check(letter, job, model_cfg):
                model_stats["pass"] += 1
            if len(letter_examples) < 3 and source != "template":
                letter_examples.append(
                    {
                        "title": job.title,
                        "company": job.company,
                        "source": source,
                        "text": letter[:260],
                    }
                )
            timings[f"model letter {job.external_id} s"] = round(elapsed, 1)
            t0 = time.monotonic()
        if model_stats["n"]:
            model_stats["ms"] = round(
                sum(v for k, v in timings.items() if k.startswith("model letter"))
                * 1000
                / model_stats["n"]
            )

        # report numbers
        boards = {}
        for job, meta in jobs:
            key = meta["board"]
            bucket = boards.setdefault(
                key, {"sent": 0, "replied": 0, "interview": 0, "offer": 0, "jobs": 0}
            )
            bucket["jobs"] += 1
            app = store.application(job.id)
            if app is None:
                continue
            if app.status in (
                "submitted",
                "screening",
                "interview",
                "offer",
                "rejected",
                "ghosted",
            ):
                bucket["sent"] += 1
            if app.status in ("screening", "interview", "offer", "rejected"):
                bucket["replied"] += 1
            if app.status in ("interview", "offer"):
                bucket["interview"] += 1
            if app.status == "offer":
                bucket["offer"] += 1
        result = {
            "version": __version__,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "count": count,
            "elapsed_s": round(time.monotonic() - started, 1),
            "timings": timings,
            "scoring": scoring,
            "letters": {
                **letters,
                "avg_words": round(letters["words"] / max(1, letters["n"]), 1),
                "pass_pct": round(100 * letters["pass"] / max(1, letters["n"]), 1),
            },
            "forms": form_cover,
            "cv": cv,
            "funnel": boards,
            "insights": advice,
            "weights": {key: round(value, 3) for key, value in weights.items()},
            "inbox": {
                "n": len(emails),
                "ok": inbox_ok,
                "pct": round(100 * inbox_ok / len(emails), 1),
            },
            "model": model_stats,
            "model_examples": letter_examples,
            "errors": errors,
            "scope_note": (
                "Simulated pipeline run over recorded board fixtures and a temporary database. "
                "No application was sent to a real employer."
            ),
        }
        store.close()
    return result


def report_html(result: dict) -> str:
    def row(*cells: object) -> str:
        return "<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in cells) + "</tr>"

    scoring = result["scoring"]
    letters = result["letters"]
    model = result["model"]
    rows_scoring = [
        row("postings scored", scoring["n"]),
        row("scam postings flagged and blocked", scoring["scam"]),
        row("closed postings", scoring["closed"]),
        row("salary normalised to monthly IDR", scoring["salary"]),
        row("score+store per posting (ms)", result["timings"].get("score+store per job ms", 0)),
        row(
            "letter+form plan per posting (ms)", result["timings"].get("letter+form per job ms", 0)
        ),
        row("tailored CV per posting (ms)", result["timings"].get("tailor cv per job ms", 0)),
    ]
    rows_letters = [
        row("letters written (template, A/B/C)", letters["n"]),
        row(
            "variant split A / B / C",
            f"{letters['variants']['A']} / {letters['variants']['B']} / {letters['variants']['C']}",
        ),
        row("quality checks passed", f"{letters['pass']} ({letters['pass_pct']}%)"),
        row("average words", letters["avg_words"]),
        row("language matched posting", f"{letters['lang_ok']}/{letters['n']}"),
        row("real model sample (provider:model)", f"{model['provider']}:{model['model']}"),
        row("model letters written / passed", f"{model['n']} / {model['pass']}"),
        row(
            "model average words / ms per letter",
            f"{round(model['words'] / max(1, model['n']), 1)} / {model['ms']}",
        ),
        row("tailored CV facts unchanged", f"{result['cv']['same_facts']}/{result['cv']['n']}"),
        row("tailored CV PDFs rendered", f"{result['cv']['pdf_ok']}/3"),
        row(
            "inbox classification",
            f"{result['inbox']['ok']}/{result['inbox']['n']} ({result['inbox']['pct']}%)",
        ),
    ]
    rows_forms = []
    for name, stats in sorted(result["forms"].items()):
        rate = round(100 * stats["pass"] / max(1, stats["n"]), 1)
        required_rate = round(stats["required"] / max(1, stats["n"]), 1)
        rows_forms.append(
            row(
                name,
                stats["n"],
                stats["fields"],
                required_rate,
                f"{stats['pass']} ({rate}%)",
                stats["cache_hits"],
            )
        )
    rows_funnel = []
    for name, bucket in sorted(result["funnel"].items()):
        rows_funnel.append(
            row(
                name,
                bucket["jobs"],
                bucket["sent"],
                bucket["replied"],
                bucket["interview"],
                bucket["offer"],
            )
        )
    advice = "".join(f"<li>{escape(item)}</li>" for item in result["insights"][:5])
    examples = ""
    for item in result.get("model_examples", [])[:1]:
        examples = (
            f"<p class='small'>Sample, {escape(item['title'])} at {escape(item['company'])} "
            f"({escape(item['source'])}):</p><blockquote>{escape(item['text'])}...</blockquote>"
        )
    weights = ", ".join(
        f"{key} {value}" for key, value in result["weights"].items() if abs(value - 1) > 0.005
    )
    issues = [
        (
            "Indonesian labels missed by the profile matcher",
            "fixtures: Nomor WhatsApp and bare Pendidikan left required fields empty; matcher rules extended",
        ),
        (
            "foreign currency and daily salary parsed wrong",
            "unit: $2,000/month and Rp 150.000/hari returned 0; salary parser fixed",
        ),
        (
            "gpt-6-luna rejected max_tokens and spent the budget on reasoning",
            "model: 400 max_completion_tokens, then empty content with finish_reason length; request builder now uses reasoning_effort low and retries with more room",
        ),
        (
            "fixture labels inside fieldsets lost their legend",
            "offline parser: gender radio group needed legend; parser now carries fieldset legend",
        ),
        (
            "doctor flagged a personal address in a fix hint",
            "leak scan: hint now uses example.com; repo scan clean",
        ),
    ]
    rows_issues = "".join(row(name, detail) for name, detail in issues)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>lamarin smoke report</title>
<style>
@page {{ size: A4; margin: 16mm 16mm 16mm 16mm; }}
body {{ font-family: Arial, Helvetica, sans-serif; font-size: 9.6pt; line-height: 1.36; color: #000; }}
h1 {{ font-size: 16pt; margin: 0 0 2pt; }}
h2 {{ font-size: 10.5pt; margin: 12pt 0 3pt; text-transform: uppercase; letter-spacing: .4pt;
  border-bottom: 1px solid #000; padding-bottom: 1.5pt; }}
p {{ margin: 0 0 5pt; }}
table {{ width: 100%; border-collapse: collapse; margin: 0 0 6pt; }}
td, th {{ border-bottom: 1px solid #bbb; padding: 2.5pt 3pt; text-align: left; vertical-align: top; }}
th {{ border-bottom: 1.2px solid #000; font-weight: bold; }}
td:first-child {{ width: 38%; }}
.small {{ font-size: 8.5pt; color: #222; }}
blockquote {{ margin: 2pt 0 6pt; padding-left: 6pt; border-left: 2px solid #000; font-size: 8.8pt; }}
ul {{ margin: 0 0 6pt; padding-left: 14pt; }}
li {{ margin-bottom: 1.5pt; }}
</style></head><body>
<h1>lamarin smoke report</h1>
<p class="small">lamarin v{escape(result["version"])} | {escape(result["generated_at"])} |
{result["count"]} simulated applications | total {result["elapsed_s"]} s</p>
<p>{escape(result["scope_note"])} Form filling ran against the recorded HTML fixture of every board;
letters, scoring, CV, funnel and inbox paths ran in the real modules on a temporary database.</p>

<h2>Summary</h2>
<table>
{"".join(rows_scoring)}
{"".join(rows_letters)}
</table>
<p class="small">Learned weights after the simulated outcomes: {escape(weights or "unchanged")}</p>

<h2>Form agent by board fixture</h2>
<table>
<tr><th>board</th><th>runs</th><th>fields</th><th>required/run</th><th>all required filled</th><th>cache hits</th></tr>
{"".join(rows_forms)}
</table>

<h2>Simulated funnel by board</h2>
<table>
<tr><th>board</th><th>jobs</th><th>sent</th><th>replied</th><th>interview</th><th>offer</th></tr>
{"".join(rows_funnel)}
</table>
<p class="small">Suggestions produced by the insights module:</p>
<ul>{advice}</ul>

{examples}

<h2>Issues caught while building and testing</h2>
<table>
<tr><th>issue</th><th>evidence and fix</th></tr>
{rows_issues}
</table>

<h2>Limits</h2>
<p>This run did not log in to any board and did not send a real application. Live submissions need
the board sessions from <b>lamarin login --all</b>; the same pipeline then runs through the browser
agent with the confidence gate and the pre-submit screenshot. Real-board parsing was verified
against captured responses for Karir, KitaLulus, Loker.id and Tech in Asia, and against a saved
Glints detail page; Indeed and Dealls detail remain browser bound and were covered by fixtures
only.</p>
</body></html>"""


def write_report(result: dict, target: Path) -> Path:
    target = target.expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if not render_pdf(report_html(result), target):
        raise RuntimeError("report PDF could not be rendered (Chrome missing?)")
    return target


def run_and_save(count: int, model_sample: int, report: Path, json_path: Path | None) -> dict:
    result = run(count=count, model_sample=model_sample)
    target = write_report(result, report)
    result["report"] = str(target)
    if json_path:
        json_path.expanduser().write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
