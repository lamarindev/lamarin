"""Checks a cover letter before it is saved or attached.

Four things go wrong with generated letters: too long, the wrong company name,
generic filler, and the wrong language. Each check returns a problem string; an
empty list means the letter is fine. A model draft that fails gets one retry with
the problems as feedback, then falls back to the template.
"""

from __future__ import annotations

import re

from .config import Config
from .models import Job
from .tailor import letter_language

GENERIC = (
    "saya sangat antusias",
    "perusahaan yang dinamis",
    "saya yakin dapat berkontribusi",
    "sebagai generasi muda",
    "i am excited",
    "dynamic company",
    "i am confident i can contribute",
    "passionate about",
    "harapan saya",
    "with my skills and experience",
)


def words(text: str) -> list[str]:
    return re.findall(r"[\w'-]+", text or "")


def company_in(letter: str, company: str) -> bool:
    name = " ".join((company or "").lower().split())
    if not name:
        return True
    body = " ".join((letter or "").lower().split())
    if name in body:
        return True
    # "PT Contoh Data" is often shortened to "Contoh Data"
    short = re.sub(r"^(pt\.?|cv\.?|tbk\.?|persero)\s+", "", name).split(",")[0].strip()
    return bool(short and short in body)


def check(letter: str, job: Job, cfg: Config) -> list[str]:
    problems: list[str] = []
    text = (letter or "").strip()
    count = len(words(text))
    target = max(60, cfg.llm.letter_words or 120)
    if count < 45:
        problems.append(f"too short: {count} words, aim for {target}")
    if count > int(target * 1.8) + 40:
        problems.append(f"too long: {count} words, aim for {target}")
    if not company_in(text, job.company):
        problems.append(f"company name missing: {job.company}")
    low = text.lower()
    for phrase in GENERIC:
        if phrase in low:
            problems.append(f"generic phrase: {phrase}")
    if "\u2014" in text:
        problems.append("contains an em dash")
    expected = letter_language(job)
    id_hits = sum(
        1 for word in (" saya ", " yang ", " di ", " dan ", " untuk ") if word in f" {low} "
    )
    en_hits = sum(1 for word in (" i ", " the ", " and ", " for ", " my ") if word in f" {low} ")
    if expected == "en" and en_hits <= id_hits:
        problems.append("looks Indonesian, posting is English")
    if expected == "id" and id_hits <= en_hits:
        problems.append("looks English, posting is Indonesian")
    return problems


def repair_prompt(problems: list[str]) -> str:
    return (
        "The draft failed these checks: "
        + "; ".join(problems)
        + ". Rewrite it and fix every point. Keep every fact from the applicant data."
    )
