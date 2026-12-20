"""Proxy rotation.

A pool is a list of URLs (http://, socks5://, with or without credentials). Portals
get a sticky proxy for the whole session so a login does not bounce between IPs;
`rotate` moves the cursor for the next session. Nothing here hides that proxies are
in use: it spreads load so a board's rate limit does not hit one address.
"""

from __future__ import annotations

import hashlib
import os

from .config import Config


def pool(cfg: Config) -> list[str]:
    raw = os.environ.get("LAMARIN_PROXIES", "")
    items = [item.strip() for item in raw.split(",") if item.strip()]
    if not items and cfg.browser.proxies:
        items = [str(item).strip() for item in cfg.browser.proxies if str(item).strip()]
    return items


def pick(cfg: Config, key: str, cursor: int = 0) -> str:
    """Sticky per key: same portal, same address until the cursor moves."""
    proxies = pool(cfg)
    if not proxies:
        return ""
    index = int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) + cursor
    return proxies[index % len(proxies)]


def mask(url: str) -> str:
    """Safe to print: credentials removed."""
    if not url:
        return ""
    if "@" in url:
        scheme, _, rest = url.partition("://")
        return f"{scheme}://***@{rest.rpartition('@')[2]}"
    return url
