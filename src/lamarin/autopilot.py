"""Autopilot: scheduled runs, approval queue, kill switch, resumable work.

The daemon is a systemd user timer when systemd is there, otherwise a crontab
line. Every tick respects quiet hours and the daily budget, asks for approval
when configured, and only submits when the form agent is confident about every
required field. A run that dies halfway leaves a row in `runs`, and the next
tick continues from the saved cursor.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path

from . import paths
from .config import Config
from .human import in_quiet_hours
from .models import Job
from .runner import Runner
from .store import Store

UNIT_SERVICE = "lamarin-autopilot.service"
UNIT_TIMER = "lamarin-autopilot.timer"
STOP_FILE = "STOP"


def stop_file() -> Path:
    return paths.STATE_DIR / STOP_FILE


def kill_switch() -> bool:
    return stop_file().exists()


def stop() -> Path:
    paths.ensure()
    stop_file().write_text("stopped by user\n", encoding="utf-8")
    return stop_file()


def resume() -> bool:
    if stop_file().exists():
        stop_file().unlink()
        return True
    return False


DAY_NAMES = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")


def oncalendar(cron: str) -> str:
    """Translate the five cron fields lamarin uses into a systemd OnCalendar."""
    parts = (cron or "").split()
    if len(parts) != 5:
        return "*-*-* 09:00:00"
    minute, hour, dom, month, dow = parts
    if not minute.isdigit() or not hour.isdigit():
        return "*-*-* *:00:00" if minute.startswith("*/") else "*-*-* 09:00:00"
    clock = f"{int(hour):02d}:{int(minute):02d}:00"
    if dom == "*" and month == "*" and dow == "*":
        return f"*-*-* {clock}"
    if dom == "*" and month == "*" and dow != "*":
        days = []
        for token in dow.split(","):
            token = token.strip()
            if "-" in token:
                start, _, end = token.partition("-")
                if start.strip().isdigit() and end.strip().isdigit():
                    for number in range(int(start), int(end) + 1):
                        days.append(DAY_NAMES[number % 7])
            elif token == "*":
                continue
            elif token.isdigit():
                days.append(DAY_NAMES[int(token) % 7])
        if days:
            return f"{','.join(dict.fromkeys(days))} *-*-* {clock}"
    return f"*-*-* {clock}"


def service_text() -> str:
    binary = shutil.which("lamarin") or f"{Path.home()}/.local/bin/lamarin"
    return (
        "[Unit]\n"
        "Description=lamarin autopilot tick\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={binary} autopilot tick\n"
        "Environment=LAMARIN_NO_UPDATE=1\n"
    )


def timer_text(cron: str) -> str:
    return (
        "[Unit]\n"
        "Description=lamarin autopilot schedule\n\n"
        "[Timer]\n"
        f"OnCalendar={oncalendar(cron)}\n"
        "Persistent=true\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def systemd_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".config"
    return root / "systemd" / "user"


def install(cfg: Config) -> str:
    """Write the timer, and enable it. Falls back to crontab when systemd is absent."""
    folder = systemd_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / UNIT_SERVICE).write_text(service_text(), encoding="utf-8")
    (folder / UNIT_TIMER).write_text(timer_text(cfg.autopilot.schedule), encoding="utf-8")
    if shutil.which("systemctl"):
        probe = subprocess.run(
            ["systemctl", "--user", "daemon-reload"], capture_output=True, text=True, check=False
        )
        if probe.returncode == 0:
            subprocess.run(
                ["systemctl", "--user", "enable", "--now", UNIT_TIMER],
                capture_output=True,
                text=True,
                check=False,
            )
            return f"systemd user timer installed: {folder / UNIT_TIMER}"
    # no systemd session: one crontab line
    binary = shutil.which("lamarin") or f"{Path.home()}/.local/bin/lamarin"
    line = f"{cfg.autopilot.schedule} {binary} autopilot tick"
    if shutil.which("crontab"):
        current = subprocess.run(
            ["crontab", "-l"], capture_output=True, text=True, check=False
        ).stdout
        kept = [row for row in current.splitlines() if "lamarin autopilot tick" not in row]
        kept.append(line)
        subprocess.run(["crontab", "-"], input="\n".join(kept) + "\n", text=True, check=False)
        return "cron installed: " + line
    return f"no systemd or crontab found. Add this line by hand: {line}"


def uninstall() -> str:
    if shutil.which("systemctl"):
        subprocess.run(
            ["systemctl", "--user", "disable", "--now", UNIT_TIMER],
            capture_output=True,
            text=True,
            check=False,
        )
    folder = systemd_dir()
    for name in (UNIT_SERVICE, UNIT_TIMER):
        path = folder / name
        if path.exists():
            path.unlink()
    if shutil.which("crontab"):
        current = subprocess.run(
            ["crontab", "-l"], capture_output=True, text=True, check=False
        ).stdout
        kept = [row for row in current.splitlines() if "lamarin autopilot tick" not in row]
        if current:
            subprocess.run(["crontab", "-"], input="\n".join(kept) + "\n", text=True, check=False)
    return "timer removed"


def status() -> dict:
    folder = systemd_dir()
    active = ""
    if shutil.which("systemctl"):
        active = subprocess.run(
            ["systemctl", "--user", "is-active", UNIT_TIMER],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
    return {
        "service_file": str(folder / UNIT_SERVICE),
        "timer_file": str(folder / UNIT_TIMER),
        "installed": (folder / UNIT_TIMER).exists(),
        "active": active,
        "stopped": kill_switch(),
    }


def notify(cfg: Config, message: str) -> bool:
    """Telegram when configured, desktop notification otherwise."""
    from .config import secret

    if cfg.autopilot.approval_channel == "telegram":
        token = secret(cfg.autopilot.telegram_token_env)
        chat = cfg.autopilot.telegram_chat
        if token and chat:
            try:
                import httpx

                httpx.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat, "text": message[:3900]},
                    timeout=15,
                )
                return True
            except Exception:  # noqa: BLE001 - fall back to desktop below
                pass
    command = cfg.autopilot.notify_command or "notify-send"
    if shutil.which(command):
        try:
            subprocess.run([command, "lamarin", message[:500]], check=False, timeout=10)
            return True
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def _eligible(store: Store, cfg: Config) -> list[Job]:
    jobs = store.jobs(min_score=cfg.apply.min_score, limit=60)
    fresh: list[Job] = []
    for job in jobs:
        app = store.application(job.id)
        if app is not None and app.status not in ("skipped", "failed", "closed"):
            continue
        pending = any(row["job_id"] == job.id for row in store.pending_approvals())
        if pending:
            continue
        fresh.append(job)
    return fresh


def _remaining_budget(store: Store, cfg: Config) -> int:
    cap = min(int(cfg.apply.daily_cap), int(cfg.autopilot.daily_budget or cfg.apply.daily_cap))
    return max(0, cap - store.counts_today())


def tick(store: Store, cfg: Config, force: bool = False, search: bool = False) -> dict:
    """One autopilot pass. Returns a summary dict for the log or the CLI."""
    summary: dict = {"approved": 0, "queued": 0, "applied": 0, "skipped": ""}
    if kill_switch() and not force:
        summary["skipped"] = "kill switch is on"
        return summary
    if not force and in_quiet_hours(cfg.apply.quiet_hours):
        summary["skipped"] = "quiet hours"
        return summary
    budget = _remaining_budget(store, cfg)
    if budget <= 0 and not force:
        summary["skipped"] = "daily budget reached"
        return summary

    # autopilot sends on its own gate: approval (when on) plus field confidence
    run_cfg = copy.deepcopy(cfg)
    run_cfg.apply.never_submit = False
    run_cfg.apply.auto_ack = True

    if search and cfg.profile.roles:
        runner = Runner(cfg, store, quiet=False)
        try:
            runner.search(cfg.profile.roles[0], limit=15, min_score=cfg.apply.min_score)
        except Exception as exc:  # noqa: BLE001 - a search failure does not stop the tick
            summary["search_error"] = f"{type(exc).__name__}: {exc}"[:200]
        finally:
            runner.close()

    # approved items from the queue
    for row in store.pending_approvals():
        if row["status"] != "approved":
            continue
        job = store.job(row["job_id"])
        if job is None:
            store.decide_approval(int(row["id"]), "gone")
            continue
        runner = Runner(run_cfg, store, quiet=False)
        try:
            results = runner.apply([job], mode="auto", min_score=0, require_confident=True)
        finally:
            runner.close()
        summary["applied"] += sum(1 for app in results if app.status in ("submitted", "ready"))
        summary["approved"] += 1
        store.decide_approval(int(row["id"]), "done")
        if budget <= 0:
            break
        budget -= 1

    # resume an interrupted run first
    active = store.active_run()
    if active and not summary["applied"]:
        payload = active.get("payload") or {}
        job_ids = payload.get("jobs") or []
        cursor = int(active.get("cursor") or 0)
        jobs = [job for job in (store.job(job_id) for job_id in job_ids[cursor:]) if job]
        if jobs:
            runner = Runner(run_cfg, store, quiet=False)
            try:
                results = runner.apply(
                    jobs,
                    mode="auto",
                    min_score=0,
                    require_confident=True,
                    run_id=int(active["id"]),
                )
            finally:
                runner.close()
            summary["applied"] += sum(1 for app in results if app.status == "submitted")
            return summary
        store.update_run(int(active["id"]), len(job_ids), "done")

    fresh = _eligible(store, cfg)[: max(0, budget)]
    if not fresh:
        summary["skipped"] = summary["skipped"] or "nothing new above the score floor"
        return summary
    if cfg.autopilot.approvals:
        for job in fresh:
            store.add_approval(
                job.id,
                {"title": job.title, "company": job.company, "score": job.score},
            )
            summary["queued"] += 1
        notify(
            cfg,
            f"lamarin: {summary['queued']} application(s) waiting in the approval queue "
            "(lamarin approvals list)",
        )
        return summary
    run_id = store.start_run({"jobs": [job.id for job in fresh]})
    runner = Runner(run_cfg, store, quiet=False)
    try:
        results = runner.apply(
            fresh, mode="auto", min_score=0, require_confident=True, run_id=run_id
        )
    finally:
        runner.close()
    summary["applied"] += sum(1 for app in results if app.status == "submitted")
    return summary


def describe(summary: dict) -> str:
    if summary.get("skipped"):
        return f"tick skipped: {summary['skipped']}"
    return (
        f"tick done: {summary.get('applied', 0)} applied, "
        f"{summary.get('queued', 0)} queued, {summary.get('approved', 0)} approved"
    )


def dump(summary: dict) -> str:
    return json.dumps(summary, sort_keys=True)
