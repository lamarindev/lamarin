"""Data yang lewat pipeline. Semua portal dinormalkan ke Job."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"[ \t\u00a0]+")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def plain(html: str) -> str:
    text = TAG_RE.sub(" ", html or "")
    text = (
        text.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
    )
    return WS_RE.sub(" ", text).strip()


@dataclass
class Job:
    portal: str
    external_id: str
    title: str
    company: str
    url: str
    location: str = ""
    remote: bool = False
    salary: str = ""
    employment: str = ""
    posted_at: str = ""
    description: str = ""
    skills: list[str] = field(default_factory=list)
    score: int = 0
    notes: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    id: str = ""

    def __post_init__(self) -> None:
        if not self.id:
            digest = hashlib.sha1(f"{self.portal}:{self.external_id}".encode()).hexdigest()
            self.id = digest[:16]

    @property
    def haystack(self) -> str:
        parts = [self.title, self.company, self.description, " ".join(self.skills)]
        return " ".join(parts).lower()


@dataclass
class Application:
    job_id: str
    portal: str
    mode: str
    status: str = "draft"
    letter: str = ""
    note: str = ""
    created_at: str = field(default_factory=now)
    submitted_at: str = ""


STATUSES = ("draft", "ready", "submitted", "manual", "skipped", "failed")
MODES = ("manual", "assisted", "auto")
