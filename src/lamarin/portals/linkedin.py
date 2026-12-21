"""LinkedIn.

Two search paths. Logged out uses the guest endpoint (ten cards a page). When the
Chrome profile has a session, the logged-in search page is read instead, which
returns more postings and works for jobs the guest endpoint hides.

Applying has several real variants, not one button:

- Easy Apply: the form is a modal inside LinkedIn. The agent fills it; the human
  presses send. Auto is never offered here, because it is the fastest way to lose
  an account.
- Applied: the posting says the user already sent an application. Record it and
  do not submit again.
- External: the button is "Apply on company website". The target can be a
  supported company ATS (Greenhouse, Lever, Ashby, Workday), a known job board, or
  an unknown company page. ATS goes through the ATS lane, a board through that
  board's portal, and an unknown page opens in the browser for the shared agent.
- Email: the description asks the candidate to send a CV and cover letter to an
  address. Write a ready-to-send .eml draft instead of pretending a form exists.
"""

from __future__ import annotations

import html as html_lib
import re
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .. import paths
from ..models import Application, Job, plain
from .base import Ctx, Portal

API = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
SEARCH = "https://www.linkedin.com/jobs/search/"
CARD_JS = """
() => [...document.querySelectorAll('li[data-occludable-job-id]')].map(li => {
  const txt = (sel) => { const el = li.querySelector(sel); return el ? (el.innerText || '').trim() : ''; };
  const link = li.querySelector('a[href*="/jobs/view/"]');
  return {
    id: li.getAttribute('data-occludable-job-id') || '',
    title: txt('.job-card-list__title, .base-search-card__title, strong'),
    company: txt('.job-card-container__primary-description, .base-search-card__subtitle, .artdeco-entity-lockup__subtitle'),
    location: txt('.job-card-container__metadata-item, .job-search-card__location, .artdeco-entity-lockup__caption'),
    href: link ? link.href.split('?')[0] : ''
  };
}).filter(item => item.title && item.id)
"""
CONTROLS_JS = """
() => [...document.querySelectorAll('button, a')].map(el => {
  const aria = (el.getAttribute('aria-label') || '').trim();
  const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
  const name = (aria || text).trim();
  const rect = el.getBoundingClientRect();
  const cls = String(el.className || '');
  return {tag: el.tagName.toLowerCase(), name, aria, text: text.slice(0, 100), href: el.href || '',
          cls: cls.slice(0, 160), visible: rect.width > 4 && rect.height > 4};
}).filter(item => {
  if (!item.visible || !item.name || item.name.length > 90) return false;
  const short = /^(easy\\s*apply|apply|applied|application\\s+submitted|lamar|lamaran\\s+mudah)/i.test(item.name);
  return short || /jobs-apply-button/i.test(item.cls);
}).slice(0, 16)
"""
DESCRIPTION_JS = """
() => {
  const sels = ['#job-details', '.jobs-description-content__text', '.jobs-box__html-content',
                '[data-testid="job-description"]'];
  for (const sel of sels) {
    const el = document.querySelector(sel);
    if (el && (el.innerText || '').trim()) return el.innerText.trim();
  }
  const main = document.querySelector('main');
  return ((main || document.body).innerText || '').slice(0, 30000);
}
"""
EASY_RE = re.compile(r"easy\s*apply|lamaran\s*mudah|apply\s*mudah", re.I)
APPLIED_RE = re.compile(r"^\s*(?:applied(?:\s+\d+.*)?|application\s+submitted)\b", re.I)
EXTERNAL_RE = re.compile(
    r"apply\s+on\s+(?:the\s+)?(?:company|employer)\s+website|company\s+website|"
    r"lamar\s+di\s+situs|apply\s+externally",
    re.I,
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
EMAIL_ACTION_RE = re.compile(
    r"\b(send|kirim|kirimkan|email|e-mail|submit|apply|lamar|lamaran)\b", re.I
)
EMAIL_DOC_RE = re.compile(
    r"\b(cv|resume|résumé|lamaran|application|cover\s+letter|portofolio|portfolio)\b", re.I
)
CARD_SPLIT = re.compile(r"<li>(.*?)</li>", re.S)
TITLE_RE = re.compile(r"base-search-card__title[^>]*>(.*?)<", re.S)
COMPANY_RE = re.compile(r"base-search-card__subtitle[^>]*>(.*?)</h4>", re.S)
LOCATION_RE = re.compile(r"job-search-card__location[^>]*>(.*?)<", re.S)
DATE_RE = re.compile(r'<time[^>]*datetime="([^"]+)"', re.S)
LINK_RE = re.compile(r'href="(https://[a-z]{2,3}\.linkedin\.com/jobs/view/[^"?]+)')


def text_of(pattern: re.Pattern, block: str) -> str:
    match = pattern.search(block)
    if not match:
        return ""
    return plain(html_lib.unescape(re.sub(r"<[^>]+>", " ", match.group(1)))).strip()


def decode_redirect(href: str) -> str:
    """Resolve a LinkedIn safety/go wrapper to the destination URL.

    LinkedIn wraps external apply links as
    https://www.linkedin.com/safety/go/?url=<encoded target>&urlhash=...
    Returns the target, a mailto URL unchanged, or empty for an internal LinkedIn URL.
    """
    value = (href or "").strip()
    if not value:
        return ""
    if value.lower().startswith("mailto:"):
        return value
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host.endswith("linkedin.com") and parsed.path.startswith("/safety/go"):
        query = parse_qs(parsed.query)
        return unquote((query.get("url") or [""])[0]).strip()
    if host.endswith("linkedin.com"):
        return ""
    return value


def email_application_address(description: str) -> str:
    """The email a posting asks candidates to send a CV and cover letter to."""
    text = description or ""
    for match in EMAIL_RE.finditer(text):
        address = match.group(0).rstrip(".,;:")
        lower = address.lower()
        if (
            lower.endswith("linkedin.com")
            or lower.startswith("noreply")
            or lower.startswith("no-reply")
        ):
            continue
        start, end = match.span()
        window = text[max(0, start - 240) : min(len(text), end + 80)]
        if EMAIL_ACTION_RE.search(window) and EMAIL_DOC_RE.search(window):
            return address
    return ""


def _control_name(control: dict) -> str:
    return " ".join(
        str(control.get("name") or control.get("aria") or control.get("text") or "").split()
    )


def _portal_name_for(target: str) -> str:
    from ..link import portal_for

    return portal_for(target) or ""


def _ats_board_for(target: str):
    from .ats import SUPPORTED, detect

    board = detect(target)
    if board is not None and board.kind in SUPPORTED:
        return board
    return None


def classify_application(controls: list[dict], description: str) -> dict:
    """Pure variant decision from the visible apply controls and job description.

    Priority: already applied > Easy Apply > explicit email instruction > external
    apply > manual. The result always has variant, channel, target, email and label.
    """
    result = {
        "variant": "manual",
        "channel": "manual",
        "target": "",
        "email": "",
        "label": "",
        "portal": "",
        "kind": "",
        "controls": controls,
    }
    names = [(control, _control_name(control)) for control in controls or []]
    for _control, name in names:
        if APPLIED_RE.search(name):
            result.update(variant="applied", channel="applied", label=name)
            return result
    for _control, name in names:
        if EASY_RE.search(name):
            result.update(variant="easy_apply", channel="easy_apply", label=name)
            return result

    external = None
    for control, name in names:
        target = decode_redirect(str(control.get("href") or ""))
        if EXTERNAL_RE.search(name) or re.match(r"^(apply|lamar)\b", name, re.I):
            if external is None or target:
                external = (control, name, target)
            if target:
                break

    address = email_application_address(description)
    if address:
        result.update(
            variant="email",
            channel="email",
            email=address,
            target=external[2] if external else "",
            label=external[1] if external else "",
        )
        return result

    if external is not None:
        control, name, target = external
        if target.lower().startswith("mailto:"):
            result.update(
                variant="email",
                channel="email",
                email=target[7:].split("?")[0],
                target=target,
                label=name,
            )
            return result
        if target:
            board = _ats_board_for(target)
            if board is not None:
                result.update(
                    variant="external",
                    channel="ats",
                    target=target,
                    label=name,
                    portal="ats",
                    kind=board.kind,
                )
                return result
            portal = _portal_name_for(target)
            if portal:
                result.update(
                    variant="external",
                    channel="board",
                    target=target,
                    label=name,
                    portal=portal,
                )
                return result
        result.update(
            variant="external",
            channel="unknown",
            target=target,
            label=name,
        )
        return result
    return result


def draft_email_application(
    job: Job,
    cfg,
    letter: str,
    to_addr: str,
    cv_path: str = "",
    folder: Path | None = None,
) -> Path:
    """Write a ready-to-send .eml for an email-only application. Never sends mail."""
    profile = cfg.profile
    target_dir = Path(folder) if folder is not None else paths.DATA_DIR / "drafts"
    target_dir.mkdir(parents=True, exist_ok=True)
    target_dir.chmod(0o700)
    safe = re.sub(r"[^a-z0-9]+", "-", f"{job.company}-{job.title}".lower()).strip("-")[:60]
    target = target_dir / f"apply-{job.id[:8]}-{safe}.eml"
    msg = EmailMessage()
    msg["To"] = to_addr
    if profile.email:
        msg["From"] = profile.email
    msg["Subject"] = f"Application for {job.title} - {profile.name}"
    msg["X-Unsent"] = "1"
    contact = "\n".join(
        value
        for value in (
            profile.name,
            profile.email,
            profile.phone,
            profile.linkedin,
            profile.portfolio,
        )
        if value
    )
    msg.set_content(f"{letter.strip()}\n\n{contact}\n")
    attachment = Path(cv_path).expanduser() if cv_path else Path("")
    if cv_path and attachment.exists() and attachment.is_file():
        subtype = "pdf" if attachment.suffix.lower() == ".pdf" else "octet-stream"
        msg.add_attachment(
            attachment.read_bytes(),
            maintype="application",
            subtype=subtype,
            filename=attachment.name,
        )
    target.write_bytes(msg.as_bytes())
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target


class Linkedin(Portal):
    name = "linkedin"
    label = "LinkedIn"
    needs_login = False
    allows_auto = False
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        from ..sessions import portal_session

        if portal_session("linkedin")["state"] not in ("no session", "expired"):
            logged_in = self._browser_search(ctx, query, limit)
            if logged_in:
                return logged_in
        found: list[Job] = []
        seen: set[str] = set()
        start = 0
        kena = 0
        while len(found) < limit and start < 200:
            response = ctx.client.get(
                API,
                params={"keywords": query, "location": "Indonesia", "start": start},
                headers={"accept": "text/html"},
            )
            if response.status_code == 429:
                kena += 1
                ctx.note(f"linkedin: hit 429 ({kena}), pausing briefly")
                ctx.human.pause(5.0, 7.0)
                if kena >= 2:
                    ctx.note("linkedin: 429 twice, stopping before it gets worse")
                    break
                continue
            if response.status_code != 200:
                break
            cards = self._parse(response.text)
            if not cards:
                break
            for card in cards:
                if card.external_id in seen:
                    continue
                seen.add(card.external_id)
                found.append(card)
                if len(found) >= limit:
                    break
            start += 10
            ctx.human.pause(1.0, 2.2)
        return found[:limit]

    def _parse(self, page: str) -> list[Job]:
        jobs: list[Job] = []
        for block in CARD_SPLIT.findall(page):
            link = LINK_RE.search(block)
            if not link:
                continue
            url = link.group(1)
            job_id = url.rstrip("/").rsplit("-", 1)[-1]
            title = text_of(TITLE_RE, block)
            if not title:
                continue
            date_match = DATE_RE.search(block)
            jobs.append(
                Job(
                    portal=self.name,
                    external_id=job_id,
                    title=title,
                    company=text_of(COMPANY_RE, block),
                    url=url,
                    location=text_of(LOCATION_RE, block),
                    posted_at=date_match.group(1) if date_match else "",
                    description=title,
                )
            )
        return jobs

    def _browser_search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        """Logged in: read the search cards from the rendered page."""
        try:
            chrome = self.ensure_chrome(ctx)
            page = chrome.page()
            page.goto(
                f"{SEARCH}?keywords={query}&location=Indonesia",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            ctx.human.pause(2.0, 3.6)
            collected: dict[str, Job] = {}
            for _ in range(4):
                for item in page.evaluate(CARD_JS) or []:
                    job_id = str(item.get("id") or "")
                    if not job_id or job_id in collected:
                        continue
                    url = item.get("href") or f"https://www.linkedin.com/jobs/view/{job_id}"
                    collected[job_id] = Job(
                        portal=self.name,
                        external_id=job_id,
                        title=str(item.get("title") or ""),
                        company=str(item.get("company") or ""),
                        url=url,
                        location=str(item.get("location") or ""),
                        description=" ".join(
                            str(item.get(key) or "") for key in ("title", "company", "location")
                        ),
                    )
                    if len(collected) >= limit:
                        return list(collected.values())[:limit]
                page.mouse.wheel(0, 900)
                ctx.human.pause(1.2, 2.4)
            return list(collected.values())[:limit]
        except Exception as exc:  # noqa: BLE001 - fall back to the guest endpoint
            ctx.note(f"linkedin: logged-in search failed ({type(exc).__name__}), using guest api")
            return []

    def _detect(self, page) -> dict:
        try:
            controls = page.evaluate(CONTROLS_JS) or []
        except Exception:  # noqa: BLE001 - page may have navigated
            controls = []
        try:
            description = page.evaluate(DESCRIPTION_JS) or ""
        except Exception:  # noqa: BLE001 - description may be in another container
            description = ""
        return classify_application(controls, description)

    def _drop_chrome(self, ctx: Ctx) -> None:
        if ctx.chrome is not None:
            try:
                ctx.chrome.close()
            finally:
                ctx.chrome = None

    def _open_easy_apply(self, page, ctx: Ctx) -> bool:
        locator = page.get_by_role("button", name=EASY_RE)
        if not locator.count():
            locator = page.locator(
                'button[aria-label*="Easy Apply" i], button[aria-label*="lamaran mudah" i]'
            )
        if not locator.count():
            return False
        ctx.human.click(locator.first)
        ctx.human.pause(1.5, 3.0)
        for selector in (
            "#dialog-header",
            '[role="dialog"]',
            ".jobs-easy-apply-modal",
            ".artdeco-modal",
        ):
            try:
                page.wait_for_selector(selector, timeout=6000)
                return True
            except Exception:  # noqa: BLE001 - try the next modal shape
                continue
        return True

    def _resolve_external(self, page, ctx: Ctx, info: dict) -> str:
        target = str(info.get("target") or "")
        if target:
            return target
        locator = page.get_by_role("link", name=EXTERNAL_RE)
        if not locator.count():
            locator = page.get_by_role("button", name=EXTERNAL_RE)
        if not locator.count():
            locator = page.get_by_role("button", name=re.compile(r"^apply$", re.I))
        if not locator.count():
            locator = page.get_by_role("link", name=re.compile(r"^apply$", re.I))
        if not locator.count():
            return ""
        before_pages = list(page.context.pages)
        before_url = page.url
        try:
            ctx.human.click(locator.first)
            page.wait_for_timeout(2500)
        except Exception:  # noqa: BLE001 - the click may open a tab before detaching
            pass
        new_pages = [tab for tab in page.context.pages if tab not in before_pages]
        for tab in new_pages:
            url = decode_redirect(tab.url or "")
            try:
                tab.close()
            except Exception:  # noqa: BLE001 - tab already closed
                pass
            if url:
                return url
        if page.url != before_url:
            return decode_redirect(page.url)
        return ""

    def _route_board(
        self, ctx: Ctx, job: Job, mode: str, letter: str, target: str, name: str
    ) -> Application:
        from ..link import job_from_url
        from ..sessions import portal_session
        from . import PORTALS

        state = portal_session(name).get("state", "no session")
        if state in ("no session", "expired"):
            return Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="failed",
                letter=letter,
                note=f"login required for {name}. Run: lamarin login {name} | target: {target}"[
                    :500
                ],
                evidence={"channel": "external_board", "portal": name, "target": target},
            )
        routed_job = job_from_url(target)
        portal = PORTALS.get(name)
        if routed_job is None or portal is None:
            return Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="manual",
                letter=letter,
                note=f"external {name} application, open manually: {target}"[:500],
                evidence={"channel": "external_board", "portal": name, "target": target},
            )
        routed_job.title = job.title or routed_job.title
        routed_job.company = job.company or routed_job.company
        self._drop_chrome(ctx)
        app = portal.apply(ctx, routed_job, mode, letter)
        app.job_id = job.id
        app.portal = self.name
        app.letter = letter
        app.evidence = {
            **app.evidence,
            "channel": "external_board",
            "portal": name,
            "target": target,
        }
        app.note = f"linkedin external {name}: {app.note}"[:500]
        return app

    def _route_ats(self, ctx: Ctx, job: Job, mode: str, letter: str, target: str) -> Application:
        from . import PORTALS
        from .ats import detect

        board = detect(target)
        if board is None:
            return Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="manual",
                letter=letter,
                note=f"external application, open manually: {target}"[:500],
                evidence={"channel": "external", "target": target},
            )
        routed_job = Job(
            portal="ats",
            external_id=target,
            title=job.title,
            company=job.company,
            url=target,
            location=job.location,
            description=job.description,
            raw={"kind": board.kind, "token": board.token, "via": "linkedin"},
        )
        ats = PORTALS.get("ats")
        if ats is None:
            return Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="failed",
                letter=letter,
                note=f"ats portal unavailable for {target}"[:500],
                evidence={"channel": "external_ats", "ats": board.kind, "target": target},
            )
        self._drop_chrome(ctx)
        app = ats.apply(ctx, routed_job, mode, letter)
        app.job_id = job.id
        app.portal = self.name
        app.letter = letter
        app.evidence = {
            **app.evidence,
            "channel": "external_ats",
            "ats": board.kind,
            "target": target,
        }
        app.note = f"linkedin external {board.kind}: {app.note}"[:500]
        return app

    def route_application(
        self, ctx: Ctx, page, job: Job, mode: str, letter: str
    ) -> tuple[bool, Application | None]:
        info = self._detect(page)
        variant = str(info.get("variant") or "manual")
        job.raw["apply_variant"] = variant
        if variant == "easy_apply":
            try:
                opened = self._open_easy_apply(page, ctx)
            except Exception as exc:  # noqa: BLE001 - record a failed click
                return True, Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="failed",
                    letter=letter,
                    note=f"linkedin easy apply click failed: {type(exc).__name__}: {exc}"[:400],
                    evidence={"channel": "easy_apply"},
                )
            if not opened:
                return True, Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="failed",
                    letter=letter,
                    note="linkedin easy apply button not found",
                    evidence={"channel": "easy_apply"},
                )
            ctx.note("linkedin: Easy Apply modal opened, submit stays with you")
            return True, None
        if variant == "applied":
            return True, Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="manual",
                letter=letter,
                note="linkedin: already applied, not resubmitted",
                evidence={"channel": "applied"},
            )
        if variant == "email":
            address = str(info.get("email") or "")
            cv_path = str(ctx.cfg.profile.cv_path or "")
            try:
                from ..tailor_cv import ensure as ensure_cv

                tailored = ensure_cv(job, ctx.cfg)
                if tailored:
                    cv_path = str(tailored)
            except Exception:  # noqa: BLE001 - the base CV is still usable
                pass
            draft = draft_email_application(job, ctx.cfg, letter, address, cv_path)
            ctx.note(f"linkedin: email application draft saved at {draft}")
            return True, Application(
                job_id=job.id,
                portal=self.name,
                mode=mode,
                status="ready",
                letter=letter,
                note=f"email application ready, send to {address}: {draft}"[:500],
                evidence={"channel": "email", "email": address, "draft": str(draft)},
            )
        if variant == "external":
            channel = str(info.get("channel") or "unknown")
            target = str(info.get("target") or "")
            if not target:
                target = self._resolve_external(page, ctx, info)
            if channel == "ats" and target:
                return True, self._route_ats(ctx, job, mode, letter, target)
            if channel == "board" and target:
                name = str(info.get("portal") or "")
                return True, self._route_board(ctx, job, mode, letter, target, name)
            if not target:
                return True, Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="manual",
                    letter=letter,
                    note=f"linkedin external apply target not resolved; open manually: {job.url}"[
                        :500
                    ],
                    evidence={"channel": "external", "target": ""},
                )
            if target.lower().startswith("mailto:"):
                address = target[7:].split("?")[0]
                draft = draft_email_application(
                    job, ctx.cfg, letter, address, str(ctx.cfg.profile.cv_path or "")
                )
                return True, Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="ready",
                    letter=letter,
                    note=f"email application ready, send to {address}: {draft}"[:500],
                    evidence={"channel": "email", "email": address, "draft": str(draft)},
                )
            job.raw["external_url"] = target
            job.raw["force_assisted"] = True
            ctx.note(f"linkedin: external application page {target}")
            try:
                page.goto(target, wait_until="domcontentloaded", timeout=60000)
                ctx.human.pause(1.5, 3.0)
            except Exception as exc:  # noqa: BLE001 - leave the URL in the note
                return True, Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status="manual",
                    letter=letter,
                    note=f"external page did not open ({type(exc).__name__}): {target}"[:500],
                    evidence={"channel": "external", "target": target},
                )
            # Let the shared form agent click the external site's own Apply button
            # and run on that page.
            return False, None
        return True, Application(
            job_id=job.id,
            portal=self.name,
            mode=mode,
            status="manual",
            letter=letter,
            note=f"linkedin: no Easy Apply or external link found; open manually: {job.url}"[:500],
            evidence={"channel": "manual", "controls": info.get("controls") or []},
        )

    def resolve_mode(self, mode: str) -> str:
        """Keep the requested mode; apply() honours linkedin_auto and variant rules."""
        return mode

    def looks_submitted(self, page) -> bool:
        if super().looks_submitted(page):
            return True
        try:
            text = page.inner_text("body", timeout=3500).lower()[:12000]
        except Exception:  # noqa: BLE001 - the page navigated away
            return False
        markers = (
            "application sent",
            "application was sent",
            "your application was sent",
            "application submitted",
            "lamaran berhasil dikirim",
            "lamaran terkirim",
        )
        if any(marker in text for marker in markers):
            return True
        try:
            button = page.get_by_role(
                "button", name=re.compile(r"^(?:applied|application submitted)$", re.I)
            )
            return bool(button.count())
        except Exception:  # noqa: BLE001 - detached page
            return False

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        if mode == "auto" and not ctx.cfg.apply.linkedin_auto:
            ctx.note("linkedin: auto needs apply.linkedin_auto = true, holding for a human")
            mode = "assisted"
        if mode in ("assisted", "auto"):
            ctx.note("linkedin: opening the job page to detect how to apply")
            return self.browser_apply(ctx, job, mode, letter)
        ctx.note(f"linkedin: opening {job.url} in the browser, the rest is manual")
        chrome = self.ensure_chrome(ctx)
        page = chrome.page()
        page.goto(job.url, wait_until="domcontentloaded", timeout=60000)
        ctx.human.pause(2.0, 4.0)
        return Application(
            job_id=job.id,
            portal=self.name,
            mode="manual",
            status="manual",
            letter=letter,
            note="opened in the browser, submit manually",
        )
