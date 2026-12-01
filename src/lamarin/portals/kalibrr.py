"""Kalibrr pakai API JSON publik di halaman job board. Paling gampang dari lima
portal, dan satu-satunya yang kasih tanggal tutup lowongan."""

from __future__ import annotations

from ..models import Application, Job, plain
from .base import Ctx, Portal

API = "https://www.kalibrr.com/kjs/job_board/search"


class Kalibrr(Portal):
    name = "kalibrr"
    label = "Kalibrr"
    needs_login = True
    allows_auto = True
    mode_hint = "auto"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        found: list[Job] = []
        offset = 0
        while len(found) < limit:
            batch = min(50, limit - len(found))
            response = ctx.client.get(
                API,
                params={"limit": batch, "offset": offset, "text": query},
                headers={"accept": "application/json"},
            )
            response.raise_for_status()
            data = response.json()
            items = data.get("jobs") or []
            if not items:
                break
            found.extend(self._to_job(item) for item in items)
            offset += len(items)
            if offset >= int(data.get("count") or 0):
                break
            ctx.human.pause(0.7, 1.8)
        return found[:limit]

    def _to_job(self, item: dict) -> Job:
        company = item.get("company") or {}
        code = company.get("code") or item.get("company_code") or ""
        job_id = str(item.get("id") or "")
        slug = item.get("slug") or ""
        if code:
            url = f"https://www.kalibrr.com/c/{code}/jobs/{job_id}/{slug}"
        else:
            url = f"https://www.kalibrr.com/jobs/{job_id}"
        city = ((item.get("google_location") or {}).get("address_components") or {}).get(
            "city"
        ) or ""
        description = " ".join(
            part for part in (item.get("description"), item.get("qualifications")) if part
        )
        return Job(
            portal=self.name,
            external_id=job_id,
            title=item.get("name") or "",
            company=item.get("company_name") or company.get("name") or "",
            url=url,
            location=city,
            remote=bool(item.get("is_work_from_home")),
            salary=self._salary(item),
            employment=item.get("tenure") or "",
            posted_at=(item.get("activation_date") or "")[:10],
            closes_at=(item.get("application_end_date") or "")[:10],
            description=plain(description)[:6000],
            skills=[s for s in (item.get("job_sds_skills") or []) if isinstance(s, str)],
            raw={k: v for k, v in item.items() if k in ("id", "slug", "count", "response_rate")},
        )

    @staticmethod
    def _salary(item: dict) -> str:
        if not item.get("salary_shown"):
            return ""
        low = item.get("base_salary") or item.get("minimum_salary")
        high = item.get("maximum_salary")
        if not low and not high:
            return ""
        parts = [str(int(v) // 1_000_000) for v in (low, high) if v]
        return "Rp " + "-".join(parts) + " jt" if parts else ""

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        return self.browser_apply(ctx, job, self.resolve_mode(mode), letter)
