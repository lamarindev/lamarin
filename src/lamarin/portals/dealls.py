"""Dealls (formerly SejutaCita).

The site renders client-side, but the API is open: api.sejutacita.id/v1/explore-job/job.
That is the endpoint dealls.com calls when the job list is rendered.
"""

from __future__ import annotations

from ..models import Application, Job
from .base import Ctx, Portal

API = "https://api.sejutacita.id/v1/explore-job/job"
HEADERS = {
    "accept": "application/json",
    "origin": "https://dealls.com",
    "referer": "https://dealls.com/",
}

TYPE_LABEL = {
    "fullTime": "Full time",
    "partTime": "Part time",
    "internship": "Internship",
    "contract": "Contract",
    "freelance": "Freelance",
}


class Dealls(Portal):
    name = "dealls"
    label = "Dealls"
    needs_login = True
    allows_auto = False
    mode_hint = "manual"
    # Dealls job pages are app-first: /loker/<slug> redirects to a host that answers 403
    gone_markers = ("forbidden", "page not found", "tidak ditemukan")

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        found: list[Job] = []
        page = 1
        while len(found) < limit and page <= 10:
            response = ctx.client.get(
                API,
                params={
                    "page": page,
                    "sortParam": "mostRelevant",
                    "sortBy": "asc",
                    "search": query,
                    "boostTheBoostedJob": "true",
                    "published": "true",
                    "limit": min(18, limit - len(found)),
                    "status": "active",
                },
                headers=HEADERS,
            )
            response.raise_for_status()
            data = (response.json() or {}).get("data") or {}
            docs = data.get("docs") or []
            if not docs:
                break
            found.extend(self._to_job(doc) for doc in docs)
            total_pages = int(data.get("totalPages") or 1)
            if page >= total_pages:
                break
            page += 1
            ctx.human.pause(0.8, 2.0)
        return found[:limit]

    def _to_job(self, doc: dict) -> Job:
        company = doc.get("company") or {}
        city = (doc.get("city") or {}).get("name") or ""
        manila = doc.get("salaryRange") or {}
        salary = ""
        if manila.get("start"):
            salary = f"Rp {int(manila['start']) // 1_000_000}-{int(manila.get('end') or 0) // 1_000_000} jt"
        workplace = (doc.get("workplaceType") or "").lower()
        types = doc.get("employmentTypes") or []
        job_id = str(doc.get("id") or "")
        slug = doc.get("slug") or ""
        skills = [s.get("name", "") for s in (doc.get("skills") or []) if isinstance(s, dict)]
        return Job(
            portal=self.name,
            external_id=job_id,
            title=doc.get("role") or "",
            company=company.get("name") or company.get("companyName") or doc.get("companyId") or "",
            url=f"https://dealls.com/loker/{slug}",
            location=city,
            remote="remote" in workplace,
            salary=salary,
            employment=(TYPE_LABEL.get(types[0]) or types[0] or "") if types else "",
            posted_at=(doc.get("publishedAt") or doc.get("createdAt") or "")[:10],
            description=" ".join(
                [
                    doc.get("role") or "",
                    city,
                    workplace,
                    " ".join(skills),
                ]
            ),
            skills=skills,
            industry=str(company.get("sector") or ""),
            company_size=str((company.get("insight") or {}).get("employeeCount") or ""),
            raw={
                "id": job_id,
                "slug": slug,
                "eligibleToApply": doc.get("eligibleToApply"),
                "externalPlatformApplyUrl": doc.get("externalPlatformApplyUrl"),
                "industry": company.get("sector") or "",
                "company_size": (company.get("insight") or {}).get("employeeCount") or "",
            },
        )

    def detail(self, ctx: Ctx, job: Job) -> Job | None:
        """The list endpoint carries no description. Read it from the page in a real tab.

        dealls.com answers 403 to plain HTTP and to a fresh headless profile, so the
        open session is the only honest path. When it is blocked the job keeps its
        short text instead of pretending.
        """
        slug = str((job.raw or {}).get("slug") or job.url.rstrip("/").rsplit("/", 1)[-1])
        if not slug:
            return None
        try:
            chrome = self.ensure_chrome(ctx)
            page = chrome.page()
            page.goto(
                f"https://dealls.com/loker/{slug}", wait_until="domcontentloaded", timeout=45000
            )
            ctx.human.pause(1.2, 2.4)
            text = " ".join((page.inner_text("body") or "").split())
            if len(text) < 200 or "attention required" in text.lower()[:400]:
                return None
        except Exception:  # noqa: BLE001 - blocked or slow page
            return None
        # cut the navigation chrome: the description starts around the role title
        job.description = (job.description + " " + text)[:12000].strip()
        return job

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        return self.browser_apply(ctx, job, mode, letter)
