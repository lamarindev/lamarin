"""Loker.id.

The list page is server rendered and carries JSON-LD plus article cards. The job
page carries a JobPosting block with the full description.
"""

from __future__ import annotations

import html as html_lib
import json
import re

from ..models import Application, Job, plain
from .base import Ctx, Portal

BASE = "https://www.loker.id"
SEARCH = BASE + "/cari-lowongan-kerja"
ARTICLE = re.compile(r'<article[^>]*data-id="(\d+)"[^>]*>(.*?)</article>', re.S)
LINK = re.compile(r'<a[^>]+href="([^"]+\.html)"[^>]*>(.*?)</a>', re.S)
TITLE = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S)
COMPANY = re.compile(r'<span[^>]*class="[^"]*text-secondary-600[^"]*"[^>]*>(.*?)</span>', re.S)
LOCATION = re.compile(r'<span[^>]*translate="no"[^>]*>(.*?)</span>', re.S)
LD_JSON = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def _text(fragment: str) -> str:
    return plain(html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment or "")))


def parse_cards(html: str) -> list[dict]:
    out: list[dict] = []
    for match in ARTICLE.finditer(html or ""):
        item_id, block = match.group(1), match.group(2)
        link = LINK.search(block)
        title = TITLE.search(block)
        if not link or not title:
            continue
        company = COMPANY.search(block)
        location = LOCATION.search(block)
        location_text = _text(location.group(1)) if location else ""
        location_text = re.split(r"·|<!--", location_text)[0].strip(" -")
        out.append(
            {
                "id": item_id,
                "href": link.group(1),
                "title": _text(title.group(1)),
                "company": _text(company.group(1)) if company else "",
                "location": location_text,
            }
        )
    return out


def parse_detail(html: str) -> dict:
    for raw in LD_JSON.findall(html or ""):
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            org = data.get("hiringOrganization") or {}
            location = data.get("jobLocation") or {}
            address = (location.get("address") or {}) if isinstance(location, dict) else {}
            salary = data.get("baseSalary") or {}
            value = salary.get("value") or {} if isinstance(salary, dict) else {}
            amount = ""
            if isinstance(value, dict) and value.get("value"):
                amount = str(value["value"])
            return {
                "description": plain(data.get("description") or ""),
                "company": org.get("name") if isinstance(org, dict) else "",
                "location": address.get("addressLocality") or "",
                "salary": amount,
                "posted_at": str(data.get("datePosted") or "")[:10],
                "closes_at": str(data.get("validThrough") or "")[:10],
                "employment": data.get("employmentType") or "",
            }
    return {}


class Lokerid(Portal):
    name = "lokerid"
    label = "Loker.id"
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        found: list[Job] = []
        page = 1
        while len(found) < limit and page <= 4:
            response = ctx.client.get(
                SEARCH,
                params={"q": query, "page": page} if page > 1 else {"q": query},
                headers={"accept": "text/html"},
            )
            response.raise_for_status()
            cards = parse_cards(response.text)
            if not cards:
                break
            before = len(found)
            for card in cards:
                href = card["href"]
                url = href if href.startswith("http") else BASE + href
                found.append(
                    Job(
                        portal=self.name,
                        external_id=card["id"],
                        title=card["title"],
                        company=card["company"],
                        url=url,
                        location=card["location"],
                        description=" ".join(
                            part
                            for part in (card["title"], card["company"], card["location"])
                            if part
                        ),
                        raw={"href": href},
                    )
                )
                if len(found) >= limit:
                    break
            if len(found) == before:
                break
            page += 1
            ctx.human.pause(0.6, 1.5)
        return found

    def detail(self, ctx: Ctx, job: Job) -> Job | None:
        try:
            response = ctx.client.get(job.url, headers={"accept": "text/html"})
            response.raise_for_status()
        except Exception:  # noqa: BLE001 - list data still usable
            return None
        data = parse_detail(response.text)
        if not data:
            return None
        if data.get("description"):
            job.description = (job.description + " " + data["description"])[:12000].strip()
        for key in ("company", "location", "salary", "posted_at", "closes_at", "employment"):
            if data.get(key) and not getattr(job, key):
                setattr(job, key, data[key])
        return job

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        return self.browser_apply(ctx, job, mode, letter)
