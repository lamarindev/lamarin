"""Tech in Asia jobs.

The search page queries Algolia from the browser with a public search key. Using
the same public index from httpx returns clean JSON with salary, company size and
the full description, so no page render is needed.
"""

from __future__ import annotations

from ..models import Application, Job, plain
from .base import Ctx, Portal

ALGOLIA = "https://219wx3mpv4-dsn.algolia.net/1/indexes/*/queries"
APP_ID = "219WX3MPV4"
# public client search key served in the site's own JavaScript bundle
SEARCH_KEY = "b528008a75dc1c4402bfe0d8db8b3f8e"
INDEX = "job_postings"
HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "origin": "https://www.techinasia.com",
    "referer": "https://www.techinasia.com/jobs/search",
    "x-algolia-application-id": APP_ID,
    "x-algolia-api-key": SEARCH_KEY,
}


class Techinasia(Portal):
    name = "techinasia"
    label = "Tech in Asia"
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        found: list[Job] = []
        page = 0
        while len(found) < limit and page < 8:
            response = ctx.client.post(
                ALGOLIA,
                headers=HEADERS,
                json={
                    "requests": [
                        {
                            "indexName": INDEX,
                            "params": f"query={query}&hitsPerPage={min(20, limit - len(found))}&page={page}",
                        }
                    ]
                },
            )
            response.raise_for_status()
            results = (response.json() or {}).get("results") or []
            hits = results[0].get("hits") if results else []
            if not hits:
                break
            found.extend(self._to_job(hit) for hit in hits)
            page += 1
            if page >= int(results[0].get("nbPages") or 1):
                break
            ctx.human.pause(0.5, 1.2)
        return found[:limit]

    def _to_job(self, hit: dict) -> Job:
        job_id = str(hit.get("id") or hit.get("objectID") or "")
        company = hit.get("company") or {}
        city = hit.get("city") or {}
        salary_min = hit.get("salary_min") or 0
        salary_max = hit.get("salary_max") or 0
        salary = ""
        if salary_min or salary_max:
            low = str(int(salary_min) // 1_000_000) if salary_min else "0"
            high = str(int(salary_max) // 1_000_000) if salary_max else low
            salary = f"Rp {low}-{high} jt"
        job_type = hit.get("job_type") or {}
        arrangement = str(hit.get("work_arrangement") or "").lower()
        skills = []
        for item in hit.get("job_skills") or []:
            if isinstance(item, dict):
                skills.append(str(item.get("name") or ""))
            else:
                skills.append(str(item))
        industries = [
            item.get("name", "") if isinstance(item, dict) else str(item)
            for item in (hit.get("industries") or [])
        ]
        return Job(
            portal=self.name,
            external_id=job_id,
            title=hit.get("title") or "",
            company=company.get("name") or "",
            url=f"https://www.techinasia.com/jobs/{job_id}",
            location=city.get("name") or "",
            remote=bool(hit.get("is_remote")) or arrangement in ("remote", "hybrid"),
            salary=salary,
            employment=str(job_type.get("name") or "") if isinstance(job_type, dict) else "",
            posted_at=str(hit.get("published_at") or "")[:10],
            closes_at=str(hit.get("expires_at") or "")[:10],
            description=plain(hit.get("description") or "")[:8000],
            skills=[skill for skill in skills if skill],
            company_size=str(company.get("employee_count") or ""),
            industry=", ".join(name for name in industries if name),
            raw={
                "company_size": company.get("employee_count") or "",
                "employee_count": company.get("employee_count") or "",
                "industries": hit.get("industries") or [],
                "industry": ", ".join(name for name in industries if name),
                "external_link": hit.get("external_link") or "",
            },
        )

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        return self.browser_apply(ctx, job, mode, letter)
