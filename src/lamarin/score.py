"""Job scoring without a language model.

The rules are deliberately readable: every number produced has a reason
stored in job.notes, so an odd score can be argued with.
"""

from __future__ import annotations

import re

from . import scam
from .config import Apply, Profile
from .learn import FEATURES
from .models import Job
from .salary import parse_monthly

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


def score_job(
    job: Job,
    profile: Profile,
    apply_cfg: Apply,
    weights: dict[str, float] | None = None,
    semantic: tuple[int, str] | None = None,
) -> Job:
    text = job.haystack
    notes: list[str] = []
    total = 0.0
    weight = {name: 1.0 for name in FEATURES}
    if weights:
        weight.update(weights)
    features: dict[str, float] = {}

    roles = hits(job.title, profile.roles)
    if roles:
        total += 30 * weight["title"]
        features["title"] = 1.0
        notes.append(f"title match: {roles[0]}")
    else:
        mentioned = hits(text, profile.roles)
        if mentioned:
            total += 14 * weight["title"]
            features["title"] = 0.5
            notes.append(f"role mentioned in description: {mentioned[0]}")

    matched = hits(text, profile.skills)
    if profile.skills:
        ratio = min(len(matched) / len(profile.skills), 0.6)
        total += round(ratio * 50 * weight["skills"])
        features["skills"] = round(ratio / 0.6, 2)
        if matched:
            notes.append("skill: " + ", ".join(matched[:6]))

    if job.remote:
        total += 12 * weight["remote"]
        features["remote"] = 1.0
        notes.append("remote")
    else:
        cities = hits(job.location or text[:400], profile.locations)
        if cities:
            total += 12 * weight["location"]
            features["location"] = 1.0
            notes.append(f"location: {cities[0]}")
        elif profile.locations:
            total -= 5 * weight["location"]
            features["location"] = -0.3
            notes.append("location outside preferences")

    level = job_level(job)
    mine = candidate_level(profile)
    if level is not None:
        gap = level - mine
        if gap >= 2:
            total -= 22 * weight["level"]
            features["level"] = 1.0
            notes.append("level too senior")
        elif gap == 1:
            total -= 8 * weight["level"]
            features["level"] = 0.5
            notes.append("level slightly above")
        elif gap <= -1:
            total += 4 * weight["level"]
            features["level"] = 0.2
            notes.append("level at or below")

    job.salary_monthly = parse_monthly(job.salary) if job.salary else 0
    if job.salary:
        low = parse_salary(job.salary)
        if low and profile.salary_floor and low < profile.salary_floor:
            total -= 12 * weight["salary"]
            features["salary"] = 1.0
            notes.append(f"salary below floor ({low:.1f} million)")
        elif job.salary_monthly:
            features["salary"] = 0.1

    if job.remote and not profile.remote_ok:
        total -= 30
        notes.append("remote, you asked for on-site")

    english = bool(re.search(r"english|bahasa inggris|fluent in english", text[:1500], re.I))
    if english:
        if "en" in [lang.lower()[:2] for lang in profile.languages]:
            total += 3 * weight["english"]
            features["english"] = 0.3
            notes.append("needs English, you list it")
        else:
            total -= 8 * weight["english"]
            features["english"] = 1.0
            notes.append("needs English, not in profile")

    bad = hits(job.title, list(BLACKLIST)) + hits(text[:600], list(BLACKLIST))
    if bad:
        total -= 45
        notes.append(f"blacklist: {bad[0]}")
    bad_profile = hits(text[:1200], profile.blacklist)
    if bad_profile:
        total -= 30
        notes.append(f"banned word: {bad_profile[0]}")

    job.scam_flags = scam.detect(job.title, job.company, job.description, job.salary, job.url)
    if job.scam_flags:
        penalty = 45 if scam.strong(job.scam_flags) else 15
        total -= penalty
        notes.append("scam flag: " + job.scam_flags[0][:70])
        if apply_cfg.scam_block and scam.strong(job.scam_flags):
            total = min(total, 10)

    if semantic is not None:
        sem_score, sem_note = semantic
        if sem_score > 0:
            total += sem_score * 0.2 * weight["semantic"]
            features["semantic"] = round(sem_score / 100, 2)
            notes.append(sem_note)

    if not job.url:
        total -= 10
        notes.append("empty url")

    job.score = max(0, min(100, int(round(total))))
    job.notes = notes
    job.features = features
    if matched:
        job.skills = sorted(set(job.skills) | set(matched))
    return job


def rank(
    jobs: list[Job],
    profile: Profile,
    apply_cfg: Apply,
    weights: dict[str, float] | None = None,
    prepare=None,
) -> list[Job]:
    scored = []
    for job in jobs:
        sem = prepare(job) if prepare is not None else None
        scored.append(score_job(job, profile, apply_cfg, weights, sem))
    return sorted(scored, key=lambda j: j.score, reverse=True)
