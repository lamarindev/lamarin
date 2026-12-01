"""Penilaian lowongan tanpa model bahasa.

Aturannya sengaja bisa dibaca manusia: tiap angka yang keluar punya alasan yang
disimpan di job.notes, jadi kalau skornya terasa aneh tinggal dibantah.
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
    """Angka dalam juta rupiah per bulan, atau None kalau tidak terbaca.

    Range diambil batas bawahnya: itu yang dipakai untuk membandingkan dengan
    gaji minimum pelamar.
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
        notes.append(f"judul cocok: {roles[0]}")
    else:
        mentioned = hits(text, profile.roles)
        if mentioned:
            total += 14
            notes.append(f"peran disebut di deskripsi: {mentioned[0]}")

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
            notes.append(f"lokasi: {cities[0]}")
        elif profile.locations:
            total -= 5
            notes.append("lokasi di luar preferensi")

    level = job_level(job)
    mine = candidate_level(profile)
    if level is not None:
        gap = level - mine
        if gap >= 2:
            total -= 22
            notes.append("level terlalu senior")
        elif gap == 1:
            total -= 8
            notes.append("level sedikit di atas")
        elif gap <= -1:
            total += 4
            notes.append("level sesuai atau di bawah")

    if job.salary:
        low = parse_salary(job.salary)
        if low and profile.salary_floor and low < profile.salary_floor:
            total -= 12
            notes.append(f"gaji di bawah floor ({low:.1f} juta)")

    if job.remote and not profile.remote_ok:
        total -= 30
        notes.append("remote, kamu minta kerja di kantor")

    english = bool(re.search(r"english|bahasa inggris|fluent in english", text[:1500], re.I))
    if english:
        if "en" in [lang.lower()[:2] for lang in profile.languages]:
            total += 3
            notes.append("butuh bahasa inggris, kamu isi bisa")
        else:
            total -= 8
            notes.append("butuh bahasa inggris, tidak ada di profil")

    bad = hits(job.title, list(BLACKLIST)) + hits(text[:600], list(BLACKLIST))
    if bad:
        total -= 45
        notes.append(f"blacklist: {bad[0]}")
    bad_profile = hits(text[:1200], profile.blacklist)
    if bad_profile:
        total -= 30
        notes.append(f"kata terlarang: {bad_profile[0]}")

    if not job.url:
        total -= 10
        notes.append("url kosong")

    job.score = max(0, min(100, total))
    job.notes = notes
    if matched:
        job.skills = sorted(set(job.skills) | set(matched))
    return job


def rank(jobs: list[Job], profile: Profile, apply_cfg: Apply) -> list[Job]:
    scored = [score_job(j, profile, apply_cfg) for j in jobs]
    return sorted(scored, key=lambda j: j.score, reverse=True)
