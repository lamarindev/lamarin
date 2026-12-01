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
    from ..browser import Session

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

HEADERS = {
    "user-agent": UA,
    "accept-language": "id-ID,id;q=0.9,en;q=0.8",
    "accept": "application/json, text/html;q=0.9, */*;q=0.8",
}

PORTAL_HOME = {
    "kalibrr": "https://www.kalibrr.com/",
    "glints": "https://glints.com/id",
    "dealls": "https://dealls.com/",
    "jobstreet": "https://id.jobstreet.com/",
    "linkedin": "https://www.linkedin.com/jobs",
    "ats": "",
}


@dataclass
class Ctx:
    cfg: Config
    store: Store
    human: Human
    client: httpx.Client
    chrome: Session | None = None
    log: list[str] = field(default_factory=list)

    def note(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log.append(f"[{stamp}] {message}")
        print(f"  {message}")


def http_client() -> httpx.Client:
    from ..http import client

    return client(timeout=25.0, headers=HEADERS)


class Portal:
    name = ""
    label = ""
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"
    gone_markers: tuple[str, ...] = ()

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
    def ensure_chrome(self, ctx: Ctx) -> Session:
        if ctx.chrome is None:
            from ..browser import open_browser

            chrome = open_browser(self.name)
            chrome.start()
            ctx.chrome = chrome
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

    OVERLAY_JS = """
    () => {
      const noise = /unduh|download|install|pasang aplikasi|cookie|notifikasi|notification|promo|newsletter/i;
      const blocks = [...document.querySelectorAll('div,section,aside')].filter(el => {
        const style = getComputedStyle(el);
        if (!['fixed', 'sticky', 'absolute'].includes(style.position)) return false;
        const rect = el.getBoundingClientRect();
        if (rect.width < 280 || rect.height < 180) return false;
        if (rect.right < 40 || rect.bottom < 40) return false;
        return noise.test((el.innerText || '').slice(0, 400));
      });
      for (const block of blocks) {
        const buttons = [...block.querySelectorAll('button, [role="button"], a')];
        const hit = buttons.find(btn => /close|tutup|nanti|skip|×|✕/i.test(
          (btn.getAttribute('aria-label') || '') + ' ' +
          (btn.innerText || '') + ' ' + (btn.className || '')
        ));
        if (!hit) continue;
        const rect = hit.getBoundingClientRect();
        if (rect.width < 4 || rect.height < 4) continue;
        return {x: rect.x + rect.width / 2, y: rect.y + rect.height / 2};
      }
      return null;
    }
    """

    def dismiss_overlays(self, page, ctx: Ctx) -> int:
        """Tutup modal promosi yang menghalangi, kayak banner unduh aplikasi."""
        closed = 0
        for _ in range(3):
            point = None
            try:
                point = page.evaluate(self.OVERLAY_JS)
            except Exception:  # noqa: BLE001 - halaman berpindah
                return closed
            if not point:
                break
            jitter_x = point["x"] + ctx.human.rng.uniform(-3, 3)
            jitter_y = point["y"] + ctx.human.rng.uniform(-2, 2)
            page.mouse.move(jitter_x, jitter_y, steps=10)
            ctx.human.pause(0.2, 0.6)
            page.mouse.click(jitter_x, jitter_y)
            ctx.human.pause(0.6, 1.4)
            closed += 1
        return closed

    def inspect(self, ctx: Ctx, job: Job, letter: str, mode: str = "assisted"):
        """Buka lowongan, jalankan agent, balikin (Application, Report).

        Dipakai browser_apply dan perintah probe, supaya yang diuji sama persis
        dengan yang dipakai.
        """
        from ..agent import FormAgent

        mode = self.resolve_mode(mode)
        chrome = self.ensure_chrome(ctx)
        page = chrome.page()
        ctx.human.after_nav()
        # sesekali masuk lewat halaman depan dulu, bukan langsung ke lowongan
        home = PORTAL_HOME.get(self.name)
        if home and ctx.human.chance(0.4):
            page.goto(home, wait_until="domcontentloaded", timeout=60000)
            ctx.human.pause(1.6, 4.2)
            ctx.human.scroll(page, 1)
        page.goto(job.url, wait_until="domcontentloaded", timeout=60000)
        ctx.human.pause(1.5, 3.5)

        if self.gone_markers:
            try:
                head = page.inner_text("body", timeout=2500)[:400].lower()
            except Exception:  # noqa: BLE001 - halaman masih memuat
                head = ""
            if any(marker in head for marker in self.gone_markers):
                return (
                    Application(
                        job_id=job.id,
                        portal=self.name,
                        mode=mode,
                        status="manual",
                        note=f"halaman lamaran tidak ada di web, buka manual: {job.url}",
                        letter=letter,
                    ),
                    None,
                )

        if is_login_wall(page):
            return (
                Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="failed",
                    note=f"perlu login. Jalankan: lamarin login {self.name}",
                    letter=letter,
                ),
                None,
            )

        ctx.human.read_page(page)
        self.dismiss_overlays(page, ctx)
        self.open_application_form(page, ctx)
        # halaman login kadang baru selesai dimuat setelah tombol Lamar diklik
        try:
            page.wait_for_load_state("domcontentloaded", timeout=5000)
        except Exception:  # noqa: BLE001 - navigasi lambat atau tidak terjadi
            pass
        ctx.human.pause(0.8, 1.8)

        # tembok login sering baru muncul setelah tombol Lamar diklik,
        # kadang sebagai tab baru (Google/SEEK sign-in)
        extra = [tab for tab in page.context.pages if tab is not page]
        if extra:
            urls = " ".join(tab.url.lower() for tab in extra)
            if any(
                token in urls
                for token in (
                    "login",
                    "signin",
                    "sign-in",
                    "auth",
                    "oauth",
                    "accounts.google",
                    "appleid",
                )
            ):
                for tab in extra:
                    try:
                        tab.close()
                    except Exception:  # noqa: BLE001 - tab sudah tertutup
                        pass
                return (
                    Application(
                        job_id=job.id,
                        portal=self.name,
                        mode=mode,
                        status="failed",
                        note=f"perlu login. Jalankan: lamarin login {self.name}",
                        letter=letter,
                    ),
                    None,
                )

        if is_login_wall(page):
            return (
                Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="failed",
                    note=f"perlu login. Jalankan: lamarin login {self.name}",
                    letter=letter,
                ),
                None,
            )

        if mode == "manual":
            return (
                Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="manual",
                    note=f"halaman siap di {job.url}",
                    letter=letter,
                ),
                None,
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
        return (
            Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status=status,
                note=" | ".join(note)[:500],
                letter=letter,
                submitted_at=now() if status == "submitted" else "",
            ),
            report,
        )

    def browser_apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        """Jalur lamar untuk portal yang cuma bisa lewat browser."""
        app, _ = self.inspect(ctx, job, letter, mode)
        return app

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
