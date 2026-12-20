"""Company ATS: Greenhouse, Lever, Ashby, Workday.

This is the side where automation makes the most sense. The forms belong to the
company, most need no account, and there is no behavioural scoring
like job portals. Because of that, auto mode is allowed here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from ..models import Application, Job, plain
from .base import Ctx, Portal

GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
LEVER = "https://api.lever.co/v0/postings/{token}?mode=json"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true"
WORKDAY = "https://{host}/wday/cxs/{tenant}/{site}/jobs"

SUPPORTED = ("greenhouse", "lever", "ashby", "workday")

URL_RULES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"job-boards\.greenhouse\.io/([\w-]+)"), "greenhouse"),
    (re.compile(r"boards\.greenhouse\.io/([\w-]+)"), "greenhouse"),
    (re.compile(r"jobs\.lever\.co/([\w-]+)"), "lever"),
    (re.compile(r"jobs\.ashbyhq\.com/([\w-]+)"), "ashby"),
    (re.compile(r"careers-([\w-]+)\.icims\.com"), "icims"),
)

WORKDAY_RE = re.compile(
    r"([\w-]+)\.wd(\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)", re.I
)


@dataclass(frozen=True)
class Board:
    kind: str
    token: str

    def __str__(self) -> str:
        return f"{self.kind}:{self.token}"


def detect(url: str) -> Board | None:
    """Recognise the board from a job URL or a company career URL."""
    workday = WORKDAY_RE.search(url or "")
    if workday:
        tenant, shard, site = workday.group(1), workday.group(2), workday.group(3)
        host = f"{tenant}.wd{shard}.myworkdayjobs.com"
        return Board("workday", f"{host}/{tenant}/{site}")
    for pattern, kind in URL_RULES:
        match = pattern.search(url or "")
        if match:
            return Board(kind, match.group(1))
    return None


def parse_board(spec: str) -> Board:
    """`greenhouse:gitlab` or a full URL."""
    text = (spec or "").strip()
    if not text:
        raise ValueError("empty board")
    if "://" in text or text.startswith("www."):
        board = detect(text)
        if board is None:
            raise ValueError(f"unknown URL: {text}")
        if board.kind not in SUPPORTED:
            raise ValueError(f"{board.kind} is not supported. Supported: {', '.join(SUPPORTED)}")
        return board
    kind, _, token = text.partition(":")
    kind = kind.strip().lower()
    token = token.strip()
    if not token or not kind:
        raise ValueError("format: kind:token, for example greenhouse:gitlab")
    if kind not in SUPPORTED:
        raise ValueError(f"{kind} is not supported. Supported: {', '.join(SUPPORTED)}")
    if kind == "workday":
        parts = token.split("/")
        if len(parts) != 3:
            raise ValueError(
                "workday needs host/tenant/site, for example salesforce.wd12.myworkdayjobs.com/salesforce/External_Career_Site"
            )
    return Board(kind, token)


def matches(query: str, *texts: str) -> bool:
    if not query:
        return True
    needle = query.lower()
    return any(needle in (text or "").lower() for text in texts)


def _company(token: str) -> str:
    return token.replace("-", " ").replace("_", " ").title()


def _date(value: object) -> str:
    """Lever sends epoch milliseconds, Greenhouse sends ISO."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, UTC).date().isoformat()
    return str(value or "")[:10]


def job_from_greenhouse(board: Board, item: dict) -> Job:
    location = (item.get("location") or {}).get("name") or ""
    departments = ", ".join(d.get("name", "") for d in (item.get("departments") or []))
    return Job(
        portal="ats",
        external_id=f"{board.token}:{item.get('id')}",
        title=item.get("title") or "",
        company=item.get("company_name") or _company(board.token),
        url=item.get("absolute_url") or "",
        location=location,
        remote="remote" in location.lower(),
        posted_at=_date(item.get("updated_at")),
        description=(plain(item.get("content") or "") + " " + departments)[:6000],
        raw={"kind": "greenhouse", "token": board.token, "department": departments},
    )


def job_from_lever(board: Board, item: dict) -> Job:
    categories = item.get("categories") or {}
    return Job(
        portal="ats",
        external_id=f"{board.token}:{item.get('id')}",
        title=item.get("text") or "",
        company=_company(board.token),
        url=item.get("hostedUrl") or "",
        location=categories.get("location") or "",
        remote=(item.get("workplaceType") or "").lower() == "remote",
        employment=categories.get("commitment") or "",
        posted_at=_date(item.get("createdAt")),
        description=plain(item.get("descriptionPlain") or item.get("description") or "")[:6000],
        raw={
            "kind": "lever",
            "token": board.token,
            "apply_url": item.get("applyUrl") or "",
            "team": categories.get("team") or "",
        },
    )


