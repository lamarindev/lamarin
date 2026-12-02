#!/usr/bin/env python3
"""Render the TUI to a PNG without a terminal.

Uses Textual's own screenshot export, so what ends up in the file is the real
widget tree, not a redrawn mock.

    python scripts/shot_tui.py out.png [--size 120x40]
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lamarin.tui import LamarinApp  # noqa: E402


async def shoot(out: Path, width: int, height: int) -> None:
    app = LamarinApp()
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        await pilot.pause()
        svg = app.export_screenshot()
    with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as f:
        f.write(svg)
        tmp = Path(f.name)
    subprocess.run(["magick", "-density", "140", str(tmp), str(out)], check=True)
    tmp.unlink(missing_ok=True)
    print(f"wrote {out} ({out.stat().st_size} bytes)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default="tui.png")
    ap.add_argument("--size", default="120x40")
    a = ap.parse_args()
    w, h = (int(x) for x in a.size.lower().split("x"))
    asyncio.run(shoot(Path(a.out), w, h))


if __name__ == "__main__":
    main()
