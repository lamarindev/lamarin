"""Map form questions to data the user already has.

Indonesian job forms and foreign ATSs ask the same things with very different
wording: "No. HP", "WhatsApp", "Phone", "Mobile number". This module does one
thing: given a label, decide whether the answer already exists. If it does not,
the question is recorded as a gap, not invented.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .config import Profile

# order matters: most specific pattern first, "nama" must not catch "nama perusahaan"
RULES: tuple[tuple[str, str], ...] = (
    (r"nama lengkap|full ?name|^nama$|^name$", "name"),
    (r"last name|surname|family name|nama belakang", "last_name"),
    (r"nama panggilan|panggilan|preferred name|nickname|first name|nama depan", "first_name"),
    (r"e-?mail|surel", "email"),
    (r"country\s*code|phone\s*country|kode\s*negara", "country"),
    (
        r"no\.?\s*(hp|handphone|telp|telepon|whatsapp|wa)|phone|mobile|contact number|nomor kontak|"
        r"nomor\s*(hp|wa|whatsapp|telep|telp|handphone)|whatsapp",
        "phone",
    ),
    (r"tanggal lahir|tgl lahir|date of birth|\bdob\b|birth ?date", "birth_date"),
    (r"^usia$|\busia\b|^age$|\bage\b|\bumur\b", "age"),
    (r"jenis kelamin|gender", "gender"),
    (r"status (perkawinan|pernikahan|marital)|marital status", "marital_status"),
    (
        r"pendidikan terakhir|last education|education level|jenjang|highest education|^pendidikan$",
        "education",
    ),
    (r"jurusan|program studi|^major$|field of study", "major"),
    (r"\bipk\b|\bgpa\b|grade point", "gpa"),
    (r"tahun lulus|graduation year|year of graduation|lulus tahun", "grad_year"),
    (
        r"pengalaman (kerja|total|profesional)|years of experience|total experience|berapa tahun",
        "years",
    ),
    (
        r"(?:expected|ekspektasi|harapan|desired).*?(?:gaji|salary)|"
        r"(?:gaji|salary).*?expect(?:ed|ation|s)?|gaji yang diharapkan",
        "expected_salary",
    ),
    (
        r"notice\s*period|ketersediaan|availability|bisa mulai|start date|tanggal bergabung|join date",
        "availability",
    ),
    (r"bersedia (ditempatkan|relokasi|pindah|di luar)|willing to relocate|relocat", "relocate"),
    (
        r"bersedia (kerja )?(shift|lembur|weekend)|willing to work (shift|overtime|weekend)",
        "shift_ok",
    ),
    (r"linkedin", "linkedin"),
    (r"github", "github"),
    (r"twitter|^x$|\bx \(twitter\)", "twitter"),
    (r"portfolio|portofolio|personal website|situs pribadi|website", "portfolio"),
    (r"negara|country of residence|^country$|based in", "country"),
    (r"alamat (tinggal|lengkap|domisili)|^address$|current address|domisili", "address"),
    (r"kode pos|postal code|zip ?code", "postal_code"),
    (r"sumber|how did you (hear|find)|dari mana|tahu lowongan", "source"),
    (r"cover letter|surat lamaran|motivation letter", "letter"),
    (
        r"why (do you|are you)|kenapa|mengapa|tell us|ceritakan|describe|what would you|what are you",
        "essay",
    ),
)

SENSITIVE = re.compile(
    r"\bnik\b|\bktp\b|\bnpwp\b|rekening|bank account|nomor kartu|paspor|passport"
    r"|tinggi badan|berat badan|gol(ongan)? darah|tanda tangan|signature"
    r"|gaji (saat ini|sekarang)|current salary|nama ibu|mother",
    re.I,
)

SYNONYMS: tuple[tuple[str, ...], ...] = (
    ("ya", "yes", "bersedia", "willing", "siap", "setuju", "true"),
    ("tidak", "no", "tidak bersedia", "not willing", "belum", "false", "n/a"),
    ("male", "laki-laki", "laki laki", "pria", "l", "m"),
    ("female", "perempuan", "wanita", "p", "f"),
    ("single", "belum menikah", "lajang"),
    ("married", "menikah", "kawin"),
    ("islam", "muslim"),
    ("s1", "sarjana", "bachelor", "strata 1", "undergraduate"),
    ("sma", "smu", "high school", "senior high school"),
    ("d3", "diploma", "associate"),
    ("s2", "magister", "master", "postgraduate"),
)


def canonical(text: str) -> str:
    key = normalise(text)
    if not key:
        return ""
    for group in SYNONYMS:
        if key in group:
            return group[0]
    for group in SYNONYMS:
        if any(key.startswith(word) or word.startswith(key) for word in group if len(word) > 2):
            return group[0]
    return key


@dataclass
class Answer:
    value: str
    source: str
    key: str = ""


def classify(label: str) -> str:
    text = (label or "").strip().lower()
    if not text:
        return ""
    for pattern, key in RULES:
        if re.search(pattern, text):
            return key
    return ""


def normalise(label: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", (label or "").lower())
    return re.sub(r"\s+", " ", text).strip()


def find_in_bank(label: str, bank: dict[str, str]) -> str:
    """Match a label to the answer bank: exact first, then either side contains the other."""
    key = normalise(label)
    if not key:
        return ""
    for stored, answer in bank.items():
        if normalise(stored) == key:
            return answer
    for stored, answer in bank.items():
        stored_key = normalise(stored)
        if len(stored_key) >= 6 and (stored_key in key or key in stored_key):
            return answer
    return ""


def _age(birth: str) -> str:
    match = re.search(r"(19|20)\d{2}", birth or "")
    if not match:
        return ""
    return str(max(0, datetime.now().year - int(match.group(0))))


SKILL_YEARS_RE = re.compile(
    r"how many years of(?: work)? experience do you (?:currently )?have with (.+?)\??\s*$", re.I
)
ROLE_YEARS_RE = re.compile(r"how many years of (.+?) experience do you currently have\??\s*$", re.I)
NOTICE_DAYS_RE = re.compile(r"how many days.{0,20}notice|notice period in days", re.I)


def _notice_days(profile: Profile) -> str:
    text = (profile.availability or "").lower()
    match = re.search(r"\d+", text)
    if not match:
        return "30"
    number = int(match.group(0))
    if "bulan" in text or "month" in text:
        return str(number * 30)
    return str(number)


def _skill_years_answer(label: str, profile: Profile) -> Answer | None:
    text = (label or "").strip().rstrip("*").strip()
    skill_match = SKILL_YEARS_RE.search(text)
    role_match = ROLE_YEARS_RE.search(text)
    if not skill_match and not role_match:
        return None
    if role_match and not skill_match:
        target = normalise(role_match.group(1))
        roles = {normalise(role) for role in profile.roles}
        years = profile.years if target in roles else 0
        return Answer(f"{years:g}", "profile", "skill_years")
    target = normalise(skill_match.group(1)) if skill_match else ""
    target = target.replace("programming language", "").strip()
    aliases = {
        "react js": "react",
        "reactjs": "react",
        "nodejs": "node js",
        "node js": "node js",
        "postgres": "postgresql",
        "golang": "go",
        "go language": "go",
    }
    target = aliases.get(target, target)
    known = {normalise(skill) for skill in profile.skills}
    years = profile.years if target in known else 0
    return Answer(f"{years:g}", "profile", "skill_years")


def value_for(key: str, profile: Profile) -> str:
    if not key:
        return ""
    words = (profile.name or "").split()
    if key == "first_name":
        return profile.first_name or (words[0] if words else "")
    if key == "last_name":
        if profile.last_name:
            return profile.last_name
        return words[-1] if len(words) > 1 else ""
    if key == "age":
        return _age(profile.birth_date)
    if key in ("relocate", "shift_ok"):
        flag = getattr(profile, key)
        return "Ya" if flag else "Tidak"
    if key == "years":
        return f"{profile.years:g}" if profile.years else ""
    if key == "education":
        return profile.education or "S1"
    value = getattr(profile, key, "")
    if isinstance(value, bool):
        return "Ya" if value else "Tidak"
    return str(value or "")


def resolve(label: str, profile: Profile, bank: dict[str, str] | None = None) -> Answer | None:
    """Answer for one label, or None when it is genuinely unknown."""
    text = label or ""
    if SENSITIVE.search(text) and not profile.allow_sensitive:
        return None
    stored = find_in_bank(text, bank or {})
    if stored:
        return Answer(stored, "bank", classify(text))
    if NOTICE_DAYS_RE.search(text):
        return Answer(_notice_days(profile), "profile", "notice_days")
    years = _skill_years_answer(text, profile)
    if years is not None:
        return years
    key = classify(text)
    if not key:
        return None
    if key in ("letter", "essay"):
        return Answer("", key, key)
    value = value_for(key, profile)
    if not value:
        return None
    return Answer(value, "profile", key)


CHOICE_KEYS = ("gender", "education", "marital_status", "religion", "age")


def display_value(key: str, value: str) -> str:
    """Fixed-choice columns still need text the form recognises, usually the English one."""
    if key not in CHOICE_KEYS:
        return value
    canon = canonical(value)
    if not canon:
        return value
    if canon in ("s1", "s2", "d3", "sma"):
        return canon.upper()
    return canon[:1].upper() + canon[1:]


def pick_option(options: list[str], value: str) -> str:
    """Pick the closest option text after synonyms are normalised away."""
    if not options:
        return ""
    wanted = canonical(value)
    if not wanted:
        return ""
    for option in options:
        if canonical(option) == wanted:
            return option
    for option in options:
        option_key = canonical(option)
        if option_key and (wanted in option_key or option_key in wanted):
            return option
    return ""
