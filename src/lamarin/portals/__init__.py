"""Portal registry. These names are what the --portal flag accepts."""

from __future__ import annotations

from .ats import Ats
from .base import Ctx, Portal
from .dealls import Dealls
from .glints import Glints
from .jobstreet import Jobstreet
from .kalibrr import Kalibrr
from .linkedin import Linkedin

PORTALS: dict[str, Portal] = {
    portal.name: portal
    for portal in (Kalibrr(), Glints(), Dealls(), Jobstreet(), Linkedin(), Ats())
}


def get(name: str) -> Portal:
    key = name.strip().lower()
    if key not in PORTALS:
        raise KeyError(f"unknown portal: {name}. Choose one of: {', '.join(PORTALS)}")
    return PORTALS[key]


def parse(names: str | list[str] | None) -> list[Portal]:
    if not names:
        return []
    if isinstance(names, str):
        names = [part for part in names.replace(" ", "").split(",") if part]
    return [get(name) for name in names]


__all__ = ["PORTALS", "Ctx", "Portal", "get", "parse"]
