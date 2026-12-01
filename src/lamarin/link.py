"""Lowongan dari tautan yang kamu temukan sendiri, bukan dari hasil pencarian.

Gunanya sederhana: orang sering dapat link lowongan dari grup WhatsApp atau teman, dan
tidak mau menjalankan pencarian ulang hanya untuk memasukkan satu lowongan.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from .models import Job
from .portals.ats import detect as detect_ats

HOSTS = (
    ("kalibrr", re.compile(r"(^|\.)kalibrr\.com$")),
    ("glints", re.compile(r"(^|\.)glints\.com$")),
    ("dealls", re.compile(r"(^|\.)dealls\.com$")),
    ("jobstreet", re.compile(r"(^|\.)(jobstreet|seek)\.com(\.au)?$")),
    ("linkedin", re.compile(r"(^|\.)linkedin\.com$")),
)


def portal_for(url: str) -> str | None:
    """Nama portal dari host tautan, atau None kalau tidak dikenal."""
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return None
    if detect_ats(url) is not None:
        return "ats"
    for name, pattern in HOSTS:
        if pattern.search(host):
            return name
    return None


def job_from_url(url: str) -> Job | None:
    """Job minimal yang cukup untuk dibuka agent. Judul diisi setelah halaman dibaca."""
    clean = url.strip()
    if not clean.startswith(("http://", "https://")):
        return None
    portal = portal_for(clean)
    if portal is None:
        return None
    path = urlparse(clean).path.strip("/")
    potongan = path.split("/")[-1] if path else urlparse(clean).hostname or ""
    return Job(
        portal=portal,
        external_id=clean,
        title=potongan.replace("-", " ")[:80] or "(dari tautan)",
        company=urlparse(clean).hostname or "",
        url=clean,
        raw={"sumber": "tautan manual"},
    )
