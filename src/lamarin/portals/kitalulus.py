"""KitaLulus.

Search renders server side, so one GET carries the cards. The detail page talks
GraphQL with a persisted query; the same persisted hash answers any slug.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from urllib.parse import quote

from ..models import Application, Job, plain
from .base import Ctx, Portal

SEARCH = "https://www.kitalulus.com/lowongan"
GQL = "https://gql.kitalulus.com/graphql"
DETAIL_HASH = "899999f42f1e4fa80ce7aca87de022a707873ed5eca2c354125bcc6bfbc6a671"

CARD = re.compile(r'<a[^>]+href="(/lowongan/detail/([a-z0-9-]+))"[^>]*>(.*?)</a>', re.S)
TITLE = re.compile(r'<h3[^>]*title="([^"]+)"', re.S)
P_TITLE = re.compile(r'<p[^>]*title="([^"]+)"[^>]*>', re.S)
H3_TEXT = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S)


def _clean(fragment: str) -> str:
    return plain(html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment)))


def parse_cards(html: str) -> list[dict]:
    """Card block into dicts. Pure function so a fixture can prove a redesign."""
    out: list[dict] = []
    for match in CARD.finditer(html or ""):
        href, slug, block = match.group(1), match.group(2), match.group(3)
        title_match = TITLE.search(block) or H3_TEXT.search(block)
        title = html_lib.unescape(title_match.group(1)).strip() if title_match else ""
        title = _clean(title)
        if not title:
            continue
        titles = [html_lib.unescape(item) for item in P_TITLE.findall(block)]
        company = titles[0] if titles else ""
        location = next((t for t in titles if _looks_like_city(t)), "")
        salary = next(
            (t for t in titles if "Rp" in t or "juta" in t.lower() or "dinegosiasi" in t.lower()),
            "",
        )
        out.append(
            {
                "slug": slug,
                "href": href,
                "title": title,
                "company": company,
                "location": location,
                "salary": salary,
            }
        )
    return out


def _looks_like_city(text: str) -> bool:
    low = text.lower()
    return any(
        word in low
        for word in (
            "jakarta",
            "bandung",
            "surabaya",
            "kota ",
            "kabupaten",
            "yogyakarta",
            "medan",
            "semarang",
            "makassar",
            "bali",
            "denpasar",
            "tangerang",
            "depok",
            "bekasi",
            "remote",
            "lampung",
            "banten",
            "jawa",
        )
    )


class Kitalulus(Portal):
    name = "kitalulus"
    label = "KitaLulus"
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        response = ctx.client.get(
            SEARCH,
            params={"keyword": query},
            headers={"accept": "text/html"},
        )
        response.raise_for_status()
        cards = parse_cards(response.text)[:limit]
        jobs: list[Job] = []
        for card in cards:
            description = " ".join(
                part
                for part in (card["title"], card["company"], card["location"], card["salary"])
                if part
            )
            jobs.append(
                Job(
                    portal=self.name,
                    external_id=card["slug"],
                    title=card["title"],
                    company=card["company"],
                    url=f"https://www.kitalulus.com{card['href']}",
                    location=card["location"],
                    salary=card["salary"],
                    description=description,
                    raw={"slug": card["slug"]},
                )
            )
        return jobs

    def detail(self, ctx: Ctx, job: Job) -> Job | None:
        slug = str((job.raw or {}).get("slug") or job.external_id or "")
        if not slug:
            return None
        variables = json.dumps({"slug": slug}, separators=(",", ":"))
        extensions = json.dumps(
            {
                "clientLibrary": {"name": "@apollo/client", "version": "4.1.6"},
                "persistedQuery": {"version": 1, "sha256Hash": DETAIL_HASH},
            },
            separators=(",", ":"),
        )
        url = f"{GQL}?operationName=VacancyBySlug&variables={quote(variables)}&extensions={quote(extensions)}"
        try:
            response = ctx.client.get(
                url,
                headers={
                    "apollo-require-preflight": "true",
                    "x-apollo-operation-name": "VacancyBySlug",
                    "origin": "https://www.kitalulus.com",
                    "referer": "https://www.kitalulus.com/",
                },
            )
            response.raise_for_status()
            vacancy = ((response.json() or {}).get("data") or {}).get("vacancyBySlug") or {}
        except Exception:  # noqa: BLE001 - search result stays usable
            return None
        description = plain(vacancy.get("description") or vacancy.get("formattedDescription") or "")
        if description:
            job.description = (job.description + " " + description)[:12000].strip()
        low = int(vacancy.get("salaryLowerBound") or 0)
        high = int(vacancy.get("salaryUpperBound") or 0)
        if low or high:
            parts = [f"{value // 1_000_000}" for value in (low, high) if value]
            job.salary = "Rp " + "-".join(parts) + " jt"
        company = vacancy.get("company") or {}
        if company.get("name"):
            job.company = company["name"]
        industry = (company.get("companyIndustry") or {}).get("name") or ""
        job.industry = industry
        city = (vacancy.get("city") or {}).get("name") or ""
        if city and not job.location:
            job.location = city
        job.employment = vacancy.get("typeStr") or job.employment
        return job

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        return self.browser_apply(ctx, job, mode, letter)
