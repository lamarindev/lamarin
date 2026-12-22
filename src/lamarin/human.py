"""Human pacing.

Portals do not read intent, only patterns. So this module controls: imprecise
delays, mouse moves that are not straight lines, the occasional typo, and a
hard cap per hour so no single portal gets flooded with requests.
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass
from datetime import date, datetime
from datetime import time as clock
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from playwright.sync_api import Locator, Page

KEYBOARD_NEIGHBOURS = "qwertyuiopasdfghjklzxcvbnm"


@dataclass
class Human:
    min_delay: float = 0.8
    max_delay: float = 3.2
    typing_speed: float = 1.0
    scroll_chunks: int = 3
    seed: int | None = None

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.actions = 0
        self.started = time.monotonic()
        self._mouse: tuple[float, float] | None = None

    # delays
    def pause(self, lo: float | None = None, hi: float | None = None) -> None:
        low = self.min_delay if lo is None else lo
        high = self.max_delay if hi is None else hi
        time.sleep(self.rng.uniform(low, max(low, high)))

    def think(self) -> None:
        """Pause before a decision, like someone reading first."""
        self.pause(1.4, 3.8)

    def after_nav(self) -> None:
        self.pause(2.0, 5.5)

    def chance(self, probability: float) -> bool:
        return self.rng.random() < probability

    def char_delay(self, char: str) -> float:
        base = self.rng.uniform(0.045, 0.17) * self.typing_speed
        if char in " ,.":
            base += self.rng.uniform(0.02, 0.09)
        return base

    def break_due(self, every_min: int) -> bool:
        if every_min <= 0:
            return False
        return time.monotonic() - self.started > every_min * 60

    def take_break(self, minutes: float) -> None:
        self.started = time.monotonic()
        time.sleep(minutes * 60)

    # page interaction
    def hover_wander(self, page: Page, width: int = 1280, height: int = 900) -> None:
        for _ in range(self.rng.randint(1, 3)):
            page.mouse.move(
                self.rng.randint(80, width - 120),
                self.rng.randint(80, height - 160),
                steps=self.rng.randint(8, 22),
            )
            time.sleep(self.rng.uniform(0.08, 0.35))

    def click(self, locator: Locator) -> None:
        try:
            if not locator.is_visible(timeout=800):
                return
        except Exception:  # noqa: BLE001 - the element may disappear
            return
        self.scroll_to(locator)
        time.sleep(self.rng.uniform(0.2, 0.7))
        box = locator.bounding_box()
        if not box:
            locator.click()
            return
        page = locator.page
        offset_x = self.rng.uniform(0.2, 0.8) * box["width"]
        offset_y = self.rng.uniform(0.25, 0.75) * box["height"]
        x = box["x"] + offset_x
        y = box["y"] + offset_y
        self.move_to(page, x, y)
        time.sleep(self.rng.uniform(0.06, 0.18))
        if hasattr(page.mouse, "down") and hasattr(page.mouse, "up"):
            page.mouse.down()
            time.sleep(self.rng.uniform(0.05, 0.14))
            page.mouse.up()
        else:  # lightweight test doubles only expose click
            page.mouse.click(x, y)
        self.actions += 1
        self.pause(0.4, 1.6)

    def move_to(self, page: Page, x: float, y: float) -> None:
        """Move on a bezier curve with tiny pauses, not a straight teleport."""
        viewport = page.viewport_size or {"width": 1280, "height": 900}
        width = float(viewport.get("width") or 1280)
        height = float(viewport.get("height") or 900)
        if self._mouse is None:
            self._mouse = (
                width * self.rng.uniform(0.3, 0.7),
                height * self.rng.uniform(0.3, 0.7),
            )
        sx, sy = self._mouse
        c1x = sx + (x - sx) * self.rng.uniform(0.2, 0.45) + self.rng.uniform(-45, 45)
        c1y = sy + (y - sy) * self.rng.uniform(0.2, 0.45) + self.rng.uniform(-35, 35)
        c2x = sx + (x - sx) * self.rng.uniform(0.55, 0.8) + self.rng.uniform(-25, 25)
        c2y = sy + (y - sy) * self.rng.uniform(0.55, 0.8) + self.rng.uniform(-25, 25)
        steps = self.rng.randint(14, 24)
        for step in range(1, steps + 1):
            t = step / steps
            u = 1 - t
            px = u**3 * sx + 3 * u**2 * t * c1x + 3 * u * t**2 * c2x + t**3 * x
            py = u**3 * sy + 3 * u**2 * t * c1y + 3 * u * t**2 * c2y + t**3 * y
            page.mouse.move(px, py)
            if self.chance(0.18):
                time.sleep(self.rng.uniform(0.008, 0.025))
        page.mouse.move(x, y)
        self._mouse = (x, y)

    def type_into(self, locator: Locator, text: str) -> None:
        self.click(locator)
        locator.fill("")
        for position, char in enumerate(text, start=1):
            if self.chance(0.025) and char.isalpha():
                wrong = self.rng.choice(KEYBOARD_NEIGHBOURS)
                locator.page.keyboard.type(wrong)
                time.sleep(self.rng.uniform(0.12, 0.3))
                locator.page.keyboard.press("Backspace")
            locator.page.keyboard.type(char)
            time.sleep(self.char_delay(char))
            # long text is not typed straight through without a pause
            if position % 120 == 0:
                time.sleep(self.rng.uniform(0.4, 1.3))
        self.actions += 1

    def scroll(self, page: Page, chunks: int | None = None) -> None:
        """Scroll in small steps. Never jump a whole screen at once."""
        for _ in range(chunks or self.scroll_chunks):
            page.mouse.wheel(0, self.rng.randint(120, 260))
            time.sleep(self.rng.uniform(0.12, 0.38))

    def scroll_steps(self, page: Page, total: int) -> None:
        """Cover the total distance in several small scrolls."""
        remaining = abs(total)
        direction = 1 if total >= 0 else -1
        while remaining > 0:
            delta = min(remaining, self.rng.randint(90, 200))
            page.mouse.wheel(0, direction * delta)
            remaining -= delta
            time.sleep(self.rng.uniform(0.1, 0.3))

    def scroll_to(self, locator: Locator) -> None:
        """Bring one element to the middle of the screen, slowly, one move per element."""
        page = locator.page
        try:
            box = locator.bounding_box()
            viewport = page.viewport_size or {"height": 900}
        except Exception:  # noqa: BLE001 - the element may disappear
            return
        if not box:
            return
        height = int(viewport.get("height", 900))
        top, bottom = box["y"], box["y"] + box["height"]
        if 90 < top and bottom < height - 110:
            return  # already comfortable to read, do not scroll again
        delta = int(box["y"] + box["height"] / 2 - height / 2)
        self.scroll_steps(page, delta)
        self.pause(0.15, 0.45)

    def nudge(self, page: Page) -> None:
        """A small aimless scroll, like someone adjusting their reading position."""
        page.mouse.wheel(0, self.rng.randint(-70, 70))
        time.sleep(self.rng.uniform(0.15, 0.45))

    def read_page(self, page: Page) -> None:
        """Read the page in stages: a few short scrolls, sometimes a short scroll back."""
        for _ in range(self.rng.randint(4, 8)):
            page.mouse.wheel(0, self.rng.randint(90, 220))
            time.sleep(self.rng.uniform(0.18, 0.55))
            if self.chance(0.25):
                page.mouse.wheel(0, -self.rng.randint(30, 90))
                time.sleep(self.rng.uniform(0.1, 0.3))
        self.pause(0.8, 2.0)


def _parse_window(spec: str) -> tuple[clock, clock] | None:
    try:
        start, _, end = spec.partition("-")
        return clock.fromisoformat(start.strip()), clock.fromisoformat(end.strip())
    except ValueError:
        return None


def in_quiet_hours(spec: str, moment: datetime | None = None) -> bool:
    window = _parse_window(spec)
    if not window:
        return False
    current = (moment or datetime.now()).time()
    start, end = window
    if start <= end:
        return start <= current <= end
    return current >= start or current <= end


class Rate:
    """Hourly and daily caps, kept on disk so they do not reset every run."""

    def __init__(self, path: Path, hourly: int, daily: int) -> None:
        self.path = path
        self.hourly = hourly
        self.daily = daily
        self.state = self._load()

    def _load(self) -> dict:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        return {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    def _bucket(self, portal: str) -> dict:
        today = date.today().isoformat()
        hour = datetime.now().strftime("%Y-%m-%dT%H")
        entry = self.state.setdefault(portal, {"day": today, "hour": hour, "d": 0, "h": 0})
        if entry["day"] != today:
            entry.update(day=today, d=0, h=0)
        if entry["hour"] != hour:
            entry.update(hour=hour, h=0)
        return entry

    def allow(self, portal: str) -> tuple[bool, str]:
        entry = self._bucket(portal)
        if entry["d"] >= self.daily:
            return False, f"{portal}: daily quota of {self.daily} is used up"
        if entry["h"] >= self.hourly:
            return False, f"{portal}: hourly quota of {self.hourly} is used up"
        return True, ""

    def hit(self, portal: str) -> None:
        entry = self._bucket(portal)
        entry["d"] += 1
        entry["h"] += 1
        self._save()

    def snapshot(self) -> dict:
        return {p: {"day": v["d"], "hour": v["h"]} for p, v in self.state.items()}
