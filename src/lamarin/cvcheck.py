"""Heuristic ATS check for one posting.

No model, no guessing about what an employer's parser wants. It compares the
posting with the exact document lamarin would send: which keywords from the
posting are present in the skills and highlights, whether the contact block and
the expected sections exist, and whether the highlights read like results.
Every finding is a rule with a visible reason, and the score is the weighted
share of rules that pass. It is a guide, not a promise about any ATS vendor.
"""

from __future__ import annotations

import re

from .config import Profile
from .cv import SKILLS
from .models import Job
from .tailor_cv import build

STOPWORDS = {
    # English
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "been",
    "but",
    "by",
    "can",
    "for",
    "from",
    "has",
    "have",
    "in",
    "into",
    "is",
    "it",
    "its",
    "of",
    "on",
    "or",
    "our",
    "that",
    "the",
    "their",
    "them",
    "they",
    "this",
    "to",
    "was",
    "we",
    "were",
    "will",
    "with",
    "you",
    "your",
    "about",
    "above",
    "after",
    "all",
    "also",
    "any",
    "because",
    "before",
    "between",
    "both",
    "each",
    "more",
    "most",
    "other",
    "over",
    "such",
    "than",
    "then",
    "there",
    "these",
    "those",
    "through",
    "under",
    "up",
    "very",
    "what",
    "when",
    "where",
    "which",
    "while",
    "who",
    "why",
    "how",
    "not",
    "no",
    "yes",
    "etc",
    "eg",
    "ie",
    "per",
    "via",
    "within",
    "without",
    "ability",
    "able",
    "experience",
    "experienced",
    "years",
    "year",
    "plus",
    "strong",
    "good",
    "excellent",
    "great",
    "working",
    "work",
    "works",
    "role",
    "team",
    "teams",
    "join",
    "looking",
    "hiring",
    "hire",
    "candidate",
    "candidates",
    "applicant",
    "applicants",
    "requirements",
    "requirement",
    "responsibilities",
    "responsibility",
    "qualifications",
    "qualification",
    "skills",
    "skill",
    "knowledge",
    "understanding",
    "familiar",
    "familiarity",
    "proficient",
    "proficiency",
    "minimum",
    "minimal",
    "expected",
    "required",
    "require",
    "must",
    "should",
    "preferred",
    "nice",
    "having",
    "using",
    "use",
    "used",
    "build",
    "building",
    "create",
    "creating",
    "develop",
    "developing",
    "development",
    "maintain",
    "maintaining",
    "design",
    "designing",
    "support",
    "supporting",
    "help",
    "helping",
    "ensure",
    "ensuring",
    "drive",
    "driving",
    "lead",
    "leading",
    "manage",
    "managing",
    "management",
    "monitor",
    "monitoring",
    "deliver",
    "delivering",
    "delivery",
    "improve",
    "improving",
    "collaborate",
    "collaborating",
    "collaboration",
    "communicate",
    "communication",
    "document",
    "documentation",
    "test",
    "testing",
    "review",
    "reviewing",
    "code",
    "codes",
    "product",
    "products",
    "service",
    "services",
    "system",
    "systems",
    "solution",
    "solutions",
    "problem",
    "problems",
    "issue",
    "issues",
    "user",
    "users",
    "customer",
    "customers",
    "company",
    "companies",
    "business",
    "opportunity",
    "opportunities",
    "benefit",
    "benefits",
    "salary",
    "range",
    "location",
    "remote",
    "hybrid",
    "onsite",
    "office",
    "time",
    "full",
    "part",
    "based",
    "level",
    "senior",
    "junior",
    "middle",
    "mid",
    "staff",
    "principal",
    "associate",
    "entry",
    "intern",
    "internship",
    "engineer",
    "developer",
    "programmer",
    "specialist",
    "analyst",
    "designer",
    "manager",
    "officer",
    "assistant",
    "consultant",
    "architect",
    "administrator",
    "operator",
    # Indonesian
    "dan",
    "yang",
    "di",
    "ke",
    "dari",
    "untuk",
    "dengan",
    "atau",
    "pada",
    "dalam",
    "adalah",
    "akan",
    "ini",
    "itu",
    "sebagai",
    "kami",
    "anda",
    "kandidat",
    "pelamar",
    "lowongan",
    "pekerjaan",
    "kerja",
    "memiliki",
    "menguasai",
    "mampu",
    "maksimal",
    "tahun",
    "pengalaman",
    "bertanggung",
    "jawab",
    "tanggung",
    "persyaratan",
    "kualifikasi",
    "deskripsi",
    "tugas",
    "mengembangkan",
    "membangun",
    "merawat",
    "menguji",
    "bekerja",
    "sama",
    "tim",
    "perusahaan",
    "produk",
    "layanan",
    "sistem",
    "aplikasi",
    "pengguna",
    "pelanggan",
    "bisnis",
    "kesempatan",
    "gaji",
    "lokasi",
    "kantor",
    "waktu",
    "penuh",
    "paruh",
    "jabatan",
    "posisi",
    "jika",
    "serta",
    "agar",
    "dapat",
    "bisa",
    "tidak",
    "belum",
    "sudah",
    "lebih",
    "baik",
    "lisan",
    "tulisan",
    "pendidikan",
    "jurusan",
    "sarjana",
    "lulusan",
    "fresh",
    "graduate",
    "lulus",
    "ipk",
    "gpa",
    "usia",
    "bersedia",
    "ditempatkan",
    "kemampuan",
    "pengetahuan",
    "pemahaman",
    "menggunakan",
    "digunakan",
    "terbiasa",
    "wajib",
    "memahami",
    "mengenal",
    "mengelola",
    "membuat",
    "menulis",
    "berkomunikasi",
    "koordinasi",
    "melakukan",
    "memberikan",
    "menjalankan",
    "mendukung",
    "terkait",
    "bidang",
    "terutama",
    "seperti",
    "sampai",
    "harus",
    "satu",
    "dua",
    "tiga",
    "dll",
    "dsb",
    "dll.",
    "nya",
    "para",
}