def job_from_ashby(board: Board, item: dict) -> Job:
    return Job(
        portal="ats",
        external_id=f"{board.token}:{item.get('id')}",
        title=item.get("title") or "",
        company=_company(board.token),
        url=item.get("jobUrl") or "",
        location=item.get("location") or "",
        remote=bool(item.get("isRemote")),
        employment=item.get("employmentType") or "",
        description=plain(item.get("descriptionPlain") or "")[:6000],
        raw={
            "kind": "ashby",
            "token": board.token,
            "apply_url": item.get("applyUrl") or "",
            "department": item.get("department") or "",
        },
    )


def job_from_workday(board: Board, item: dict) -> Job:
    host, tenant, site = board.token.split("/")
    path = item.get("externalPath") or ""
    bullet = item.get("bulletFields") or []
    return Job(
        portal="ats",
        external_id=f"{board.token}:{path}",
        title=item.get("title") or "",
        company=_company(tenant),
        url=f"https://{host}/en-US/{site}{path}",
        location=item.get("locationsText") or "",
        posted_at=item.get("postedOn") or "",
        description=" ".join(str(value) for value in bullet),
        raw={
            "kind": "workday",
            "token": board.token,
            "req": bullet[0] if bullet else "",
        },
    )


class Ats(Portal):
    name = "ats"
    label = "Company ATS"
    needs_login = False
    allows_auto = True
    mode_hint = "assisted"

    def boards(self, ctx: Ctx) -> list[Board]:
        out = []
        specs = list(ctx.cfg.ats.boards) + list(getattr(ctx.cfg.ats, "watch", []) or [])
        seen: set[str] = set()
        for spec in specs:
            try:
                board = parse_board(spec)
            except ValueError as exc:
                ctx.note(f"board skipped: {exc}")
                continue
            key = f"{board.kind}:{board.token}"
            if key in seen:
                continue
            seen.add(key)
            out.append(board)
        return out

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        jobs: list[Job] = []
        boards = self.boards(ctx)
        if not boards:
            ctx.note("no ATS board yet. Add one first: lamarin ats add greenhouse:gitlab")
            return jobs
        for board in boards:
            before = len(jobs)
            try:
                jobs.extend(self._search_board(ctx, board, query, limit))
            except Exception as exc:  # noqa: BLE001 - one failing board is no reason to stop
                ctx.note(f"ats {board} failed: {type(exc).__name__} {exc}")
            ctx.note(f"ats {board}: {len(jobs) - before} jobs")
            ctx.human.pause(0.7, 1.8)
        return jobs

    def _search_board(self, ctx: Ctx, board: Board, query: str, limit: int) -> list[Job]:
        if board.kind == "greenhouse":
            response = ctx.client.get(GREENHOUSE.format(token=board.token))
            response.raise_for_status()
            items = response.json().get("jobs") or []
            picked = [
                item
                for item in items
                if matches(query, item.get("title", ""), plain(item.get("content") or ""))
            ]
            return [job_from_greenhouse(board, item) for item in picked[:limit]]

        if board.kind == "lever":
            response = ctx.client.get(LEVER.format(token=board.token))
            response.raise_for_status()
            items = response.json() or []
            picked = [
                item
                for item in items
                if matches(query, item.get("text", ""), item.get("descriptionPlain") or "")
            ]
            return [job_from_lever(board, item) for item in picked[:limit]]

        if board.kind == "ashby":
            response = ctx.client.get(ASHBY.format(token=board.token))
            response.raise_for_status()
            items = response.json().get("jobs") or []
            picked = [
                item
                for item in items
                if matches(query, item.get("title", ""), item.get("descriptionPlain") or "")
            ]
            return [job_from_ashby(board, item) for item in picked[:limit]]

        if board.kind == "workday":
            host, tenant, site = board.token.split("/")
            response = ctx.client.post(
                WORKDAY.format(host=host, tenant=tenant, site=site),
                json={
                    "appliedFacets": {},
                    "limit": min(20, max(limit, 5)),
                    "offset": 0,
                    "searchText": query,
                },
                headers={"accept": "application/json", "content-type": "application/json"},
            )
            response.raise_for_status()
            items = response.json().get("jobPostings") or []
            return [job_from_workday(board, item) for item in items[:limit]]

        ctx.note(f"ats {board.kind}: not supported")
        return []

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        kind = (job.raw or {}).get("kind") or ""
        chosen = self.resolve_mode(mode)
        if kind == "workday" and chosen == "auto":
            chosen = "assisted"
            ctx.note("workday: a candidate account is required, so stop before submit")
        return self.browser_apply(ctx, job, chosen, letter)
