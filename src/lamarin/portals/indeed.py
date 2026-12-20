"""Indeed Indonesia.

Indeed answers 403 to every datacentre address and shows a security check. On a
residential connection the rendered DOM works, so search reads the cards inside a
real browser profile and the parser is kept separate for fixture tests.
"""

from __future__ import annotations

import html as html_lib
import re

from ..models import Application, Job
from .base import Ctx, Portal

BASE = "https://id.indeed.com"
CARD = re.compile(r'<a[^>]+data-jk="([^"]+)"[^>]*>(.*?)</a>', re.S)
TITLE = re.compile(r'<span[^>]*title="([^"]+)"', re.S)
COMPANY = re.compile(r'data-testid="company-name"[^>]*>(.*?)<', re.S)
LOCATION = re.compile(r'data-testid="text-location"[^>]*>(.*?)<', re.S)
SNIPPET = re.compile(r'data-testid="belowJobSnippet"[^>]*>(.*?)</div>', re.S)
SALARY = re.compile(r'data-testid="attribute_snippet_testid"[^>]*>(.*?)<', re.S)


def _text(fragment: str) -> str:
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment or "")).split())


def parse_cards(html: str) -> list[dict]:
    out = []
    text = html or ""
    starts = [match.start() for match in re.finditer(r'data-jk="', text)]
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else min(len(text), start + 2500)
        block = text[start:end]
        jk = re.search(r'data-jk="([^"]+)"', block)
        if not jk:
            continue
        title = TITLE.search(block)
        if not title:
            continue
        company = COMPANY.search(block)
        location = LOCATION.search(block)
        snippet = SNIPPET.search(block)
        salary = SALARY.search(block)
        out.append(
            {
                "jk": jk.group(1),
                "title": _text(title.group(1)),
                "company": _text(company.group(1)) if company else "",
                "location": _text(location.group(1)) if location else "",
                "description": _text(snippet.group(1)) if snippet else "",
                "salary": _text(salary.group(1)) if salary else "",
            }
        )
    return out


class Indeed(Portal):
    name = "indeed"
    label = "Indeed ID"
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        chrome = self.ensure_chrome(ctx)
        page = chrome.page()
        url = f"{BASE}/jobs?q={query}&l=Indonesia"
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        ctx.human.pause(1.5, 3.0)
        body = ""
        try:
            body = page.content()
        except Exception:  # noqa: BLE001 - page may have navigated
            return []
        if "permintaan diblokir" in body.lower() or "security check" in body.lower():
            ctx.note("indeed: blocked from this connection; use a residential profile or skip")
            return []
        cards = parse_cards(body)
        jobs = []
        for card in cards[:limit]:
            jobs.append(
                Job(
                    portal=self.name,
                    external_id=card["jk"],
                    title=card["title"],
                    company=card["company"],
                    url=f"{BASE}/viewjob?jk={card['jk']}",
                    location=card["location"],
                    salary=card["salary"],
                    description=" ".join(
                        part
                        for part in (card["title"], card["company"], card["description"])
                        if part
                    ),
                )
            )
        return jobs

    def detail(self, ctx: Ctx, job: Job) -> Job | None:
        chrome = self.ensure_chrome(ctx)
        page = chrome.page()
        try:
            page.goto(job.url, wait_until="domcontentloaded", timeout=60000)
            ctx.human.pause(1.0, 2.0)
            text = page.inner_text("body")[:9000]
        except Exception:  # noqa: BLE001 - page still shows list data
            return None
        if "permintaan diblokir" in text.lower():
            return None
        if len(text) > len(job.description):
            job.description = " ".join(text.split())[:9000]
        return job

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        return self.browser_apply(ctx, job, mode, letter)
