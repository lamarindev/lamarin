"""Job scoring without a language model.

The rules are deliberately readable: every number produced has a reason
stored in job.notes, so an odd score can be argued with.
"""

from __future__ import annotations

import re

from .config import Apply, Profile
from .models import Job

LEVELS = {
    "intern": 0,
    "internship": 0,
    "magang": 0,
    "part time": 0,
    "junior": 1,
    "fresh graduate": 1,
    "entry": 1,
    "mid": 2,
    "senior": 3,
    "sr.": 3,
    "lead": 4,
    "principal": 4,
    "head": 5,
    "manager": 5,
}

BLACKLIST = (
    "sales",
    "kanvas",
    "mlm",
    "reseller",
    "agen asuransi",
    "debt collector",
    "pinjol",
    "marketing executive",
    "direct selling",
    "freelance copy",
)

RANGE_JUTA = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(?:-|\u2013|s/d|sampai)\s*(\d+(?:[.,]\d+)?)\s*(juta|jt)", re.I
)
SINGLE_JUTA = re.compile(r"(\d+(?:[.,]\d+)?)\s*(juta|jt)", re.I)
RUPIAH = re.compile(r"(?:rp|idr)\.?\s*([\d.]{4,})", re.I)


def hits(text: str, words: list[str]) -> list[str]:
    lowered = text.lower()
    return [w for w in words if w and w.lower() in lowered]


def parse_salary(text: str) -> float | None:
    """Value in millions of rupiah per month, or None if it cannot be read.

    A range takes its lower bound: that is what compares against the
    applicant salary floor.
    """
    if not text:
        return None
    lowered = text.lower()
    range_match = RANGE_JUTA.search(lowered)
    if range_match:
        return float(range_match.group(1).replace(",", "."))
    single = SINGLE_JUTA.search(lowered)
    if single:
        return float(single.group(1).replace(",", "."))
    rupiah = RUPIAH.search(lowered)
    if rupiah:
        raw = rupiah.group(1).replace(".", "").replace(",", ".")
        try:
            return round(float(raw) / 1_000_000, 2)
        except ValueError:
            return None
    return None


def job_level(job: Job) -> int | None:
    text = job.title.lower()
    for word, level in LEVELS.items():
        if word in text:
            return level
    return None


def candidate_level(profile: Profile) -> int:
    return LEVELS.get(profile.seniority.lower().strip(), 1)


def score_job(job: Job, profile: Profile, apply_cfg: Apply) -> Job:
    text = job.haystack
    notes: list[str] = []
    total = 0

    roles = hits(job.title, profile.roles)
    if roles:
        total += 30
        notes.append(f"title match: {roles[0]}")
    else:
        mentioned = hits(text, profile.roles)
        if mentioned:
            total += 14
            notes.append(f"role mentioned in description: {mentioned[0]}")

    matched = hits(text, profile.skills)
    if profile.skills:
        ratio = min(len(matched) / len(profile.skills), 0.6)
        total += round(ratio * 50)
        if matched:
            notes.append("skill: " + ", ".join(matched[:6]))

    if job.remote:
        total += 12
        notes.append("remote")
    else:
        cities = hits(job.location or text[:400], profile.locations)
        if cities:
            total += 12
            notes.append(f"location: {cities[0]}")
        elif profile.locations:
            total -= 5
            notes.append("location outside preferences")

    level = job_level(job)
    mine = candidate_level(profile)
    if level is not None:
        gap = level - mine
        if gap >= 2:
            total -= 22
            notes.append("level too senior")
        elif gap == 1:
            total -= 8
            notes.append("level slightly above")
        elif gap <= -1:
            total += 4
            notes.append("level at or below")

    if job.salary:
        low = parse_salary(job.salary)
        if low and profile.salary_floor and low < profile.salary_floor:
            total -= 12
            notes.append(f"salary below floor ({low:.1f} million)")

    if job.remote and not profile.remote_ok:
        total -= 30
        notes.append("remote, you asked for on-site")

    english = bool(re.search(r"english|bahasa inggris|fluent in english", text[:1500], re.I))
    if english:
        if "en" in [lang.lower()[:2] for lang in profile.languages]:
            total += 3
            notes.append("needs English, you list it")
        else:
            total -= 8
            notes.append("needs English, not in profile")

    bad = hits(job.title, list(BLACKLIST)) + hits(text[:600], list(BLACKLIST))
    if bad:
        total -= 45
        notes.append(f"blacklist: {bad[0]}")
    bad_profile = hits(text[:1200], profile.blacklist)
    if bad_profile:
        total -= 30
        notes.append(f"banned word: {bad_profile[0]}")

    if not job.url:
        total -= 10
        notes.append("empty url")

    job.score = max(0, min(100, total))
    job.notes = notes
    if matched:
        job.skills = sorted(set(job.skills) | set(matched))
    return job


def rank(jobs: list[Job], profile: Profile, apply_cfg: Apply) -> list[Job]:
    scored = [score_job(j, profile, apply_cfg) for j in jobs]
    return sorted(scored, key=lambda j: j.score, reverse=True)
