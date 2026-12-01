"""Tempo manusia.

Portal tidak membaca niat, cuma pola. Jadi yang diatur di sini: jeda yang tidak
presisi, gerakan mouse yang tidak lurus, salah ketik yang kadang terjadi, dan
batas keras per jam supaya tidak ada satu portal yang kebanjiran request.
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

    # jeda
    def pause(self, lo: float | None = None, hi: float | None = None) -> None:
        low = self.min_delay if lo is None else lo
        high = self.max_delay if hi is None else hi
        time.sleep(self.rng.uniform(low, max(low, high)))

    def think(self) -> None:
        """Jeda sebelum keputusan, kayak orang baca dulu."""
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

    # interaksi halaman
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
        except Exception:  # noqa: BLE001 - elemen bisa hilang
            return
        self.scroll_to(locator)
        time.sleep(self.rng.uniform(0.2, 0.7))
        box = locator.bounding_box()
        if not box:
            locator.click()
            return
        offset_x = self.rng.uniform(0.2, 0.8) * box["width"]
        offset_y = self.rng.uniform(0.25, 0.75) * box["height"]
        locator.page.mouse.move(box["x"] + offset_x, box["y"] + offset_y, steps=12)
        time.sleep(self.rng.uniform(0.05, 0.2))
        locator.page.mouse.click(box["x"] + offset_x, box["y"] + offset_y)
        self.actions += 1
        self.pause(0.4, 1.6)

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
            # teks panjang tidak diketik lurus tanpa jeda
            if position % 120 == 0:
                time.sleep(self.rng.uniform(0.4, 1.3))
        self.actions += 1

    def scroll(self, page: Page, chunks: int | None = None) -> None:
        """Scroll bertahap kecil. Tidak pernah satu layar sekali lompat."""
        for _ in range(chunks or self.scroll_chunks):
            page.mouse.wheel(0, self.rng.randint(120, 260))
            time.sleep(self.rng.uniform(0.12, 0.38))

    def scroll_steps(self, page: Page, total: int) -> None:
        """Tempuh jarak total dalam beberapa geseran kecil."""
        remaining = abs(total)
        direction = 1 if total >= 0 else -1
        while remaining > 0:
            delta = min(remaining, self.rng.randint(90, 200))
            page.mouse.wheel(0, direction * delta)
            remaining -= delta
            time.sleep(self.rng.uniform(0.1, 0.3))

    def scroll_to(self, locator: Locator) -> None:
        """Bawa satu elemen ke tengah layar, pelan, satu elemen satu gerakan."""
        page = locator.page
        try:
            box = locator.bounding_box()
            viewport = page.viewport_size or {"height": 900}
        except Exception:  # noqa: BLE001 - elemen bisa hilang
            return
        if not box:
            return
        height = int(viewport.get("height", 900))
        top, bottom = box["y"], box["y"] + box["height"]
        if 90 < top and bottom < height - 110:
            return  # sudah nyaman dilihat, jangan digeser lagi
        delta = int(box["y"] + box["height"] / 2 - height / 2)
        self.scroll_steps(page, delta)
        self.pause(0.15, 0.45)

    def nudge(self, page: Page) -> None:
        """Geseran kecil tanpa tujuan, seperti orang menyesuaikan posisi baca."""
        page.mouse.wheel(0, self.rng.randint(-70, 70))
        time.sleep(self.rng.uniform(0.15, 0.45))

    def read_page(self, page: Page) -> None:
        """Baca halaman bertahap: beberapa geseran pendek, kadang balik sedikit."""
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
    """Batas per jam dan per hari, disimpan ke disk supaya tidak reset tiap run."""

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
            return False, f"{portal}: kuota harian {self.daily} sudah habis"
        if entry["h"] >= self.hourly:
            return False, f"{portal}: kuota per jam {self.hourly} sudah habis"
        return True, ""

    def hit(self, portal: str) -> None:
        entry = self._bucket(portal)
        entry["d"] += 1
        entry["h"] += 1
        self._save()

    def snapshot(self) -> dict:
        return {p: {"hari": v["d"], "jam": v["h"]} for p, v in self.state.items()}
