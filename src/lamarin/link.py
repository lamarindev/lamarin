"""A job from a link you found yourself, not from search results.

The point is simple: people often get a job link from a WhatsApp group or a
friend, and do not want to re-run a search just to add one posting.
"""

from __future__ import annotations

import html as html_lib
import re
from urllib.parse import urlparse

from .models import Job, plain
from .portals.ats import detect as detect_ats

HOSTS = (
    ("kalibrr", re.compile(r"(^|\.)kalibrr\.com$")),
    ("glints", re.compile(r"(^|\.)glints\.com$")),
    ("dealls", re.compile(r"(^|\.)dealls\.com$")),
    ("jobstreet", re.compile(r"(^|\.)(jobstreet|seek)\.com(\.au)?$")),
    ("linkedin", re.compile(r"(^|\.)linkedin\.com$")),
)

OG_RE = re.compile(
    r"<meta[^>]+property=[\"']og:(title|site_name)[\"'][^>]+content=[\"']([^\"']*)[\"']", re.I
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
META_DESC_RE = re.compile(
    r"<meta[^>]+name=[\"']description[\"'][^>]+content=[\"']([^\"']*)[\"']", re.I
)
HEAD_RE = re.compile(r"<head[^>]*>(.*?)</head>", re.S | re.I)
PIPE_SUFFIX = re.compile(r"\s+\|\s+.*$")
DASH_SUFFIX = re.compile(r"\s+-\s+.*$")
PLACEHOLDER = ("job application", "apply", "careers", "home")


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
    """The minimal Job the agent needs to open. `enrich` fills the real title and company."""
    clean = url.strip()
    if not clean.startswith(("http://", "https://")):
        return None
    portal = portal_for(clean)
    if portal is None:
        return None
    path = urlparse(clean).path.strip("/")
    slug = path.split("/")[-1] if path else ""
    return Job(
        portal=portal,
        external_id=clean,
        title=slug.replace("-", " ").replace("_", " ")[:80] or "(job from a link)",
        company="",
        url=clean,
        raw={"source": "manual link"},
    )


def page_identity(page_html: str) -> tuple[str, str]:
    """(title, company) from the head of a posting page, empty when it cannot be read."""
    head = HEAD_RE.search(page_html)
    block = head.group(1) if head else page_html[:20000]
    metas: dict[str, str] = {}
    for key, value in OG_RE.findall(block):
        metas.setdefault(key.lower(), html_lib.unescape(value).strip())
    title = metas.get("title", "")
    if not title:
        match = TITLE_RE.search(block)
        title = html_lib.unescape(match.group(1)).strip() if match else ""
    company = metas.get("site_name", "")
    if title and " at " in title and len(title.split(" at ")[0]) > 2:
        role, _, rest = title.partition(" at ")
        title = role.strip()
        company = company or rest.split("|")[0].strip()
    elif title:
        title = DASH_SUFFIX.sub("", PIPE_SUFFIX.sub("", title)).strip()
    if title.lower() in PLACEHOLDER:
        title = ""
    return " ".join(title.split()), " ".join(company.split())


def page_description(page_html: str) -> str:
    """The meta description, which is the only text a posting page offers cheaply."""
    head = HEAD_RE.search(page_html)
    block = head.group(1) if head else page_html[:20000]
    match = META_DESC_RE.search(block)
    if not match:
        return ""
    return " ".join(html_lib.unescape(match.group(1)).split())


def greenhouse_detail(job: Job, client) -> dict:
    """The board API carries the company and the full description; the page does not."""
    board = detect_ats(job.url)
    if board is None or board.kind != "greenhouse":
        return {}
    match = re.search(r"/jobs/(\d+)", job.url)
    if not match:
        return {}
    try:
        response = client.get(
            f"https://boards-api.greenhouse.io/v1/boards/{board.token}/jobs/{match.group(1)}",
            timeout=10.0,
        )
        response.raise_for_status()
        data = response.json()
    except Exception:  # noqa: BLE001 - the detail endpoint is a bonus, not a requirement
        return {}
    return data if isinstance(data, dict) else {}


def enrich(job: Job, client, timeout: float = 10.0) -> Job:
    """Read the posting head so the score and the letter see a real title and company.

    Best effort: a blocked or slow page leaves the job as it was.
    """
    if not job.url:
        return job
    detail = greenhouse_detail(job, client)
    try:
        response = client.get(job.url, timeout=timeout)
        response.raise_for_status()
    except Exception:  # noqa: BLE001 - the link may sit behind a login or a bot wall
        response = None
    if response is not None:
        title, company = page_identity(response.text)
        if title:
            job.title = title[:120]
        if company:
            job.company = company[:80]
        if not job.description:
            job.description = page_description(response.text)[:1200]
    if detail:
        job.title = (detail.get("title") or job.title)[:120]
        job.company = (detail.get("company_name") or job.company)[:80]
        content = plain(detail.get("content"))
        if content:
            job.description = content[:6000]
        job.closes_at = ((detail.get("application_deadline") or "")[:10]) or job.closes_at
    return job
