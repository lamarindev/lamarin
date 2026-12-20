"""Funnel and concrete suggestions from the application history.

Sent, replied, interview, offer per board, per role and per letter template.
Suggestions only appear when there is enough data behind them: a board with two
applications and zero replies is noise, not a trend.
"""

from __future__ import annotations

from .store import Store

REPLIED = ("screening", "interview", "offer", "rejected")
INTERVIEW = ("interview", "offer")
SENT = ("submitted", "screening", "interview", "offer", "rejected", "ghosted")
MIN_SAMPLE = 3


def role_bucket(title: str) -> str:
    low = (title or "").lower()
    for word in (
        "backend",
        "frontend",
        "full stack",
        "fullstack",
        "data",
        "devops",
        "mobile",
        "android",
        "ios",
        "qa",
        "designer",
        "product",
        "marketing",
        "sales",
        "finance",
        "hr",
    ):
        if word in low:
            return word
    parts = low.split()
    return parts[0] if parts else "other"


def funnel(store: Store) -> dict:
    rows = store.applications()
    groups: dict[str, dict[str, dict[str, int]]] = {
        "portal": {},
        "role": {},
        "template": {},
    }
    for app, job in rows:
        if app.status not in SENT:
            continue
        keys = {
            "portal": app.portal or "unknown",
            "role": role_bucket(job.title),
            "template": app.variant or "A",
        }
        for kind, key in keys.items():
            bucket = groups[kind].setdefault(
                key, {"sent": 0, "replied": 0, "interview": 0, "offer": 0}
            )
            bucket["sent"] += 1
            if app.status in REPLIED:
                bucket["replied"] += 1
            if app.status in INTERVIEW:
                bucket["interview"] += 1
            if app.status == "offer":
                bucket["offer"] += 1
    return groups


def suggestions(groups: dict) -> list[str]:
    out: list[str] = []
    for key, bucket in groups.get("portal", {}).items():
        if bucket["sent"] >= MIN_SAMPLE and bucket["replied"] == 0:
            out.append(
                f"{key}: {bucket['sent']} sent, 0 replies. Reduce this board or lower its cap."
            )
    for key, bucket in groups.get("role", {}).items():
        if bucket["sent"] >= MIN_SAMPLE and bucket["replied"] == 0:
            out.append(f"role {key}: {bucket['sent']} sent, 0 replies. Skip this role next search.")
    templates = groups.get("template", {})
    if len(templates) > 1:
        rates = {
            key: (bucket["replied"] / bucket["sent"]) if bucket["sent"] else 0.0
            for key, bucket in templates.items()
        }
        best = max(rates, key=lambda key: rates[key])
        worst = min(rates, key=lambda key: rates[key])
        if rates[best] >= 0.3 and rates[best] > rates[worst] + 0.15:
            out.append(
                f"template {best}: {rates[best]:.0%} reply rate vs {rates[worst]:.0%} for {worst}. Prefer {best}."
            )
    for key, bucket in groups.get("portal", {}).items():
        if bucket["interview"] >= 2 and bucket["offer"] == 0:
            out.append(
                f"{key}: {bucket['interview']} interviews, no offers yet. Check interview prep."
            )
    if not out:
        out.append("not enough data yet: mark replies with lamarin track or run lamarin inbox sync")
    return out
