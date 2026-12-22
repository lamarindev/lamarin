"""Cover letters.

Two paths: a language model when configured, or a shuffled template. The template
has many variants of opener, body and closer so twenty applications do not carry
the exact same sentences. Recruiters notice a generated letter easily, so what is
protected here is not only grammar.
"""

from __future__ import annotations

import random
import re
from pathlib import Path

from . import paths
from .config import Config
from .llm import LLM, LLMError
from .models import Job

ID_MARKERS = (
    " dan ",
    " yang ",
    " kami ",
    " anda ",
    " kerja",
    "pengalaman",
    "syarat",
    "kualifikasi",
)
EN_MARKERS = (
    " and ",
    " the ",
    " with ",
    " we ",
    " you ",
    " experience",
    "require",
    "responsibilit",
)

ACRONYM = {
    "sql": "SQL",
    "api": "API",
    "rest": "REST",
    "aws": "AWS",
    "gcp": "GCP",
    "ci": "CI",
    "cd": "CD",
    "etl": "ETL",
    "php": "PHP",
    "css": "CSS",
    "html": "HTML",
    "js": "JS",
    "ts": "TS",
    "ui": "UI",
    "ux": "UX",
    "ml": "ML",
    "nlp": "NLP",
    "grpc": "gRPC",
    "k8s": "Kubernetes",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "nodejs": "Node.js",
    "node": "Node.js",
    "react": "React",
    "docker": "Docker",
    "golang": "Go",
    "python": "Python",
    "java": "Java",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "excel": "Excel",
    "figma": "Figma",
}

# Indonesian pools stay Indonesian: they write the letter for Indonesian postings.
OPENERS_ID = [
    "Saya lihat lowongan {role} di {company} masih buka, dan bagian {focus} di deskripsinya persis yang saya kerjakan sehari-hari.",
    "Posisi {role} di {company} persis di jalur yang saya tekuni, terutama karena {focus}. Karena itu saya kirim lamaran ini.",
    "Yang bikin saya melamar {role} di {company} justru {focus}, bukan cuma nama perusahaannya.",
    "Saya menemukan lowongan {role} di {company} dan berhenti di bagian {focus}, karena itu bagian yang paling sering saya pegang.",
    "Saya melamar posisi {role} di {company}. Ada satu hal di deskripsinya yang langsung saya kenali: {focus}.",
    "Melalui surat ini saya melamar {role} di {company}. Saya tertarik sejak membaca bagian {focus}.",
    "Lowongan {role} di {company} saya baca sampai habis, dan bagian {focus} yang paling dekat dengan pekerjaan saya sekarang.",
]

OPENERS_EN = [
    "I saw {company} is hiring a {role}, and the {focus} part is what I do every week.",
    "I am applying for the {role} role at {company}, mostly because of {focus}.",
    "The {role} posting at {company} describes my current work closely, especially {focus}, so I am sending this.",
    "What pulled me to the {role} opening at {company} is {focus}, not the company name.",
    "I found the {role} posting at {company} and stopped at {focus}, because that is the part I already own.",
]

BODY_ID = [
    "Sekitar {years} tahun terakhir saya pegang {skills}, kebanyakan untuk {context}.{highlight}",
    "Kerja harian saya berputar di {skills}.{highlight}",
    "Saya biasa pakai {skills} untuk {context}.{highlight}",
    "Di beberapa proyek terakhir, {skills} jadi alat utama saya.{highlight}",
    "Stack saya sehari-hari {skills}, dipakai untuk {context}.{highlight}",
]

BODY_EN = [
    "For the last {years} years my main tools have been {skills}, mostly for {context}.{highlight}",
    "My daily work sits around {skills}.{highlight}",
    "I have shipped work with {skills} for {context}.{highlight}",
    "Most of my recent work is {skills}.{highlight}",
]

BODY_PLAIN_ID = [
    "Saya melamar karena bagian {focus} di lowongan ini paling dekat dengan pekerjaan saya sekarang.{highlight}",
    "Yang saya pegang sekarang masih seputar {focus}, jadi lowongan ini tidak jauh dari keseharian saya.{highlight}",
]

BODY_PLAIN_EN = [
    "I am applying because the {focus} part of this posting is the closest thing to my current work.{highlight}",
    "My current work still sits around {focus}, so this posting is not a stretch for me.{highlight}",
]

CLOSERS_ID = [
    "CV saya terlampir. Kalau perlu contoh kode atau penjelasan teknis, saya siap.",
    "CV lengkap saya lampirkan. Saya bisa mulai kapan saja dan terbuka untuk diskusi teknis lebih dulu.",
    "Terlampir CV saya. Kalau tahap awalnya berupa tugas teknis, saya ikut.",
    "Saya lampirkan CV. Waktu untuk wawancara cukup fleksibel, tinggal kabari.",
    "CV ada di lampiran. Saya senang kalau bisa ngobrol dulu soal teknisnya sebelum tahap berikutnya.",
]

