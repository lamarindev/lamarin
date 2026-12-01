"""Glints.

Halaman explore merender 30 lowongan di __NEXT_DATA__, itu jalur cepatnya.
Halaman dua dan seterusnya diambil dari GraphQL internal, dan GraphQL-nya menolak
client luar (403 Cloudflare), jadi permintaan tambahan harus jalan dari dalam tab
yang sudah membuka glints.com.
"""

from __future__ import annotations

import json
import re

from ..models import Application, Job, plain
from .base import Ctx, Portal

EXPLORE = "https://glints.com/id/opportunities/jobs/explore"
GRAPHQL = "/api/v2-alc/graphql?op=searchJobsV3"

QUERY = """query searchJobsV3($data: JobSearchConditionInput!) {
  searchJobsV3(data: $data) {
    hasMore
    jobsInPage {
      id
      title
      status
      createdAt
      type
      workArrangementOption
      educationLevel
      isApplied
      shouldShowSalary
      minYearsOfExperience
      maxYearsOfExperience
      company { id name brandName status isVIP industry { id name } }
      location { id name formattedName administrativeLevelName }
      city { id name }
      country { code name }
    }
  }
}"""

NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S
)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


class Glints(Portal):
    name = "glints"
    label = "Glints"
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        jobs: list[Job] = []
        try:
            response = ctx.client.get(EXPLORE, params={"keyword": query, "country": "ID"})
            if response.status_code == 200:
                jobs = [self._to_job(item) for item in self._page_one(response.text)]
            else:
                # Cloudflare mulai menolak httpx setelah beberapa request
                ctx.note(f"glints http {response.status_code}, ambil lewat browser")
        except Exception as exc:  # noqa: BLE001 - jaringan bisa putus
            ctx.note(f"glints http gagal ({type(exc).__name__}), ambil lewat browser")

        seen = {job.external_id for job in jobs}
        page = 2 if jobs else 1
        while len(jobs) < limit and page <= 6:
            extra = self._graphql_page(ctx, query, page)
            if not extra:
                break
            fresh = [self._to_job(item) for item in extra if item.get("id") not in seen]
            if not fresh:
                break
            seen.update(job.external_id for job in fresh)
            jobs.extend(fresh)
            page += 1
        return jobs[:limit]

    @staticmethod
    def _page_one(html: str) -> list[dict]:
        match = NEXT_DATA_RE.search(html)
        if not match:
            return []
        data = json.loads(match.group(1))
        initial = (data.get("props") or {}).get("pageProps", {}).get("initialJobs") or {}
        return initial.get("jobsInPage") or []

    def _graphql_page(self, ctx: Ctx, query: str, page: int) -> list[dict]:
        chrome = self.ensure_chrome(ctx)
        tab = chrome.page()
        if "glints.com" not in (tab.url or ""):
            tab.goto(f"{EXPLORE}?keyword={query}&country=ID", wait_until="domcontentloaded")
            ctx.human.after_nav()
        script = """
        async ([path, payload]) => {
          const r = await fetch(path, {
            method: 'POST',
            headers: {'content-type': 'application/json', 'accept': 'application/json'},
            body: JSON.stringify(payload)
          });
          if (r.status !== 200) return {status: r.status, jobs: []};
          const d = await r.json();
          const node = (d.data || {}).searchJobsV3 || {};
          return {status: 200, jobs: node.jobsInPage || [], hasMore: node.hasMore};
        }
        """
        payload = {
            "operationName": "searchJobsV3",
            "variables": {
                "data": {
                    "SearchTerm": query,
                    "CountryCode": "ID",
                    "includeExternalJobs": True,
                    "pageSize": 30,
                    "page": page,
                }
            },
            "query": QUERY,
        }
        try:
            result = tab.evaluate(script, [GRAPHQL, payload])
        except Exception:  # noqa: BLE001 - tab bisa tertutup atau CSP berubah
            return []
        ctx.human.pause(1.0, 2.2)
        return result.get("jobs") or []

    def _to_job(self, item: dict) -> Job:
        company = item.get("company") or {}
        location = item.get("location") or {}
        city = item.get("city") or {}
        arrangement = (item.get("workArrangementOption") or "").upper()
        salary = ""
        pay = item.get("salaries")
        if isinstance(pay, dict) and pay.get("maxAmount"):
            salary = f"Rp {int(pay['minAmount'] or 0) // 1_000_000}-{int(pay['maxAmount']) // 1_000_000} jt"
        job_id = str(item.get("id") or "")
        title = item.get("title") or ""
        url = f"https://glints.com/id/opportunities/jobs/{slugify(title)}/{job_id}"
        skills = item.get("skills") or []
        return Job(
            portal=self.name,
            external_id=job_id,
            title=title,
            company=company.get("name") or company.get("brandName") or "",
            url=url,
            location=location.get("formattedName") or city.get("name") or "",
            remote=arrangement == "REMOTE",
            salary=salary,
            employment=(item.get("type") or "").replace("_", " ").title(),
            posted_at=(item.get("createdAt") or "")[:10],
            description=plain(
                " ".join(
                    [
                        title,
                        company.get("industry", {}).get("name") if company.get("industry") else "",
                        f"work arrangement: {arrangement}",
                    ]
                )
            ),
            skills=[s if isinstance(s, str) else s.get("name", "") for s in skills],
            raw={
                k: item.get(k)
                for k in ("id", "status", "minYearsOfExperience", "maxYearsOfExperience")
            },
        )

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        return self.browser_apply(ctx, job, mode, letter)
