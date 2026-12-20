"""Real Chrome over CDP, one profile per portal.

The reason is practical: Jobstreet rejects every HTTP client (403 from
Cloudflare) and Dealls has no public endpoint. A real browser is also what keeps
the login session alive between runs, so there is no need to log in every time.
"""

from __future__ import annotations

import json
import os
import random
import re
import socket
import subprocess
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from . import paths

if TYPE_CHECKING:  # pragma: no cover
    from playwright.sync_api import Browser, BrowserContext, Page


class Session(Protocol):
    """What the portals use from the browser: open, get a page, close.

    Chrome and Camoufox both satisfy this, so a portal does not need to know
    which one is in use.
    """

    portal: str
    profile: Path

    def start(self) -> BrowserContext | None: ...

    def page(self) -> Page: ...

    def new_page(self) -> Page: ...

    def close(self) -> None: ...


CHROME_CANDIDATES = (
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/snap/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)


class BrowserError(RuntimeError):
    pass


def chrome_binary() -> str:
    override = os.environ.get("LAMARIN_CHROME")
    if override and Path(override).exists():
        return override
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    raise BrowserError("Chrome not found. Set LAMARIN_CHROME to the Chrome binary path.")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_devtools(port: int, timeout: float = 25.0) -> str:
    endpoint = f"http://127.0.0.1:{port}/json/version"
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(endpoint, timeout=2) as response:
                payload = json.loads(response.read().decode())
                return payload.get("webSocketDebuggerUrl", endpoint)
        except Exception as exc:  # noqa: BLE001 - chrome is not ready yet, retry
            last = str(exc)
            time.sleep(0.4)
    raise BrowserError(f"DevTools port {port} did not answer within {timeout}s: {last}")


class Chrome:
    """One Chrome instance per portal, persistent profile in ~/.config/lamarin."""

    def __init__(
        self, portal: str, port: int | None = None, window: str | None = None, proxy: str = ""
    ) -> None:
        self.portal = portal
        self.profile = paths.profile_dir(portal)
        self.proxy = proxy
        self.port = port or _free_port()
        # window size is not always the same, people do not always maximize either
        self.window = window or f"{random.randint(1240, 1440)},{random.randint(860, 1000)}"
        self.proc: subprocess.Popen | None = None
        self._pw = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None

    def start(self):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise BrowserError(
                "No display. Run this in a desktop session, or use xvfb-run for headless mode."
            )
        args = [
            chrome_binary(),
            f"--user-data-dir={self.profile}",
            f"--remote-debugging-port={self.port}",
            "--remote-allow-origins=*",
            # no --disable-blink-features: connecting over CDP already makes
            # navigator.webdriver false, while that flag raises an
            # "unsupported command-line flag" banner that shows on screen
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,MediaRouter",
            f"--window-size={self.window}",
            "--lang=id-ID",
        ]
        if self.proxy:
            args.append(f"--proxy-server={self.proxy}")
        self.proc = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
        )
        _wait_devtools(self.port)
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}")
        assert browser is not None, "chrome would not connect over CDP"
        self.browser = browser
        self.context = browser.contexts[0] if browser.contexts else browser.new_context()
        return self.context

    def page(self) -> Page:
        assert self.context is not None, "call start() first"
        pages = [p for p in self.context.pages if p.url not in ("about:blank", "chrome://newtab/")]
        if pages:
            return pages[0]
        if self.context.pages:
            return self.context.pages[0]
        return self.context.new_page()

    def new_page(self):
        assert self.context is not None, "call start() first"
        return self.context.new_page()

    def close(self) -> None:
        try:
            if self._pw:
                self._pw.stop()
        except Exception:  # noqa: BLE001 - the connection is already dead
            pass
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def __enter__(self) -> Chrome:
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


@contextmanager
def session(portal: str) -> Iterator[Session]:
    chrome = open_browser(portal)
    try:
        chrome.start()
        yield chrome
    finally:
        chrome.close()


BACKEND_ENV = "LAMARIN_BROWSER"


def backend() -> str:
    """Browser engine: chrome (default) or camoufox. Env wins over config."""
    from .config import load, secret

    value = (secret(BACKEND_ENV) or "").strip().lower()
    if not value:
        try:
            value = (load().browser.engine or "chrome").strip().lower()
        except Exception:  # noqa: BLE001 - a broken config should not block a browser
            value = "chrome"
    return value if value in ("chrome", "camoufox") else "chrome"


