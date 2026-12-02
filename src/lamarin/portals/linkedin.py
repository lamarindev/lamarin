"""LinkedIn through the guest endpoint, no login.

Enough for research and preparing an application. Automatic submit is
deliberately not provided: automatic Easy Apply is the fastest way to get an
account permanently limited.
"""

from __future__ import annotations

import html as html_lib
import re

from ..models import Application, Job, plain
from .base import Ctx, Portal

API = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
CARD_SPLIT = re.compile(r"<li>(.*?)</li>", re.S)
TITLE_RE = re.compile(r"base-search-card__title[^>]*>(.*?)<", re.S)
COMPANY_RE = re.compile(r"base-search-card__subtitle[^>]*>(.*?)</h4>", re.S)
LOCATION_RE = re.compile(r"job-search-card__location[^>]*>(.*?)<", re.S)
DATE_RE = re.compile(r'<time[^>]*datetime="([^"]+)"', re.S)
LINK_RE = re.compile(r'href="(https://[a-z]{2,3}\.linkedin\.com/jobs/view/[^"?]+)')


def text_of(pattern: re.Pattern, block: str) -> str:
    match = pattern.search(block)
    if not match:
        return ""
    return plain(html_lib.unescape(re.sub(r"<[^>]+>", " ", match.group(1)))).strip()


class Linkedin(Portal):
    name = "linkedin"
    label = "LinkedIn"
    needs_login = False
    allows_auto = False
    mode_hint = "manual"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        found: list[Job] = []
        seen: set[str] = set()
        start = 0
        kena = 0
        while len(found) < limit and start < 200:
            response = ctx.client.get(
                API,
                params={"keywords": query, "location": "Indonesia", "start": start},
                headers={"accept": "text/html"},
            )
            if response.status_code == 429:
                kena += 1
                ctx.note(f"linkedin: hit 429 ({kena}), pausing briefly")
                ctx.human.pause(5.0, 7.0)
                if kena >= 2:
                    ctx.note("linkedin: 429 twice, stopping before it gets worse")
                    break
                continue
            if response.status_code != 200:
                break
            cards = self._parse(response.text)
            if not cards:
                break
            for card in cards:
                if card.external_id in seen:
                    continue
                seen.add(card.external_id)
                found.append(card)
                if len(found) >= limit:
                    break
            start += 10
            ctx.human.pause(1.0, 2.2)
        return found[:limit]

    def _parse(self, page: str) -> list[Job]:
        jobs: list[Job] = []
        for block in CARD_SPLIT.findall(page):
            link = LINK_RE.search(block)
            if not link:
                continue
            url = link.group(1)
            job_id = url.rstrip("/").rsplit("-", 1)[-1]
            title = text_of(TITLE_RE, block)
            if not title:
                continue
            date_match = DATE_RE.search(block)
            jobs.append(
                Job(
                    portal=self.name,
                    external_id=job_id,
                    title=title,
                    company=text_of(COMPANY_RE, block),
                    url=url,
                    location=text_of(LOCATION_RE, block),
                    posted_at=date_match.group(1) if date_match else "",
                    description=title,
                )
            )
        return jobs

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        ctx.note(f"linkedin: opening {job.url} in the browser, the rest is manual")
        chrome = self.ensure_chrome(ctx)
        page = chrome.page()
        page.goto(job.url, wait_until="domcontentloaded", timeout=60000)
        ctx.human.pause(2.0, 4.0)
        return Application(
            job_id=job.id,
            portal=self.name,
            mode="manual",
            status="manual",
            letter=letter,
            note="opened in the browser, submit manually",
        )
