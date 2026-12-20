#!/usr/bin/env python3
"""Print one version's section from CHANGELOG.md, for the release workflow."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def section(version: str, text: str) -> str:
    pattern = re.compile(rf"^## \[{re.escape(version)}\]", re.MULTILINE)
    match = pattern.search(text)
    if not match:
        return ""
    rest = text[match.end() :]
    following = re.search(r"^## \[", rest, re.MULTILINE)
    body = rest[: following.start()] if following else rest
    return body.strip()


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: changelog_section.py <version>", file=sys.stderr)
        return 2
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    body = section(sys.argv[1].lstrip("vV"), text)
    if not body:
        print(f"no changelog section for {sys.argv[1]}", file=sys.stderr)
        return 1
    print(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