class CamoufoxSession:
    """Camoufox: Firefox with the fingerprint patched.

    Used when a portal starts to suspect Chrome. The session is still kept per
    portal, so you log in once and that is it.
    """

    def __init__(self, portal: str, proxy: str = "") -> None:
        self.portal = portal
        self.proxy = proxy
        self.profile = paths.profile_dir(portal) / "camoufox"
        self.profile.mkdir(parents=True, exist_ok=True)
        self._cm = None
        self.context: BrowserContext | None = None

    def start(self):
        try:
            from camoufox.sync_api import Camoufox  # pyright: ignore[reportMissingImports]
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise BrowserError(
                "camoufox is not installed. Run: pip install camoufox && python -m camoufox fetch"
            ) from exc
        options: dict = {
            "user_data_dir": str(self.profile),
            "persistent_context": True,
            "headless": False,
            "humanize": True,
            # identity matched to this machine, so there is no sign of
            # "UA says Windows but the canvas is Linux"
            "os": ["linux"],
            "locale": ["id-ID", "en-US"],
        }
        if self.proxy:
            options["proxy"] = {"server": self.proxy}
        self._cm = Camoufox(**options)
        self.context = cast("BrowserContext", self._cm.__enter__())
        return self.context

    def page(self) -> Page:
        assert self.context is not None, "call start() first"
        pages = [p for p in self.context.pages if p.url not in ("about:blank", "about:newtab")]
        if pages:
            return pages[0]
        if self.context.pages:
            return self.context.pages[0]
        return self.context.new_page()

    def new_page(self) -> Page:
        assert self.context is not None, "call start() first"
        return self.context.new_page()

    def close(self) -> None:
        if self._cm is None:
            return
        try:
            self._cm.__exit__(None, None, None)
        except Exception:  # noqa: BLE001 - the process is already dead
            pass


def open_browser(portal: str) -> Session:
    """Browser engine from LAMARIN_BROWSER, with a separate profile per portal.

    The proxy, when configured, stays the same for a portal so the login session
    keeps one address.
    """
    from . import proxy as proxy_mod
    from .config import load

    try:
        cfg = load()
    except Exception:  # noqa: BLE001 - browser still works with defaults
        cfg = None
    chosen = proxy_mod.pick(cfg, portal) if cfg is not None else ""
    if backend() == "camoufox":
        return CamoufoxSession(portal, proxy=chosen)
    return Chrome(portal, proxy=chosen)


def is_login_wall(page) -> bool:
    """Detect a login wall, including the ones shown as a modal over a job posting."""
    url = (page.url or "").lower()
    if any(
        token in url
        for token in (
            "/login",
            "/signin",
            "/sign-in",
            "/masuk",
            "/auth",
            "/sso",
            "accounts.google",
            "appleid.",
            "login.microsoftonline",
            "facebook.com/login",
        )
    ):
        return True

    # "apply with an account" modal, the Kalibrr and Glints style
    try:
        frames = page.locator(
            'iframe[src*="accounts.google"], iframe[src*="oauth"],'
            ' iframe[src*="login"], iframe[src*="signin"]'
        )
        if frames.count():
            return True
    except Exception:  # noqa: BLE001 - the frame may disappear
        pass

    try:
        dialogs = page.locator('[role="dialog"], [class*="modal" i], [class*="Modal"]')
        for position in range(min(dialogs.count(), 4)):
            box = dialogs.nth(position)
            if not box.is_visible(timeout=300):
                continue
            text = (box.inner_text(timeout=1000) or "").lower()[:600]
            if re.search(r"account|akun|masuk|login|sign up|daftar|log in", text):
                return True
    except Exception:  # noqa: BLE001 - the modal may disappear while checked
        pass

    markers = (
        "masuk untuk",
        "log in to",
        "sign in to",
        "verify you are human",
        "unusual activity",
        "captcha",
    )
    body = ""
    try:
        body = page.inner_text("body", timeout=3000).lower()[:4000]
    except Exception:  # noqa: BLE001 - the page is not ready yet
        return False
    return any(marker in body for marker in markers)