TOKEN = re.compile(r"[a-zA-Z][a-zA-Z0-9+#]*(?:[./][a-zA-Z0-9+#]+)*")
ALIASES: dict[str, str] = {}
CANON_ALIASES: dict[str, tuple[str, ...]] = {}
for _skill_name, _skill_aliases in SKILLS:
    forms = tuple(sorted({_skill_name.lower(), *(_a.lower() for _a in _skill_aliases)}))
    CANON_ALIASES[_skill_name.lower()] = forms
    for _alias in forms:
        ALIASES[_alias] = _skill_name.lower()

WEIGHTS = {
    "keywords": 45,
    "contact": 12,
    "sections": 13,
    "impact": 12,
    "bullets": 10,
    "length": 8,
}


def tokens(text: str) -> list[str]:
    return [match.group(0).lower().strip(".") for match in TOKEN.finditer(text or "")]


def _contains(text: str, term: str) -> bool:
    if not text or not term:
        return False
    pattern = r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])"
    return re.search(pattern, (text or "").lower()) is not None


def _forms(term: str) -> tuple[str, ...]:
    key = term.lower()
    return CANON_ALIASES.get(key, (key,))


def _skill_hit(text: str, term: str) -> bool:
    return any(_contains(text, form) for form in _forms(term))


def _canonical(name: str) -> str:
    clean = " ".join((name or "").lower().split())
    return ALIASES.get(clean, clean)


def job_keywords(job: Job, limit: int = 14) -> list[dict]:
    """Terms worth matching, explicit skills first, then title and repeated words."""
    title = job.title or ""
    description = job.description or ""
    haystack = f"{title}\n{description}\n{' '.join(job.skills)}"
    found: dict[str, dict] = {}

    def add(term: str, weight: int, source: str) -> None:
        clean = " ".join((term or "").lower().split()).strip(".,;:()[]")
        if len(clean) < 2 or clean in STOPWORDS:
            return
        previous = found.get(clean)
        if previous is None or weight > previous["weight"]:
            found[clean] = {"term": clean, "weight": weight, "source": source}

    for raw in job.skills or []:
        add(_canonical(str(raw)), 3, "posting skill")
    for canonical, forms in CANON_ALIASES.items():
        if any(_contains(haystack, form) for form in forms):
            add(canonical, 2, "posting skill")

    for token in tokens(title):
        if token not in STOPWORDS and len(token) >= 3 and not token.isdigit():
            add(_canonical(token), 2, "title")

    seen: dict[str, int] = {}
    for token in tokens(description):
        if token in STOPWORDS or len(token) < 3 or token.isdigit():
            continue
        seen[token] = seen.get(token, 0) + 1
    for token, count in sorted(seen.items(), key=lambda item: (-item[1], item[0])):
        if count >= 2:
            add(_canonical(token), 1, "description")

    first_seen = {term: haystack.lower().find(term) for term in found}
    ordered = sorted(
        found.values(),
        key=lambda item: (-item["weight"], first_seen.get(item["term"], 10**6), item["term"]),
    )
    return ordered[:limit]


def _document_text(document: dict) -> str:
    parts = [
        " ".join(document.get("skills") or []),
        " ".join(document.get("highlights") or []),
        str(document.get("summary") or ""),
        str(document.get("education") or ""),
        str(document.get("portfolio") or ""),
    ]
    return "\n".join(part for part in parts if part).lower()


def _check(cid: str, label: str, status: str, detail: str, fix: str = "") -> dict:
    return {"id": cid, "label": label, "status": status, "detail": detail, "fix": fix}


def _value(status: str) -> float:
    return {"pass": 1.0, "warn": 0.5, "fail": 0.0}.get(status, 0.0)


