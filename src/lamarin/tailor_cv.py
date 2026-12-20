"""A CV per posting, ATS friendly.

Only ordering and emphasis change between postings: the same skills, the same
highlights, the same education line. Matching items move to the top and the
headline names the role being applied for, nothing is added and nothing is
dropped. The PDF is single column, real text, no tables and no icons, with Arial
so every parser reads it the same way.
"""

from __future__ import annotations

import html
import subprocess
from pathlib import Path

from . import paths
from .browser import CHROME_CANDIDATES
from .config import Config, Profile
from .models import Job


def _key(text: str) -> str:
    return " ".join((text or "").lower().split())


def ordered_skills(profile: Profile, job: Job) -> list[str]:
    haystack = _key(f"{job.title} {job.description} {' '.join(job.skills)}")
    matched = [s for s in profile.skills if _key(s) in haystack]
    rest = [s for s in profile.skills if s not in matched]
    return matched + rest


def ordered_highlights(profile: Profile, job: Job) -> list[str]:
    haystack = _key(f"{job.title} {job.description}")

    def score(item: str) -> int:
        words = [word for word in _key(item).split() if len(word) > 3]
        return sum(1 for word in words if word in haystack)

    return sorted(profile.highlights, key=score, reverse=True)


def build(profile: Profile, job: Job) -> dict:
    contact = [profile.email, profile.phone, profile.city, profile.linkedin, profile.github]
    education = " ".join(
        part
        for part in (
            profile.education,
            profile.major,
            f"GPA {profile.gpa}" if profile.gpa else "",
            profile.grad_year,
        )
        if part
    )
    return {
        "name": profile.name,
        "headline": job.title or profile.headline,
        "contact": [item for item in contact if item],
        "summary": profile.headline,
        "skills": ordered_skills(profile, job),
        "highlights": ordered_highlights(profile, job),
        "education": education,
        "years": profile.years,
        "portfolio": profile.portfolio,
    }


def render_html(cv: dict) -> str:
    def esc(value: str) -> str:
        return html.escape(str(value or ""))

    skills = ", ".join(esc(skill) for skill in cv["skills"])
    highlights = "".join(f"<li>{esc(item)}</li>" for item in cv["highlights"])
    contact = " | ".join(esc(item) for item in cv["contact"])
    education = esc(cv["education"])
    portfolio = esc(cv["portfolio"])
    sections = [
        f"<h1>{esc(cv['name'])}</h1>",
        f"<p class='role'>{esc(cv['headline'])}</p>",
        f"<p class='contact'>{contact}</p>",
    ]
    if cv["summary"]:
        sections.append(f"<p class='summary'>{esc(cv['summary'])}</p>")
    if skills:
        sections.append(f"<h2>Skills</h2><p>{skills}</p>")
    if highlights:
        sections.append(f"<h2>Selected work</h2><ul>{highlights}</ul>")
    if education:
        sections.append(f"<h2>Education</h2><p>{education}</p>")
    if portfolio:
        sections.append(f"<h2>Portfolio</h2><p>{portfolio}</p>")
    body = "\n".join(sections)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{esc(cv["name"])} - {esc(cv["headline"])}</title>
<style>
@page {{ size: A4; margin: 18mm 18mm 18mm 18mm; }}
body {{ font-family: Arial, Helvetica, sans-serif; font-size: 10.5pt; line-height: 1.42;
  color: #000; background: #fff; margin: 0; }}
h1 {{ font-size: 18pt; margin: 0 0 2pt; letter-spacing: 0; }}
h2 {{ font-size: 11pt; text-transform: uppercase; letter-spacing: .6pt; margin: 14pt 0 4pt;
  border-bottom: 1px solid #000; padding-bottom: 2pt; }}
p {{ margin: 0 0 6pt; }}
.role {{ font-size: 11.5pt; font-weight: bold; margin-bottom: 3pt; }}
.contact {{ font-size: 9.5pt; margin-bottom: 10pt; }}
.summary {{ margin-bottom: 8pt; }}
ul {{ margin: 0 0 6pt; padding-left: 16pt; }}
li {{ margin-bottom: 3pt; }}
</style></head>
<body>
{body}
</body></html>"""


def chrome_binary() -> str:
    import os

    override = os.environ.get("LAMARIN_CHROME")
    if override and Path(override).exists():
        return override
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return ""


def render_pdf(document: str, target: Path) -> bool:
    """Chrome headless print. Arial is installed on the same machine as Chrome."""
    binary = chrome_binary()
    if not binary:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    html_path = target.with_suffix(".html")
    html_path.write_text(document, encoding="utf-8")
    try:
        subprocess.run(
            [
                binary,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--no-pdf-header-footer",
                "--print-to-pdf-no-header",
                f"--print-to-pdf={target}",
                html_path.resolve().as_uri(),
            ],
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return target.exists() and target.stat().st_size > 1500


def ensure(job: Job, cfg: Config) -> str:
    """Path to the tailored PDF for this posting, or empty when rendering failed."""
    if not cfg.profile.name:
        return ""
    try:
        cv = build(cfg.profile, job)
        target = (
            paths.DATA_DIR
            / "cvs"
            / f"{job.id[:12]}-{job.company[:24]}-{job.title[:24]}.pdf".replace(" ", "-")
        )
        target = Path("".join(ch for ch in str(target) if ch.isalnum() or ch in "/._-"))
        if target.exists() and target.stat().st_size > 1500:
            return str(target)
        if render_pdf(render_html(cv), target):
            return str(target)
    except Exception:  # noqa: BLE001 - a CV is an extra; never block the apply flow
        return ""
    return ""


def facts(cv: dict) -> set[str]:
    """Set of facts shown, used to prove the order changed and not the content."""
    return set(cv["skills"]) | set(cv["highlights"]) | {cv["education"], cv["name"]}


__all__ = [
    "build",
    "chrome_binary",
    "ensure",
    "facts",
    "ordered_highlights",
    "ordered_skills",
    "render_html",
    "render_pdf",
]
