"""Jobstreet.

Semua jalur HTTP ditolak: API v5 balas 403 Cloudflare, baik dari curl maupun dari
fetch di dalam tab. Yang jalan cuma halaman HTML setelah dirender browser, jadi
lowongan dibaca dari kartu DOM-nya dan halaman lamaran dibuka apa adanya.
"""

from __future__ import annotations

import re

from ..models import Application, Job
from .base import Ctx, Portal

BASE = "https://id.jobstreet.com"

CARD_JS = """
() => {
  const cards = [...document.querySelectorAll('article')];
  const txt = (root, sel) => {
    const el = root.querySelector(sel);
    return el ? (el.innerText || '').trim() : '';
  };
  const attr = (root, sel, name) => {
    const el = root.querySelector(sel);
    return el ? (el.getAttribute(name) || '') : '';
  };
  return cards.map(card => ({
    title: txt(card, '[data-automation="jobTitle"]'),
    href: attr(card, 'a[href*="/job/"]', 'href'),
    company: txt(card, '[data-automation="jobCompany"]'),
    location: txt(card, '[data-automation="jobLocation"]'),
    listed: txt(card, '[data-automation="jobListingDate"]'),
    salary: txt(card, '[data-automation="jobSalary"]'),
    teaser: txt(card, '[data-automation="jobShortDescription"]'),
  })).filter(card => card.title && card.href);
}
"""


def keyword_slug(query: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (query or "").lower()).strip("-") or "jobs"


class Jobstreet(Portal):
    name = "jobstreet"
    label = "Jobstreet"
    needs_login = True
    allows_auto = False
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        chrome = self.ensure_chrome(ctx)
        page = chrome.page()
        found: list[Job] = []
        seen: set[str] = set()
        page_no = 1
        while len(found) < limit and page_no <= 4:
            url = f"{BASE}/{keyword_slug(query)}-jobs?page={page_no}"
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            ctx.human.after_nav()
            if "Attention Required" in (page.title() or ""):
                ctx.note("jobstreet: kena challenge Cloudflare, buka manual dulu sekali")
                break
            ctx.human.read_page(page)
            try:
                cards = page.evaluate(CARD_JS)
            except Exception:  # noqa: BLE001 - DOM berubah
                break
            if not cards:
                break
            for card in cards:
                job = self._to_job(card)
                if job.external_id in seen:
                    continue
                seen.add(job.external_id)
                found.append(job)
                if len(found) >= limit:
                    break
            page_no += 1
            ctx.human.pause(1.5, 4.0)
        return found

    def _to_job(self, card: dict) -> Job:
        href = (card.get("href") or "").split("?")[0]
        match = re.search(r"/job/(\d+)", href)
        job_id = match.group(1) if match else href.rsplit("/", 1)[-1]
        return Job(
            portal=self.name,
            external_id=job_id,
            title=card.get("title") or "",
            company=card.get("company") or "",
            url=f"{BASE}{href}" if href.startswith("/") else href,
            location=card.get("location") or "",
            salary=card.get("salary") or "",
            posted_at=card.get("listed") or "",
            description=card.get("teaser") or "",
            raw={"href": href},
        )

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        if mode == "auto":
            ctx.note("jobstreet: auto dimatikan, quick apply-nya butuh sesi login aktif")
        return self.browser_apply(ctx, job, mode, letter)
