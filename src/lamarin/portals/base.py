"""Kontrak portal.

Tiap portal boleh beda jalur: ada yang punya API JSON, ada yang cuma bisa lewat
browser. Yang wajib sama cuma tiga hal: bisa cari, bisa buka halaman lamaran,
dan jujur soal apa yang sudah dikerjakan saat melamar.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from .. import paths
from ..browser import is_login_wall
from ..config import Config
from ..human import Human
from ..models import Application, Job, now
from ..store import Store

if TYPE_CHECKING:  # pragma: no cover
    from ..browser import Chrome

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

HEADERS = {
    "user-agent": UA,
    "accept-language": "id-ID,id;q=0.9,en;q=0.8",
    "accept": "application/json, text/html;q=0.9, */*;q=0.8",
}

NAME_SELECTORS = (
    'input[name*="name" i]',
    'input[id*="name" i]',
    'input[name*="nama" i]',
    'input[autocomplete="name"]',
)
EMAIL_SELECTORS = ('input[type="email"]', 'input[name*="email" i]', 'input[id*="email" i]')
PHONE_SELECTORS = (
    'input[type="tel"]',
    'input[name*="phone" i]',
    'input[name*="hp" i]',
    'input[name*="whatsapp" i]',
)
LETTER_SELECTORS = (
    'textarea[name*="cover" i]',
    'textarea[name*="message" i]',
    'textarea[name*="pesan" i]',
    'textarea[name*="motivation" i]',
    "form textarea",
)
CV_SELECTORS = ('input[type="file"][name*="cv" i]', 'input[type="file"]')
SUBMIT_TEXTS = ("Kirim lamaran", "Kirim Lamaran", "Submit application", "Lamar sekarang", "Apply")


@dataclass
class Ctx:
    cfg: Config
    store: Store
    human: Human
    client: httpx.Client
    chrome: Chrome | None = None
    log: list[str] = field(default_factory=list)

    def note(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log.append(f"[{stamp}] {message}")
        print(f"  {message}")


def http_client() -> httpx.Client:
    return httpx.Client(headers=HEADERS, timeout=25.0, follow_redirects=True)


class Portal:
    name = ""
    label = ""
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"

    # pencarian
    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        raise NotImplementedError

    # lamaran
    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        raise NotImplementedError

    def resolve_mode(self, mode: str) -> str:
        if mode == "auto" and not self.allows_auto:
            return "assisted"
        return mode

    # dipakai portal berbasis browser
    def ensure_chrome(self, ctx: Ctx) -> Chrome:
        if ctx.chrome is None:
            from ..browser import Chrome

            ctx.chrome = Chrome(self.name)
            ctx.chrome.start()
        return ctx.chrome

    def fill_known_fields(self, page, ctx: Ctx, job: Job, letter: str) -> list[str]:
        filled: list[str] = []
        profile = ctx.cfg.profile
        for label, selectors, value in (
            ("nama", NAME_SELECTORS, profile.name),
            ("email", EMAIL_SELECTORS, profile.email),
            ("telepon", PHONE_SELECTORS, profile.phone),
        ):
            if not value:
                continue
            locator = first_present(page, selectors)
            if locator is not None:
                ctx.human.type_into(locator, value)
                filled.append(label)

        if letter:
            box = first_present(page, LETTER_SELECTORS)
            if box is not None:
                ctx.human.type_into(box, letter)
                filled.append("surat")

        if profile.cv_path and Path(profile.cv_path).exists():
            upload = first_present(page, CV_SELECTORS)
            if upload is not None:
                try:
                    upload.set_input_files(profile.cv_path)
                    filled.append("cv")
                except Exception as exc:  # noqa: BLE001 - input file bisa terkunci
                    ctx.note(f"upload CV gagal: {exc}")
        return filled

    def click_submit(self, page, ctx: Ctx) -> bool:
        for text in SUBMIT_TEXTS:
            button = page.get_by_role("button", name=text, exact=False)
            if button.count():
                ctx.human.click(button.first)
                ctx.human.pause(1.5, 3.0)
                return True
        submit = page.locator('button[type="submit"], input[type="submit"]')
        if submit.count():
            ctx.human.click(submit.first)
            ctx.human.pause(1.5, 3.0)
            return True
        return False

    def looks_submitted(self, page) -> bool:
        text = ""
        try:
            text = page.inner_text("body", timeout=4000).lower()[:6000]
        except Exception:  # noqa: BLE001 - halaman berpindah
            return False
        markers = ("lamaran terkirim", "application submitted", "berhasil dikirim", "terima kasih")
        return any(marker in text for marker in markers)

    def screenshot(self, page, job: Job) -> Path:
        folder = paths.STATE_DIR / "screens"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{self.name}-{job.id[:8]}-{int(time.time())}.png"
        try:
            page.screenshot(path=str(target))
        except Exception:  # noqa: BLE001 - screenshot cuma bukti tambahan
            return Path("")
        return target

    def browser_apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        """Jalur lamar untuk portal yang cuma bisa lewat browser."""
        mode = self.resolve_mode(mode)
        chrome = self.ensure_chrome(ctx)
        page = chrome.page()
        ctx.human.after_nav()
        page.goto(job.url, wait_until="domcontentloaded", timeout=60000)
        ctx.human.pause(1.5, 3.5)

        if is_login_wall(page):
            return Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="failed",
                note=f"perlu login. Jalankan: lamarin login {self.name}",
                letter=letter,
            )

        ctx.human.read_page(page)
        applied = self.open_application_form(page, ctx)
        shot = self.screenshot(page, job)

        if mode == "manual":
            return Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="manual",
                note=f"halaman siap di {job.url}",
                letter=letter,
            )

        filled = self.fill_known_fields(page, ctx, job, letter) if applied else []
        if mode == "assisted":
            shot = self.screenshot(page, job)
            return Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="ready",
                note=f"terisi: {', '.join(filled) or 'tidak ada'}; bukti {shot.name if shot else '-'}",
                letter=letter,
            )

        clicked = self.click_submit(page, ctx)
        ok = clicked and self.looks_submitted(page)
        shot = self.screenshot(page, job)
        return Application(
            job_id=job.id,
            portal=self.name,
            mode=mode,
            status="submitted" if ok else "failed",
            note=f"submit={'ya' if clicked else 'tidak'}; cek {shot.name if shot else '-'}",
            letter=letter,
            submitted_at=now() if ok else "",
        )

    def open_application_form(self, page, ctx: Ctx) -> bool:
        """Klik tombol Lamar/Apply kalau halamannya masih berupa detail lowongan."""
        for text in ("Lamar", "Apply", "Lamar sekarang", "Apply now", "Kirim lamaran"):
            button = page.get_by_role("link", name=text, exact=False)
            if button.count():
                ctx.human.click(button.first)
                ctx.human.pause(1.5, 3.0)
                return True
            button = page.get_by_role("button", name=text, exact=False)
            if button.count():
                ctx.human.click(button.first)
                ctx.human.pause(1.5, 3.0)
                return True
        return True


def first_present(page, selectors: tuple[str, ...]):
    for selector in selectors:
        locator = page.locator(selector)
        try:
            if locator.count():
                candidate = locator.first
                if candidate.is_visible(timeout=800):
                    return candidate
        except Exception:  # noqa: BLE001 - elemen bisa hilang saat dicek
            continue
    return None
