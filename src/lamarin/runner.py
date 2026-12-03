"""Orchestration of one work round: search, score, write the letter, apply, record.

Every safety limit is checked here and not in the portal, so a portal cannot get
past the quota or the quiet hours.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import paths
from .config import Config
from .human import Human, Rate, in_quiet_hours
from .models import OPEN_STATUSES, Application, Job
from .portals import PORTALS, Ctx
from .portals.base import http_client
from .score import rank
from .store import Store
from .tailor import save_letter, write_letter

DEFAULT_PORTALS = ("kalibrr", "glints", "dealls", "ats")

# Gap between applications. Not a round number, so it does not become a pattern.
APPLY_GAP = (18.0, 65.0)


@dataclass
class Runner:
    cfg: Config
    store: Store
    quiet: bool = True
    again: bool = False
    keep_open: bool = False
    human: Human = field(init=False)
    ctx: Ctx = field(init=False)
    rate: Rate = field(init=False)

    def __post_init__(self) -> None:
        self.human = Human(
            min_delay=self.cfg.pacing.min_delay,
            max_delay=self.cfg.pacing.max_delay,
            typing_speed=self.cfg.pacing.typing_speed,
            seed=self.cfg.pacing.seed or None,
        )
        self.ctx = Ctx(cfg=self.cfg, store=self.store, human=self.human, client=http_client())
        self.rate = Rate(paths.RATE_FILE, self.cfg.apply.hourly_cap, self.cfg.apply.daily_cap)

    def close(self) -> None:
        self.ctx.client.close()
        if self.ctx.chrome is not None and not self.keep_open:
            self.ctx.chrome.close()
        self.store.close()

    def __enter__(self) -> Runner:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # search
    def portals_for(self, names: str | list[str] | None) -> list:
        if not names:
            names = self.cfg.apply.portals_enabled or list(DEFAULT_PORTALS)
        if isinstance(names, str):
            names = [part for part in names.replace(" ", "").split(",") if part]
        out = []
        for name in names:
            key = name.strip().lower()
            if key in PORTALS:
                out.append(PORTALS[key])
            else:
                self.ctx.note(f"portal skipped: {key}")
        return out

    def search(
        self,
        query: str,
        names: str | list[str] | None = None,
        limit: int = 20,
        min_score: int = 0,
    ) -> list[Job]:
        collected: list[Job] = []
        for portal in self.portals_for(names):
            self.ctx.note(f"{portal.label}: searching '{query}'")
            started = time.monotonic()
            try:
                jobs = portal.search(self.ctx, query, limit)
            except Exception as exc:  # noqa: BLE001 - one portal failing is not a reason to stop
                self.ctx.note(f"{portal.label} failed: {type(exc).__name__} {exc}")
                continue
            scored = rank(jobs, self.cfg.profile, self.cfg.apply)
            for job in scored:
                self.store.upsert(job)
                self.store.score(job)
            self.ctx.note(f"{portal.label}: {len(scored)} jobs, {int(time.monotonic() - started)}s")
            collected.extend(job for job in scored if job.score >= min_score)
            # each portal is a different host, so a long pause only slows things down
            self.human.pause(0.8, 2.2)
        deduped = {job.id: job for job in collected}
        result = self.unique(sorted(deduped.values(), key=lambda job: job.score, reverse=True))
        self.store.event("search", f"{query}: {len(result)} jobs")
        return result

    def unique(self, jobs: list[Job]) -> list[Job]:
        """Drop the same job coming from different portals.

        Different portals sell the same job, so an identical title, company and city
        count as one. The one with the highest score is kept.
        """
        seen: dict[tuple[str, str, str], Job] = {}
        dropped = 0
        for job in jobs:
            if job.closed():
                dropped += 1
                continue
            key = (
                " ".join(job.title.lower().split()),
                " ".join(job.company.lower().split()),
                " ".join(job.location.lower().split()),
            )
            if key in seen:
                dropped += 1
                continue
            seen[key] = job
        if dropped:
            self.ctx.note(f"{dropped} jobs skipped: duplicate or already closed")
        return list(seen.values())

    # applications
    def apply(
        self,
        jobs: list[Job],
        mode: str | None = None,
        min_score: int | None = None,
        gap: bool = True,
    ) -> list[Application]:
        if self.quiet and in_quiet_hours(self.cfg.apply.quiet_hours):
            raise RuntimeError(
                f"quiet hours are active ({self.cfg.apply.quiet_hours}). "
                "Use --force if you really want to run."
            )
        threshold = self.cfg.apply.min_score if min_score is None else min_score
        results: list[Application] = []
        for job in jobs:
            if job.score < threshold:
                self.ctx.note(f"skip {job.title[:40]} (score {job.score} < {threshold})")
                continue
            if job.closed():
                self.ctx.note(f"skip {job.title[:40]} (closed {job.closes_at})")
                self.store.mark(job.id, "closed", f"closed {job.closes_at}")
                continue
            if not self.again:
                existing = self.store.application(job.id)
                if existing and existing.status not in ("skipped", "closed", "failed"):
                    self.ctx.note(
                        f"skip {job.title[:40]} (already {existing.status}, use --again to repeat)"
                    )
                    continue
                twin = self.store.applied_elsewhere(job)
                if twin is not None:
                    other_app, other_job = twin
                    self.ctx.note(
                        f"skip {job.title[:40]} (same posting applied to on {other_app.portal}:"
                        f" {other_job.id[:8]})"
                    )
                    continue
            portal = PORTALS.get(job.portal)
            if portal is None:
                continue
            chosen = mode or self.cfg.portal_mode.get(job.portal, self.cfg.apply.default_mode)
            chosen = portal.resolve_mode(chosen)
            if chosen == "auto" and self.cfg.apply.never_submit:
                self.ctx.note("never_submit is on: auto downgraded to assisted")
                chosen = "assisted"
            if chosen == "auto" and not self.cfg.apply.auto_ack:
                self.ctx.note("auto needs apply.auto_ack = true, downgraded to assisted")
                chosen = "assisted"
            allowed, reason = self.rate.allow(job.portal)
            if not allowed:
                self.ctx.note(reason)
                continue
            if self.store.counts_today() >= self.cfg.apply.daily_cap:
                self.ctx.note(f"daily quota of {self.cfg.apply.daily_cap} reached")
                break
            if chosen != "manual" and self.human.chance(self.cfg.apply.skip_probability):
                self.ctx.note(f"skip {job.title[:40]} (random pause)")
                continue

            letter, source = write_letter(job, self.cfg)
            path = save_letter(job, letter)
            self.ctx.note(
                f"apply {job.title[:40]} @ {job.company[:24]} [{chosen}, letter {source}]"
            )
            try:
                app = portal.apply(self.ctx, job, chosen, letter)
            except Exception as exc:  # noqa: BLE001 - recorded as failed, keep going
                app = Application(
                    job_id=job.id,
                    portal=job.portal,
                    mode=chosen,
                    status="failed",
                    letter=letter,
                    note=f"{type(exc).__name__}: {exc}"[:400],
                )
            app.letter = letter
            app.note = app.note or str(path.name)
            self.store.save_application(app)
            if app.status in OPEN_STATUSES:
                self.rate.hit(job.portal)
            self.store.event("apply", f"{job.portal}:{job.title[:60]}:{app.status}")
            results.append(app)
            self.ctx.note(f"  status: {app.status} ({app.note[:80]})")

            if self.human.break_due(self.cfg.apply.break_every_min):
                self.ctx.note(f"break for {self.cfg.apply.break_for_min} minutes")
                self.human.take_break(self.cfg.apply.break_for_min)
            elif chosen != "manual" and gap and self.cfg.pacing.max_delay > 0:
                self.human.pause(*APPLY_GAP)
        return results
