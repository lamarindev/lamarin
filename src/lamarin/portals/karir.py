"""Karir.com.

Search is a JSON endpoint on gateway2-beta.karir.com. The detail endpoint carries
the responsibilities and requirements, which the list result does not.
"""

from __future__ import annotations

from ..models import Application, Job, plain
from .base import Ctx, Portal

SEARCH = "https://gateway2-beta.karir.com/v2/search/opportunities"
DETAIL = "https://gateway2-beta.karir.com/v1/opportunity/detail"
HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "origin": "https://karir.com",
    "referer": "https://karir.com/",
}


class Karir(Portal):
    name = "karir"
    label = "Karir.com"
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        found: list[Job] = []
        offset = 0
        while len(found) < limit and offset < 200:
            response = ctx.client.post(
                SEARCH,
                headers=HEADERS,
                json={
                    "keyword": query,
                    "location_ids": [],
                    "company_ids": [],
                    "industry_ids": [],
                    "job_function_ids": [],
                    "degree_ids": [],
                    "locale": "id",
                    "limit": min(20, limit - len(found)),
                    "offset": offset,
                    "level": "",
                    "min_employee": 0,
                    "max_employee": 50,
                    "is_opportunity": True,
                    "sort_order": "",
                    "is_recomendation": False,
                    "is_preference": False,
                    "is_choice_opportunity": False,
                    "is_subscribe": False,
                    "workplace": None,
                },
            )
            response.raise_for_status()
            data = (response.json() or {}).get("data") or {}
            items = data.get("opportunities") or []
            if not items:
                break
            found.extend(self._to_job(item) for item in items)
            total = int(data.get("total_opportunities") or 0)
            offset += len(items)
            if offset >= total:
                break
            ctx.human.pause(0.6, 1.6)
        return found[:limit]

    def _to_job(self, item: dict) -> Job:
        job_id = str(item.get("id") or "")
        salary = ""
        low = item.get("salary_lower")
        high = item.get("salary_upper")
        if low or high:
            parts = [f"{int(value) // 1_000_000}" for value in (low, high) if value]
            salary = "Rp " + "-".join(parts) + " jt"
        elif item.get("salary_info") and item["salary_info"] != "LABEL_COMPETITIVE_SALARY":
            salary = str(item["salary_info"]).replace("LABEL_", "").title()
        description = " ".join(
            part
            for part in (
                item.get("job_position") or "",
                plain(item.get("description") or ""),
            )
            if part
        )
        return Job(
            portal=self.name,
            external_id=job_id,
            title=item.get("job_position") or "",
            company=item.get("company_name") or "",
            url=f"https://karir.com/opportunities/{job_id}",
            location=plain(item.get("description") or "").split("•")[0].strip(),
            remote="remote" in str(item.get("description") or "").lower(),
            salary=salary,
            employment="",
            posted_at=(item.get("posted_at") or "")[:10],
            description=description,
            raw={"id": job_id, "company_id": item.get("company_id")},
        )

    def detail(self, ctx: Ctx, job: Job) -> Job | None:
        try:
            response = ctx.client.post(
                DETAIL,
                headers=HEADERS,
                json={"opportunity_id": int(job.external_id), "language": "id"},
            )
            response.raise_for_status()
            data = (response.json() or {}).get("data") or {}
        except Exception:  # noqa: BLE001 - list data is still usable
            return None
        parts = [
            plain(data.get("responsibilities") or ""),
            plain(data.get("requirements") or ""),
            plain(data.get("description") or ""),
        ]
        extra = " ".join(part for part in parts if part).strip()
        if extra:
            job.description = (job.description + " " + extra)[:12000].strip()
        salary = data.get("salary_info") or ""
        if salary and not job.salary:
            job.salary = str(salary).replace("LABEL_", "").title()
        return job

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        return self.browser_apply(ctx, job, mode, letter)
