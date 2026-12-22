"""Portal contract.

Each portal may take a different route: some expose a JSON API, some only work
through a browser. Only three things must stay the same: it can search, it can
open the application page, and it is honest about what actually happened while
applying.
"""

from __future__ import annotations

import re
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
from ..models import SUBMIT_STOP, Application, Job, now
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


def auto_status(stopped: str, looks_submitted: bool) -> str:
    """What auto mode is allowed to claim.

    Submitted only when the agent really pressed submit and the page that came
    back reads as sent. Anything else is a failure, never a quiet success.
    """
    if stopped != SUBMIT_STOP:
        return "failed"
    return "submitted" if looks_submitted else "failed"


def apply_label_matches(name: str, word: str) -> bool:
    """A short apply control label, not a job card whose title happens to contain Apply."""
    clean = " ".join((name or "").split())
    if not clean or len(clean) > 60:
        return False
    return bool(re.match(rf"^(?:easy\s+)?{re.escape(word)}\b", clean, re.I))


SAFETY_RE = re.compile(
    r"verify you are human|verifikasi bahwa (?:anda|kamu) manusia|complete the captcha|"
    r"selesaikan captcha|i'm not a robot|saya bukan robot|checking your browser|"
    r"just a moment\.{0,3}|cf-challenge|too many requests|terlalu banyak permintaan|"
    r"\brate limit\b|akses dibatasi|verifikasi nomor|kode verifikasi|\botp\b|"
    r"account temporarily locked|akun sementara dikunci|security check|"
    r"verifikasi keamanan|suspicious activity|aktivitas mencurigakan",
    re.I,
)

SAFETY_SELECTORS = (
    'iframe[src*="captcha" i]',
    'iframe[src*="hcaptcha" i]',
    'iframe[src*="turnstile" i]',
    '[class*="captcha" i]',
    '[id*="captcha" i]',
    "#challenge-form",
    ".cf-challenge",
)


def safety_reason_from_text(text: str) -> str:
    """Explicit challenge or lock text. Keep it narrow to avoid job-description noise."""
    match = SAFETY_RE.search(text or "")
    return f"challenge detected: {match.group(0).lower()[:50]}" if match else ""


