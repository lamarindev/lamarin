"""Board sessions and when they expire.

One Chrome profile per board holds the login cookies. Chrome writes them into a
SQLite file inside that profile; the expiry column is readable without the key,
so lamarin can say "kalibrr session expires in 3 days" before a run dies on a
login wall. Session cookies without an expiry are reported as "no expiry".
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import paths

DOMAINS = {
    "kalibrr": "kalibrr.com",
    "glints": "glints.com",
    "dealls": "dealls.com",
    "jobstreet": "jobstreet.com",
    "linkedin": "linkedin.com",
    "karir": "karir.com",
    "kitalulus": "kitalulus.com",
    "lokerid": "loker.id",
    "techinasia": "techinasia.com",
    "indeed": "indeed.com",
}

# Chrome counts microseconds from 1601-01-01
EPOCH_OFFSET = 11_644_473_600


def _cookie_db(portal: str) -> Path | None:
    base = paths.profile_dir(portal)
    if not base.exists():
        return None
    for candidate in (
        base / "Cookies",
        base / "Default" / "Cookies",
        base / "camoufox" / "Cookies",
    ):
        if candidate.exists():
            return candidate
    return None


def _expiry(value: int) -> datetime | None:
    if not value or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value / 1_000_000 - EPOCH_OFFSET, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def portal_session(portal: str, now: datetime | None = None) -> dict:
    """What the cookie file says about one board. Never fails, only reports."""
    domain = DOMAINS.get(portal, "")
    now = now or datetime.now(UTC)
    info = {
        "portal": portal,
        "domain": domain,
        "profile": _cookie_db(portal) is not None,
        "cookies": 0,
        "expires": None,
        "days_left": None,
        "state": "no session",
        "fix": f"lamarin login {portal}",
    }
    db = _cookie_db(portal)
    if db is None:
        return info
    try:
        connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = connection.execute(
            "SELECT host_key, expires_utc FROM cookies WHERE host_key LIKE ?", (f"%{domain}%",)
        ).fetchall()
        connection.close()
    except sqlite3.Error:
        info["state"] = "cookie file locked"
        info["fix"] = f"close the {portal} browser, then lamarin doctor"
        return info
    if not rows:
        return info
    info["cookies"] = len(rows)
    expiries = [when for when in (_expiry(int(exp)) for _, exp in rows) if when is not None]
    if not expiries:
        info["state"] = "session, no expiry"
        return info
    latest = max(expiries)
    info["expires"] = latest.date().isoformat()
    days = (latest - now).days
    info["days_left"] = days
    if latest <= now:
        info["state"] = "expired"
        info["fix"] = f"lamarin login {portal}"
    elif days <= 7:
        info["state"] = f"expires in {days} day{'s' if days != 1 else ''}"
    else:
        info["state"] = f"ok, expires in {days} days"
    return info


def status(now: datetime | None = None) -> list[dict]:
    return [portal_session(name, now) for name in DOMAINS]


def minutes_left(portal: str, now: datetime | None = None) -> int | None:
    info = portal_session(portal, now)
    if not info.get("expires"):
        return None
    latest = datetime.fromisoformat(str(info["expires"])).replace(tzinfo=UTC) + timedelta(days=1)
    return max(0, int((latest - (now or datetime.now(UTC))).total_seconds() // 60))