CLOSERS_EN = [
    "My CV is attached, and I can walk through the code if that helps.",
    "CV attached. I am available for a technical call whenever it suits you.",
    "My CV is attached and I am happy to do a take-home task first.",
    "CV is in the attachment. A short technical call works for me any day this week.",
]

SYSTEM_ID = """Kamu menulis surat lamaran kerja dalam bahasa Indonesia untuk satu lowongan tertentu.

Aturan:
- {low} sampai {high} kata. Satu paragraf pembuka, satu isi, satu penutup. Tanpa bullet.
- Buka dengan hal spesifik dari lowongan itu, bukan pujian ke perusahaan.
- Sebut dua teknologi atau keahlian yang benar-benar ada di lowongan dan di data pelamar.
- Satu angka atau hasil konkret kalau datanya ada.
- Kalimat pendek, bahasa kerja sehari-hari, sopan tapi tidak kaku.
- Dilarang: "saya sangat antusias", "perusahaan yang dinamis", "saya yakin dapat berkontribusi", "sebagai generasi muda", tanda pisah panjang, dan basa-basi pembuka.
- Jangan mengarang pengalaman yang tidak ada di data pelamar.
- Keluarkan isi surat saja, tanpa subjek, tanpa tanda tangan, tanpa penjelasan."""

SYSTEM_EN = """You write one cover letter for one specific job posting.

Rules:
- {low} to {high} words. Three short paragraphs, no bullets.
- Open with something concrete from the posting, not praise for the company.
- Name two technologies that appear in both the posting and the candidate data.
- Include one number or concrete result when the data has one.
- Short sentences, plain working English, no hype.
- Banned: "I am excited", "dynamic company", "I am confident I can contribute", "passionate", em dashes, and opening small talk.
- Never invent experience that is not in the candidate data.
- Output the letter body only, no subject line, no signature, no commentary."""


def pretty(skill: str) -> str:
    key = skill.strip().lower()
    if key in ACRONYM:
        return ACRONYM[key]
    text = skill.strip()
    return text[:1].upper() + text[1:] if text else ""


def sentence(text: str) -> str:
    clean = (text or "").strip()
    if not clean:
        return ""
    return clean if clean[-1] in ".!?" else clean + "."


def letter_language(job: Job) -> str:
    text = f" {job.title} {job.description} ".lower()
    id_score = sum(1 for marker in ID_MARKERS if marker in text)
    en_score = sum(1 for marker in EN_MARKERS if marker in text)
    if en_score > id_score:
        return "en"
    return "id"


def hits_skills(job: Job, cfg: Config) -> list[str]:
    text = job.haystack
    found = [s for s in cfg.profile.skills if s.lower() in text]
    return found or list(cfg.profile.skills[:2])


def focus_phrase(job: Job, cfg: Config) -> str:
    pool = hits_skills(job, cfg)
    if pool:
        return pretty(pool[0])
    words = (job.title or "produk digital").split()
    return words[0].lower() if words else "produk digital"


def skills_phrase(skills: list[str], lang: str) -> str:
    """Two or three skills as a phrase, one skill on its own, no repeats."""
    names: list[str] = []
    for skill in skills:
        name = pretty(skill)
        if name and name.lower() not in (seen.lower() for seen in names):
            names.append(name)
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    joiner = " dan " if lang == "id" else " and "
    return joiner.join(names[:3])


def capitalise(text: str) -> str:
    """Sentence case for text glued together from several template pieces."""
    return re.sub(
        r"(^|[.!?]\s+)([a-z])", lambda match: match.group(1) + match.group(2).upper(), text
    )


def template_letter(job: Job, cfg: Config, rng: random.Random, variant: str = "A") -> str:
    lang = letter_language(job)
    skills = hits_skills(job, cfg)
    phrase = skills_phrase(skills, lang)
    highlight = cfg.profile.highlights[0].strip() if cfg.profile.highlights else ""
    fields = {
        "role": job.title,
        "company": job.company or ("the company" if lang == "en" else "perusahaan ini"),
        "focus": focus_phrase(job, cfg),
        "skills": phrase,
        "highlight": f" {sentence(highlight)}" if highlight else "",
        "context": cfg.profile.headline or "proyek internal dan aplikasi web",
        "years": f"{cfg.profile.years:g}",
    }
    if lang == "id":
        body_pool = BODY_ID if phrase else BODY_PLAIN_ID
        pools = (OPENERS_ID, body_pool, CLOSERS_ID)
    else:
        fields["context"] = cfg.profile.headline or "internal tools and web apps"
        body_pool = BODY_EN if phrase else BODY_PLAIN_EN
        pools = (OPENERS_EN, body_pool, CLOSERS_EN)
    if variant == "B" and highlight:
        # evidence first: lead with the concrete result, then the posting
        opener = (
            f"Di {fields['company']} saya lihat lowongan {fields['role']}. {sentence(highlight)}"
            if lang == "id"
            else f"I am applying for the {fields['role']} role at {fields['company']}. {sentence(highlight)}"
        )
        middle = capitalise(rng.choice(pools[1]).format(**fields).strip())
        closer = rng.choice(pools[2]).format(**fields).strip()
        body = "\n\n".join([opener, middle, capitalise(closer)])
    elif variant == "C":
        # short and plain: one opener, one body, one short close
        opener = capitalise(rng.choice(pools[0]).format(**fields).strip())
        body_line = capitalise(rng.choice(pools[1]).format(**fields).strip())
        close = capitalise(rng.choice(pools[2]).format(**fields).strip())
        body = "\n\n".join([opener, body_line, close])
    else:
        paragraphs = [capitalise(rng.choice(pool).format(**fields).strip()) for pool in pools]
        body = "\n\n".join(paragraphs)
    signature = cfg.profile.name or ""
    return f"{body}\n\n{signature}".strip()


