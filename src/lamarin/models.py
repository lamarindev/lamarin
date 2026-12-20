"""Data that moves through the pipeline. Every portal is normalised to Job."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def plain(html: str | None) -> str:
    """Strip HTML. Entities are unescaped first, because Greenhouse sends escaped
    tags (`&lt;p&gt;`), and if the order is reversed those tags show up as text."""
    text = html or ""
    for _ in range(2):
        text = html_lib.unescape(text)
        text = TAG_RE.sub(" ", text)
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
    closes_at: str = ""
    description: str = ""
    skills: list[str] = field(default_factory=list)
    score: int = 0
    notes: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    id: str = ""
    # derived signals
    salary_monthly: int = 0
    company_size: str = ""
    industry: str = ""
    scam_flags: list[str] = field(default_factory=list)
    features: dict = field(default_factory=dict)

    @property
    def short_description(self) -> bool:
        """Boards that send a title and little else need a detail request before scoring."""
        return len(self.description) < 280

    def __post_init__(self) -> None:
        if not self.id:
            digest = hashlib.sha1(f"{self.portal}:{self.external_id}".encode()).hexdigest()
            self.id = digest[:16]

    @property
    def haystack(self) -> str:
        parts = [self.title, self.company, self.description, " ".join(self.skills)]
        return " ".join(parts).lower()

    def closed(self, today: str | None = None) -> bool:
        """True if the closing date has passed. Empty means unknown."""
        if not self.closes_at:
            return False
        day = today or datetime.now(UTC).date().isoformat()
        return self.closes_at[:10] < day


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
    variant: str = ""
    screenshot: str = ""
    evidence: dict = field(default_factory=dict)


SUBMIT_STOP = "submit clicked"
STATUSES = (
    "draft",
    "ready",
    "submitted",
    "manual",
    "skipped",
    "failed",
    "closed",
    "screening",
    "interview",
    "offer",
    "rejected",
    "ghosted",
)
# an application that reached a human, so the caps and the duplicate guard count it
OPEN_STATUSES = ("submitted", "ready", "manual", "screening", "interview", "offer")
MODES = ("manual", "assisted", "auto")
