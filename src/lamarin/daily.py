"""What needs a human today.

One call gathers the small set of things that actually block progress: an
incomplete profile, a dead session, queued approvals, unanswered form
questions, follow-ups that are due, and the best unapplied postings. The CLI
turns this into a short list of commands; the JSON form is stable for scripts.
"""

from __future__ import annotations

from pathlib import Path

from . import sessions as sessions_mod
from .answers import resolve
from .config import Config
from .store import Store


def _quote(value: str) -> str:
    return " ".join((value or "").split()).replace('"', "")


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def snapshot(store: Store, cfg: Config, sessions: list[dict] | None = None) -> dict:
    profile = cfg.profile
    needs: list[dict] = []

    if not profile.name:
        needs.append(
            {
                "kind": "profile",
                "text": "profile is empty",
                "command": "lamarin init",
            }
        )
    else:
        missing = [field for field in ("email", "phone") if not getattr(profile, field, "")]
        if missing:
            field = missing[0]
            needs.append(
                {
                    "kind": "profile",
                    "text": "profile is missing " + ", ".join(missing),
                    "command": f'lamarin config set profile.{field} "<{field}>"',
                }
            )
        if not profile.cv_path:
            needs.append(
                {
                    "kind": "cv",
                    "text": "no CV attached to the profile",
                    "command": 'lamarin config set profile.cv_path "<path-to-cv.pdf>"',
                }
            )
        elif not Path(profile.cv_path).expanduser().exists():
            needs.append(
                {
                    "kind": "cv",
                    "text": f"CV file not found: {profile.cv_path}",
                    "command": f'lamarin config set profile.cv_path "{profile.cv_path}"',
                }
            )

    if sessions is None:
        sessions = sessions_mod.status()
    expired = [row["portal"] for row in sessions if row.get("state") == "expired"]
    soon = [
        row
        for row in sessions
        if row.get("days_left") is not None
        and 0 <= int(row["days_left"]) <= 2
        and row.get("state", "").startswith("expires")
    ]
    if expired:
        needs.append(
            {
                "kind": "sessions",
                "text": "session expired: " + ", ".join(expired),
                "command": "lamarin login --all",
            }
        )
    elif soon:
        names = ", ".join(f"{row['portal']} ({row['days_left']}d)" for row in soon)
        command = f"lamarin login {soon[0]['portal']}" if len(soon) == 1 else "lamarin login --all"
        needs.append(
            {
                "kind": "sessions",
                "text": "session expires soon: " + names,
                "command": command,
            }
        )

    pending = store.pending_approvals()
    if pending:
        needs.append(
            {
                "kind": "approvals",
                "text": f"{_count(len(pending), 'application')} waiting for a yes",
                "command": "lamarin approvals list",
            }
        )

    bank = store.answers()
    gaps = [
        row
        for row in store.questions(unanswered=True)
        if resolve(row["label"], profile, bank) is None
    ]
    if gaps:
        top = gaps[0]
        label = _quote(top["label"])[:60]
        needs.append(
            {
                "kind": "questions",
                "text": (
                    f"{_count(len(gaps), 'form question')} without an answer, most asked: "
                    f"{top['label']} (x{top.get('seen', 1)})"
                ),
                "command": f'lamarin answer set "{label}" "<answer>"',
            }
        )

    days = cfg.apply.follow_up_days
    due = store.due_followups(days)
    if due:
        app, job = due[0]
        needs.append(
            {
                "kind": "followups",
                "text": (
                    f"{_count(len(due), 'application')} with no reply after {days} days, "
                    f"oldest: {job.title[:40]} at {job.company[:24]}"
                ),
                "command": "lamarin followup --draft",
            }
        )

    stats = store.stats()
    ready = []
    for job in store.jobs(min_score=cfg.apply.min_score, limit=30, unapplied=True):
        if job.closed() or job.scam_flags:
            continue
        ready.append(
            {
                "id": job.id[:8],
                "title": job.title,
                "company": job.company,
                "portal": job.portal,
                "score": job.score,
                "command": f"lamarin apply {job.id[:8]}",
            }
        )
        if len(ready) >= 3:
            break

    if stats.get("jobs", 0) == 0 and profile.name and not any(n["kind"] == "search" for n in needs):
        role = (profile.roles or ["backend"])[0]
        needs.append(
            {
                "kind": "search",
                "text": "no jobs saved yet",
                "command": f'lamarin search "{role}"',
            }
        )

    used = store.counts_today()
    quota = {
        "used_today": used,
        "daily_cap": cfg.apply.daily_cap,
        "left_today": max(cfg.apply.daily_cap - used, 0),
    }
    waiting = {
        key: int(stats.get(key, 0))
        for key in (
            "applications",
            "submitted",
            "screening",
            "interview",
            "offer",
            "rejected",
            "ghosted",
        )
    }
    waiting["followups_due"] = len(due)
    waiting["approvals_pending"] = len(pending)
    waiting["questions_waiting"] = len(gaps)
    return {
        "profile_ready": bool(profile.name),
        "needs": needs,
        "ready": ready,
        "waiting": waiting,
        "quota": quota,
    }
