"""Scam posting detector tuned for the Indonesian job market.

A posting is not judged on vibes. Each rule names the sentence that tripped it so a
false positive can be argued with. The flags carry reasons into job.notes, and the
score drops hard when any strong rule fires.
"""

from __future__ import annotations

import re

from .salary import parse_monthly

RULES: tuple[tuple[str, re.Pattern[str], bool], ...] = (
    (
        "asks_transfer",
        re.compile(
            r"biaya (?:pendaftaran|pelatihan|administrasi|seragam|medical|psikotes|interview)|"
            r"transfer (?:biaya|sebesar|dulu|rp)|wajib (?:bayar|transfer)|deposit|"
            r"registration fee|training fee|pay (?:a )?fee|security deposit|"
            r"investasi awal|modal awal|tiket (?:kerja|ke luar negeri)",
            re.I,
        ),
        True,
    ),
    (
        "asks_otp",
        re.compile(
            r"\botp\b|kode verifikasi|pin atm|kartu atm|foto (?:ktp|selfie)|no rekening", re.I
        ),
        True,
    ),
    (
        "wa_only",
        re.compile(
            r"(?:hubungi|contact|chat|kirim (?:cv|l amaran|lamaran))\s*(?:hanya|via|lewat)?\s*"
            r"(?:wa|whatsapp|whatapps)|\bwa\.me/|\bwa\.link/|wa\s*:?\s*\+?628",
            re.I,
        ),
        False,
    ),
    (
        "free_email",
        re.compile(r"[\w.+-]+@(?:gmail|yahoo|hotmail|outlook|ymail|rocketmail)\.[a-z.]+", re.I),
        True,
    ),
    (
        "unrealistic_salary",
        re.compile(
            r"(?:gaji|salary|penghasilan)\s*(?:rp\s*)?(\d[\d.,]*)\s*(?:-\s*(\d[\d.,]*))?\s*"
            r"(?:juta|jt|m)\s*(?:/|per\s*)?(?:hari|minggu|day|week|bulan|month)?",
            re.I,
        ),
        True,
    ),
    (
        "pyramid",
        re.compile(
            r"\bmlm\b|multi level|money game|skema (?:piramida|ponzi)|downline|rekrutmen berjenjang",
            re.I,
        ),
        True,
    ),
    (
        "no_experience_no_interview",
        re.compile(
            r"langsung (?:kerja|diterima) tanpa (?:interview|wawancara)|tanpa interview", re.I
        ),
        False,
    ),
)


def _unrealistic(match: re.Match[str], title: str) -> bool:
    low_title = title.lower()
    senior = any(
        word in low_title
        for word in ("director", "chief", "vp", "head", "manager", "principal", "cto", "ceo")
    )
    high = match.group(2) or match.group(1)
    try:
        top = float(str(high).replace(",", "."))
    except ValueError:
        return False
    period = match.group(0).lower()
    monthly = top * 1_000_000
    if "hari" in period or "day" in period:
        monthly *= 22
    elif "minggu" in period or "week" in period:
        monthly *= 4.33
    if senior:
        return monthly < 500_000 or monthly > 400_000_000
    # "admin WFH 10-60 juta" is the classic bait
    return monthly < 500_000 or monthly > 50_000_000


def detect(
    title: str,
    company: str,
    description: str,
    salary: str = "",
    url: str = "",
) -> list[str]:
    """Flags, each suffixed with the matched text so the user can judge it."""
    text = " ".join([title or "", description or "", salary or ""])
    flags: list[str] = []
    for name, pattern, _strong in RULES:
        match = pattern.search(text)
        if not match:
            continue
        if name == "unrealistic_salary" and not _unrealistic(match, title or ""):
            continue
        snippet = " ".join(match.group(0).split())[:70]
        flags.append(f"{name}: {snippet}")
    if salary:
        monthly = parse_monthly(salary)
        if monthly and monthly > 200_000_000:
            flags.append("unrealistic_salary: above 200 jt a month")
    if not company.strip() and "wa_only" in " ".join(flags):
        flags.append("anonymous_company")
    return flags


def strong(flags: list[str]) -> bool:
    """True when the posting should not be auto applied to at all."""
    hard = ("asks_transfer", "asks_otp", "free_email", "unrealistic_salary", "pyramid")
    return any(flag.startswith(hard) for flag in flags)
