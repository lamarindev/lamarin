"""A job from a link you found yourself, not from search results.

The point is simple: people often get a job link from a WhatsApp group or a
friend, and do not want to re-run a search just to add one posting.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from .models import Job
from .portals.ats import detect as detect_ats

HOSTS = (
    ("kalibrr", re.compile(r"(^|\.)kalibrr\.com$")),
    ("glints", re.compile(r"(^|\.)glints\.com$")),
    ("dealls", re.compile(r"(^|\.)dealls\.com$")),
    ("jobstreet", re.compile(r"(^|\.)(jobstreet|seek)\.com(\.au)?$")),
    ("linkedin", re.compile(r"(^|\.)linkedin\.com$")),
)


def portal_for(url: str) -> str | None:
    """Portal name from the link host, or None when it is unknown."""
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return None
    if detect_ats(url) is not None:
        return "ats"
    for name, pattern in HOSTS:
        if pattern.search(host):
            return name
    return None


def job_from_url(url: str) -> Job | None:
    """The minimal Job the agent needs to open. The title is filled after the page is read."""
    clean = url.strip()
    if not clean.startswith(("http://", "https://")):
        return None
    portal = portal_for(clean)
    if portal is None:
        return None
    path = urlparse(clean).path.strip("/")
    slug = path.split("/")[-1] if path else urlparse(clean).hostname or ""
    return Job(
        portal=portal,
        external_id=clean,
        title=slug.replace("-", " ")[:80] or "(from link)",
        company=urlparse(clean).hostname or "",
        url=clean,
        raw={"source": "manual link"},
    )
