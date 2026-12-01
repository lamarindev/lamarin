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
            page.screenshot(path=str(target), full_page=True)
        except Exception:  # noqa: BLE001 - screenshot cuma bukti tambahan
            return Path("")
        return target

    def browser_apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        """Jalur lamar untuk portal yang cuma bisa lewat browser."""
        from ..agent import FormAgent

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
        self.open_application_form(page, ctx)

        if mode == "manual":
            return Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="manual",
                note=f"halaman siap di {job.url}",
                letter=letter,
            )

        agent = FormAgent(ctx, job, letter)
        report = agent.run(page, mode)
        for caption in report.unknown:
            ctx.store.remember_question(caption, self.name)
        for note in report.notes:
            ctx.note(note)
        shot = self.screenshot(page, job)

        status = "ready"
        if mode == "auto":
            clicked = report.stopped == "submit diklik"
            status = "submitted" if clicked and self.looks_submitted(page) else "failed"
        note = [report.stopped, f"terisi {report.filled}"]
        if report.unknown:
            note.append("belum terjawab: " + "; ".join(report.unknown[:4]))
        if shot:
            note.append(shot.name)
        return Application(
            job_id=job.id,
            portal=self.name,
            mode=mode,
            status=status,
            note=" | ".join(note)[:500],
            letter=letter,
            submitted_at=now() if status == "submitted" else "",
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
