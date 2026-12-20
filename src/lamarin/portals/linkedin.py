"""LinkedIn.

Two search paths. Logged out uses the guest endpoint (ten cards a page). When the
Chrome profile has a session, the logged-in search page is read instead, which
returns more postings and works for jobs the guest endpoint hides. Applying stays
assisted: the agent fills an Easy Apply form if one opens, the human presses send.
Automatic on LinkedIn is the fastest way to lose an account, so it is never offered.
"""

from __future__ import annotations

import html as html_lib
import re

from ..models import Application, Job, plain
from .base import Ctx, Portal

API = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
SEARCH = "https://www.linkedin.com/jobs/search/"
CARD_JS = """
() => [...document.querySelectorAll('li[data-occludable-job-id]')].map(li => {
  const txt = (sel) => { const el = li.querySelector(sel); return el ? (el.innerText || '').trim() : ''; };
  const link = li.querySelector('a[href*="/jobs/view/"]');
  return {
    id: li.getAttribute('data-occludable-job-id') || '',
    title: txt('.job-card-list__title, .base-search-card__title, strong'),
    company: txt('.job-card-container__primary-description, .base-search-card__subtitle, .artdeco-entity-lockup__subtitle'),
    location: txt('.job-card-container__metadata-item, .job-search-card__location, .artdeco-entity-lockup__caption'),
    href: link ? link.href.split('?')[0] : ''
  };
}).filter(item => item.title && item.id)
"""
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
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        from ..sessions import portal_session

        if portal_session("linkedin")["state"] not in ("no session", "expired"):
            logged_in = self._browser_search(ctx, query, limit)
            if logged_in:
                return logged_in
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

    def _browser_search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        """Logged in: read the search cards from the rendered page."""
        try:
            chrome = self.ensure_chrome(ctx)
            page = chrome.page()
            page.goto(
                f"{SEARCH}?keywords={query}&location=Indonesia",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            ctx.human.pause(2.0, 3.6)
            collected: dict[str, Job] = {}
            for _ in range(4):
                for item in page.evaluate(CARD_JS) or []:
                    job_id = str(item.get("id") or "")
                    if not job_id or job_id in collected:
                        continue
                    url = item.get("href") or f"https://www.linkedin.com/jobs/view/{job_id}"
                    collected[job_id] = Job(
                        portal=self.name,
                        external_id=job_id,
                        title=str(item.get("title") or ""),
                        company=str(item.get("company") or ""),
                        url=url,
                        location=str(item.get("location") or ""),
                        description=" ".join(
                            str(item.get(key) or "") for key in ("title", "company", "location")
                        ),
                    )
                    if len(collected) >= limit:
                        return list(collected.values())[:limit]
                page.mouse.wheel(0, 900)
                ctx.human.pause(1.2, 2.4)
            return list(collected.values())[:limit]
        except Exception as exc:  # noqa: BLE001 - fall back to the guest endpoint
            ctx.note(f"linkedin: logged-in search failed ({type(exc).__name__}), using guest api")
            return []

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        if mode in ("assisted", "auto"):
            ctx.note("linkedin: filling the Easy Apply form, submit stays with you")
            return self.browser_apply(ctx, job, "assisted", letter)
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