PORTAL_HOME = {
    "kalibrr": "https://www.kalibrr.com/",
    "glints": "https://glints.com/id",
    "dealls": "https://dealls.com/",
    "jobstreet": "https://id.jobstreet.com/",
    "linkedin": "https://www.linkedin.com/jobs",
    "karir": "https://karir.com/",
    "kitalulus": "https://www.kitalulus.com/",
    "lokerid": "https://www.loker.id/",
    "techinasia": "https://www.techinasia.com/jobs",
    "indeed": "https://id.indeed.com/",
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
    fixture_path: Path | None = None
    stop_reason: str = ""

    def note(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log.append(f"[{stamp}] {message}")
        print(f"  {message}")


def http_client() -> httpx.Client:
    from .. import proxy as proxy_mod
    from ..config import load
    from ..http import client

    chosen = ""
    try:
        chosen = proxy_mod.pick(load(), "http")
    except Exception:  # noqa: BLE001 - no config yet, direct is fine
        chosen = ""
    return client(timeout=25.0, headers=HEADERS, proxy=chosen)


class Portal:
    name = ""
    label = ""
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"
    gone_markers: tuple[str, ...] = ()

    # search
    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        raise NotImplementedError

    def detail(self, ctx: Ctx, job: Job) -> Job | None:
        """Fill the description for boards whose search results only carry a title."""
        return None

    # apply
    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        raise NotImplementedError

    def resolve_mode(self, mode: str) -> str:
        if mode == "auto" and not self.allows_auto:
            return "assisted"
        return mode

    # used by browser based portals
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
        except Exception:  # noqa: BLE001 - page navigated away
            return False
        markers = ("lamaran terkirim", "application submitted", "berhasil dikirim", "terima kasih")
        return any(marker in text for marker in markers)

    def screenshot(self, page, job: Job) -> Path:
        folder = paths.STATE_DIR / "screens"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{self.name}-{job.id[:8]}-{int(time.time())}.png"
        try:
            page.screenshot(path=str(target), full_page=True)
        except Exception:  # noqa: BLE001 - screenshot is only extra evidence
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
        """Close promo modals that block the page, such as app download banners."""
        closed = 0
        for _ in range(3):
            point = None
            try:
                point = page.evaluate(self.OVERLAY_JS)
            except Exception:  # noqa: BLE001 - page navigated away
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

    def route_application(
        self, ctx: Ctx, page, job: Job, mode: str, letter: str
    ) -> tuple[bool, Application | None]:
        """Handle portal-specific application variants before the generic form click.

        Returns (handled, application). handled=True with application=None means the
        portal already opened the form; the shared agent should continue on the page.
        application is not None means the variant finished without a form agent
        (email draft, already applied, external route, login wall).
        """
        return False, None

    def safety_reason(self, page) -> str:
        """Stop the run on CAPTCHA, OTP, verification, or rate-limit pages."""
        text = ""
        url = ""
        try:
            text = page.inner_text("body", timeout=2500)[:8000]
        except Exception:  # noqa: BLE001 - page may be mid-navigation
            text = ""
        try:
            url = page.url or ""
        except Exception:  # noqa: BLE001
            url = ""
        reason = safety_reason_from_text(f"{text} {url}")
        if reason:
            return reason
        for selector in SAFETY_SELECTORS:
            try:
                locator = page.locator(selector)
                if locator.count() and locator.first.is_visible(timeout=300):
                    return f"challenge element: {selector}"
            except Exception:  # noqa: BLE001 - selector may be unsupported
                continue
        return ""

    def inspect(
        self,
        ctx: Ctx,
        job: Job,
        letter: str,
        mode: str = "assisted",
        require_confident: bool = False,
    ):
        """Open the job page, run the agent, return (Application, Report).

        Used by browser_apply and the probe command, so what gets tested is
        exactly what gets used.
        """
        from ..agent import FormAgent
        from ..tailor_cv import ensure as ensure_cv

        mode = self.resolve_mode(mode)
        require_confident = require_confident or bool(getattr(ctx, "require_confident", False))
        chrome = self.ensure_chrome(ctx)
        page = chrome.page()
        ctx.human.after_nav()
        # now and then enter through the home page first instead of the job page
        home = PORTAL_HOME.get(self.name)
        if home and ctx.human.chance(0.4):
            page.goto(home, wait_until="domcontentloaded", timeout=60000)
            ctx.human.pause(1.6, 4.2)
            ctx.human.scroll(page, 1)
        page.goto(job.url, wait_until="domcontentloaded", timeout=60000)
        ctx.human.pause(1.5, 3.5)

        reason = self.safety_reason(page)
        if reason:
            ctx.stop_reason = reason
            shot = self.screenshot(page, job)
            ctx.note(f"safety stop: {reason}")
            return (
                Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="failed",
                    note=f"safety stop: {reason}",
                    letter=letter,
                    screenshot=str(shot),
                    evidence={"url": job.url, "safety_stop": reason},
                ),
                None,
            )

        if self.gone_markers:
            try:
                head = page.inner_text("body", timeout=2500)[:400].lower()
            except Exception:  # noqa: BLE001 - page still loading
                head = ""
            if any(marker in head for marker in self.gone_markers):
                return (
                    Application(
                        job_id=job.id,
                        portal=self.name,
                        mode=mode,
                        status="manual",
                        note=f"application page is gone, open it manually: {job.url}",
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
                    note=f"login required. Run: lamarin login {self.name}",
                    letter=letter,
                ),
                None,
            )

        ctx.human.read_page(page)
        self.dismiss_overlays(page, ctx)
        handled, routed = self.route_application(ctx, page, job, mode, letter)
        if routed is not None:
            return routed, None
        if job.raw.get("force_assisted"):
            mode = "assisted"
        if not handled:
            self.open_application_form(page, ctx)
        if ctx.fixture_path is not None:
            try:
                ctx.fixture_path.parent.mkdir(parents=True, exist_ok=True)
                ctx.fixture_path.write_text(page.content(), encoding="utf-8")
                ctx.note(f"fixture saved: {ctx.fixture_path}")
            except Exception as exc:  # noqa: BLE001 - fixture capture is optional
                ctx.note(f"fixture save failed: {type(exc).__name__}")
        # the login page sometimes finishes loading only after the apply button is clicked
        try:
            page.wait_for_load_state("domcontentloaded", timeout=5000)
        except Exception:  # noqa: BLE001 - navigation was slow or never happened
            pass
        ctx.human.pause(0.8, 1.8)

        reason = self.safety_reason(page)
        if reason:
            ctx.stop_reason = reason
            shot = self.screenshot(page, job)
            ctx.note(f"safety stop: {reason}")
            return (
                Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="failed",
                    note=f"safety stop: {reason}",
                    letter=letter,
                    screenshot=str(shot),
                    evidence={"url": job.url, "safety_stop": reason},
                ),
                None,
            )

        # the login wall often shows up only after the apply button is clicked,
        # sometimes as a new tab (Google/SEEK sign-in)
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
                    except Exception:  # noqa: BLE001 - tab already closed
                        pass
                return (
                    Application(
                        job_id=job.id,
                        portal=self.name,
                        mode=mode,
                        status="failed",
                        note=f"login required. Run: lamarin login {self.name}",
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
                    note=f"login required. Run: lamarin login {self.name}",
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
                    note=f"page ready at {job.url}",
                    letter=letter,
                ),
                None,
            )

        agent = FormAgent(ctx, job, letter)
        agent.tailored_cv = ensure_cv(job, ctx.cfg)
        report = agent.run(page, mode, require_confident=require_confident)
        for caption in report.unknown:
            ctx.store.remember_question(caption, self.name)
        for note in report.notes:
            ctx.note(note)
        shot = report.screenshot
        if not shot:
            fallback = self.screenshot(page, job)
            text = str(fallback)
            shot = text if text not in ("", ".") else ""

        status = "ready"
        if mode == "auto":
            if report.stopped == SUBMIT_STOP:
                deadline = time.monotonic() + 14
                while time.monotonic() < deadline:
                    if self.looks_submitted(page):
                        break
                    try:
                        page.wait_for_timeout(600)
                    except Exception:  # noqa: BLE001 - page closed or navigated
                        break
            status = auto_status(report.stopped, self.looks_submitted(page))
        note = [
            report.stopped,
            f"form step {report.steps}, filled {report.filled}",
            f"confidence {report.min_confidence:.2f}",
        ]
        if report.unknown:
            note.append("unanswered: " + "; ".join(report.unknown[:4]))
        if shot:
            note.append(Path(shot).name)
        return (
            Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status=status,
                note=" | ".join(note)[:500],
                letter=letter,
                submitted_at=now() if status == "submitted" else "",
                screenshot=shot,
                evidence={
                    "answers": report.answers,
                    "confidence": report.min_confidence,
                    "confident": report.confident,
                    "low_confidence": report.low_confidence,
                    "tailored_cv": getattr(agent, "tailored_cv", ""),
                    "url": job.url,
                    "stopped": report.stopped,
                },
            ),
            report,
        )

    def browser_apply(
        self, ctx: Ctx, job: Job, mode: str, letter: str, require_confident: bool = False
    ) -> Application:
        """Apply path for portals that only work through a browser."""
        app, _ = self.inspect(ctx, job, letter, mode, require_confident)
        return app

    def open_application_form(self, page, ctx: Ctx) -> bool:
        """Click the apply button when the page is still a job detail page."""
        for text in ("Lamar", "Apply", "Lamar sekarang", "Apply now", "Kirim lamaran"):
            for role in ("link", "button"):
                controls = page.get_by_role(role, name=text, exact=False)
                for i in range(min(controls.count(), 12)):
                    item = controls.nth(i)
                    try:
                        if not item.is_visible():
                            continue
                        name = item.get_attribute("aria-label") or item.inner_text(timeout=1000)
                    except Exception:  # noqa: BLE001 - element detached while matching
                        continue
                    if not apply_label_matches(name, text):
                        continue
                    ctx.human.click(item)
                    ctx.human.pause(1.5, 3.0)
                    return True
        return True
