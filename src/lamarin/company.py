"""Company facts: size, industry, and whether you applied to them before.

Sources are the fields the boards already send. Nothing is fetched from elsewhere,
so this stays fast and works offline. Unknown is empty, not invented.
"""

from __future__ import annotations

from .models import Job


def from_raw(job: Job) -> tuple[str, str]:
    raw = job.raw or {}
    size = str(raw.get("company_size") or raw.get("employee_count") or "").strip()
    industry = str(raw.get("industry") or "").strip()
    if isinstance(raw.get("industries"), list):
        names = [
            item.get("name", "") if isinstance(item, dict) else str(item)
            for item in raw["industries"]
        ]
        industry = industry or ", ".join(name for name in names if name)
    company = raw.get("company")
    if isinstance(company, dict):
        size = size or str(company.get("employee_count") or "").strip()
        sector = company.get("sector") or company.get("industry")
        if isinstance(sector, dict):
            sector = sector.get("name")
        industry = industry or str(sector or "")
        insight = company.get("insight") or {}
        if isinstance(insight, dict):
            industry = industry or str(insight.get("industry") or "")
    return size, industry


def enrich(job: Job, store) -> Job:
    size, industry = from_raw(job)
    if job.company_size:
        size = job.company_size
    if job.industry:
        industry = job.industry
    info = store.company_info(job.company)
    if not size:
        size = info.get("size") or ""
    if not industry:
        industry = info.get("industry") or ""
    job.company_size = size
    job.industry = industry
    if job.company:
        store.save_company(job.company, size, industry)
    applied = int(info.get("applied_before") or 0)
    if applied and not any(note.startswith("applied before") for note in job.notes):
        job.notes.append(f"applied before: {applied} time(s)")
    return job