def audit(profile: Profile, job: Job) -> dict:
    """Compare one posting with what lamarin would send as the CV."""
    document = build(profile, job)
    cv_text = _document_text(document)
    candidates = job_keywords(job)
    matched: list[str] = []
    missing: list[str] = []
    total_weight = 0
    matched_weight = 0
    for item in candidates:
        term = item["term"]
        total_weight += item["weight"]
        if _skill_hit(cv_text, term):
            matched.append(term)
            matched_weight += item["weight"]
        else:
            missing.append(term)
    coverage = (matched_weight / total_weight) if total_weight else 1.0

    checks: list[dict] = []

    missing_contact = [
        field for field in ("name", "email", "phone") if not getattr(profile, field, "")
    ]
    if not missing_contact:
        contact = _check("contact", "Contact block", "pass", "name, email and phone are present")
    else:
        status = "fail" if len(missing_contact) >= 2 else "warn"
        field = missing_contact[0]
        contact = _check(
            "contact",
            "Contact block",
            status,
            "missing: " + ", ".join(missing_contact),
            f'lamarin config set profile.{field} "<{field}>"',
        )
    checks.append(contact)

    missing_sections = []
    if not document.get("skills"):
        missing_sections.append("skills")
    if not document.get("highlights"):
        missing_sections.append("highlights")
    if not document.get("education"):
        missing_sections.append("education")
    if not missing_sections:
        sections = _check(
            "sections", "Expected sections", "pass", "skills, highlights and education are present"
        )
    else:
        status = "fail" if len(missing_sections) >= 2 else "warn"
        sections = _check(
            "sections",
            "Expected sections",
            status,
            "empty: " + ", ".join(missing_sections),
            "lamarin init --manual",
        )
    checks.append(sections)

    if not candidates:
        keywords = _check(
            "keywords", "Keyword coverage", "pass", "the posting has no clear keywords to compare"
        )
    else:
        status = "pass" if coverage >= 0.7 else "warn" if coverage >= 0.4 else "fail"
        detail = f"{len(matched)}/{len(candidates)} keywords present"
        if missing:
            detail += "; missing: " + ", ".join(missing[:6])
        fix = "lamarin init --manual" if missing else ""
        keywords = _check("keywords", "Keyword coverage", status, detail, fix)
    checks.append(keywords)

    highlights = list(document.get("highlights") or [])
    quantified = [item for item in highlights if re.search(r"\d", item or "")]
    if not highlights:
        impact = _check(
            "impact", "Measured results", "warn", "no highlights to check", "lamarin init --manual"
        )
    elif quantified and len(quantified) / len(highlights) >= 0.5:
        impact = _check(
            "impact",
            "Measured results",
            "pass",
            f"{len(quantified)}/{len(highlights)} highlights carry a number or percent",
        )
    elif quantified:
        impact = _check(
            "impact",
            "Measured results",
            "warn",
            f"{len(quantified)}/{len(highlights)} highlights carry a number or percent",
            "lamarin init --manual",
        )
    else:
        impact = _check(
            "impact",
            "Measured results",
            "fail",
            "no highlight carries a number or percent",
            "lamarin init --manual",
        )
    checks.append(impact)

    if not highlights:
        bullets = _check(
            "bullets", "Highlight length", "warn", "no highlights to check", "lamarin init --manual"
        )
    else:
        lengths = [len((item or "").split()) for item in highlights]
        off = [n for n in lengths if n < 6 or n > 30]
        if not off:
            bullets = _check(
                "bullets", "Highlight length", "pass", "every highlight is 6 to 30 words"
            )
        else:
            bullets = _check(
                "bullets",
                "Highlight length",
                "warn",
                f"{len(off)} of {len(highlights)} highlights are outside 6 to 30 words",
                "lamarin init --manual",
            )
    checks.append(bullets)

    skills_count = len(document.get("skills") or [])
    if len(highlights) > 6 or skills_count > 18:
        density = _check(
            "length",
            "One page fit",
            "warn",
            f"{len(highlights)} highlights and {skills_count} skills may run past one page",
            "lamarin init --manual",
        )
    else:
        density = _check(
            "length",
            "One page fit",
            "pass",
            f"{len(highlights)} highlights and {skills_count} skills fit one page",
        )
    checks.append(density)

    weighted = 0.0
    for check in checks:
        weight = WEIGHTS[check["id"]]
        if check["id"] == "keywords":
            weighted += weight * coverage
        else:
            weighted += weight * _value(check["status"])
    score = round(100 * weighted / sum(WEIGHTS.values()))
    label = "strong" if score >= 80 else "fair" if score >= 60 else "weak"
    return {
        "job_id": job.id[:8],
        "title": job.title,
        "company": job.company,
        "score": score,
        "label": label,
        "coverage": round(100 * coverage),
        "keywords": {
            "matched": matched,
            "missing": missing,
            "total": len(candidates),
        },
        "checks": checks,
        "note": "Heuristic check on the tailored CV text. It cannot see an employer's parser.",
    }