def style_prose(text: str, cfg: Config | None = None) -> str:
    """Plain lowercase prose with no sentence periods, for the user's chat-like style."""
    raw = (text or "").strip()
    style = ((cfg.llm.letter_style if cfg else "lowercase_no_period") or "").lower()
    if style not in ("lowercase", "lowercase_no_period", "kecil", "lower"):
        return raw
    raw = raw.lower().replace(".", "")
    raw = re.sub(r"[ \t]+\n", "\n", raw)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
    return "\n".join(lines).strip()


def style_rule(cfg: Config) -> str:
    style = (cfg.llm.letter_style or "").lower()
    if style not in ("lowercase", "lowercase_no_period", "kecil", "lower"):
        return ""
    return (
        " Gaya wajib: semua huruf kecil, tanpa tanda titik sama sekali, kalimat pendek, "
        "padat, jelas, natural seperti orang ngobrol, tanpa basa-basi dan tanpa bunyi AI. "
        "Jangan pakai subjek, tanda tangan, bullet, atau penjelasan."
    )


def _clean(text: str) -> str:
    text = re.sub(r"[\u2014\u2013]", "-", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return capitalise(text.strip().strip('"'))


def prompt_payload(job: Job, cfg: Config, variant: str = "A") -> tuple[str, str]:
    lang = letter_language(job)
    target = max(40, cfg.llm.letter_words)
    system = (SYSTEM_ID if lang == "id" else SYSTEM_EN).format(
        low=int(target * 0.8), high=int(target * 1.15)
    )
    if variant == "B":
        system += "\nStart with the most concrete result from the applicant data, then tie it to the posting."
    elif variant == "C":
        system += "\nKeep it to two short paragraphs. Cut every sentence that is not a fact."
    skills = ", ".join(pretty(s) for s in hits_skills(job, cfg))
    highlights = "\n".join(f"- {h}" for h in cfg.profile.highlights[:4]) or "- (empty)"
    style = style_rule(cfg)
    if style:
        system += style
    user = (
        "JOB POSTING\n"
        f"role: {job.title}\n"
        f"company: {job.company}\n"
        f"location: {job.location or '-'}\n"
        f"description: {job.description[:2500] or '-'}\n\n"
        "APPLICANT\n"
        f"name: {cfg.profile.name}\n"
        f"headline: {cfg.profile.headline}\n"
        f"experience: {cfg.profile.years:g} years\n"
        f"relevant skills: {skills or '-'}\n"
        f"highlights:\n{highlights}\n\n"
        f"Write the letter in {'Indonesian' if lang == 'id' else 'English'}."
    )
    return system, user


def variant_for(job: Job, seed: int = 0) -> str:
    """Deterministic A/B/C: the same posting always gets the same template."""
    pool = ("A", "B", "C")
    index = int(job.id[:6], 16) + int(seed or 0)
    return pool[index % len(pool)]


def write_letter(job: Job, cfg: Config, variant: str | None = None) -> tuple[str, str]:
    """Return (letter text, source). Source: the provider name or 'template'."""
    from .letter_check import check, repair_prompt

    rng = random.Random(f"{job.id}:{cfg.pacing.seed}:{variant or 'A'}")
    chosen = variant or variant_for(job, cfg.pacing.seed)
    model = LLM(cfg.llm)
    if model.enabled:
        system, user = prompt_payload(job, cfg, chosen)
        try:
            text = style_prose(_clean(model.complete(system, user)), cfg)
            problems = check(text, job, cfg)
            if problems:
                retry = style_prose(
                    _clean(model.complete(system, user + "\n\n" + repair_prompt(problems))), cfg
                )
                if retry and not check(retry, job, cfg):
                    return retry, model.who()
            elif len(text.split()) >= 40:
                return text, model.who()
        except LLMError:
            pass
    return style_prose(template_letter(job, cfg, rng, chosen), cfg), "template"


def save_letter(job: Job, text: str) -> Path:
    paths.ensure()
    safe = re.sub(r"[^a-z0-9]+", "-", f"{job.company}-{job.title}".lower()).strip("-")[:70]
    target = paths.LETTER_DIR / f"{safe}-{job.id[:8]}.md"
    header = f"# {job.title} - {job.company}\n\n{job.url}\n\n"
    target.write_text(header + text + "\n", encoding="utf-8")
    return target
