"""Prep pack for an interview, and offer comparison.

Everything in the prep pack comes from data lamarin already has: the posting,
the answers that were actually submitted, and the answer bank. Nothing is
invented about the employer. The offer table only shows what is on record.
"""

from __future__ import annotations

import re

from .config import Config
from .store import Store

QUESTION_HINTS = (
    "experience",
    "pengalaman",
    "requirements",
    "kualifikasi",
    "kualifikasi",
    "skill",
    "skill",
    "menguasai",
    "familiar",
    "proficient",
    "bertanggung jawab",
    "responsibilities",
    "what you will do",
)


def likely_questions(job, cfg: Config) -> list[str]:
    text = " ".join([job.title, job.description]).strip()
    lines = [line.strip(" -•\t") for line in re.split(r"[\n.;]", text) if len(line.strip()) > 25]
    picked: list[str] = []
    for line in lines:
        low = line.lower()
        if any(hint in low for hint in QUESTION_HINTS):
            sentence = line[:180].strip()
            if sentence and sentence not in picked:
                picked.append(sentence)
        if len(picked) >= 6:
            break
    questions = [
        f"Walk me through your experience with {job.title or 'this role'}.",
        "Tell me about a time you had to debug something under time pressure.",
    ]
    for item in picked[:4]:
        questions.append(f"The posting asks about: {item}. What is your concrete example?")
    if cfg.profile.skills:
        questions.append(
            f"Which of these do you use daily: {', '.join(cfg.profile.skills[:5])}? Give one shipped example."
        )
    return questions[:8]


def prep_pack(store: Store, cfg: Config, job_id: str) -> str:
    job = store.job(job_id)
    if job is None:
        raise KeyError(f"job {job_id} is not in the database")
    app = store.application(job.id)
    answers = []
    if app is not None:
        answers = list((app.evidence or {}).get("answers") or [])
    lines = [
        f"# Interview prep: {job.title} at {job.company}",
        "",
        f"- board: {job.portal}",
        f"- location: {job.location or '-'}",
        f"- salary: {job.salary or '-'}",
        f"- url: {job.url}",
        f"- status: {app.status if app else 'not applied'}",
        "",
        "## Posting summary",
        "",
        (job.description or job.title)[:1200].strip(),
        "",
        "## Likely questions",
        "",
    ]
    lines += [f"- {question}" for question in likely_questions(job, cfg)]
    lines += ["", "## What you wrote on the form", ""]
    if answers:
        for item in answers:
            lines.append(
                f"- {item.get('field', '')}: {item.get('value', '')} "
                f"[{item.get('source', '')}, {item.get('confidence', '')}]"
            )
    else:
        lines.append("- no form snapshot recorded for this application")
    if app is not None and app.letter:
        lines += ["", "## Letter you sent", "", app.letter[:1500]]
    if app is not None and app.screenshot:
        lines += ["", f"Form screenshot: {app.screenshot}"]
    return "\n".join(lines) + "\n"


def offers(store: Store) -> list[dict]:
    rows = []
    for app, job in store.applications():
        if app.status != "offer":
            continue
        rows.append(
            {
                "id": job.id[:8],
                "role": job.title,
                "company": job.company,
                "portal": app.portal,
                "salary": job.salary,
                "salary_monthly": job.salary_monthly,
                "location": job.location,
                "remote": job.remote,
                "industry": job.industry,
                "company_size": job.company_size,
                "note": app.note,
                "when": (app.submitted_at or app.created_at)[:10],
            }
        )
    rows.sort(key=lambda row: row["salary_monthly"], reverse=True)
    return rows
