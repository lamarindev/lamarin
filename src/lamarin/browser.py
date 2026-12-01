"""Chrome asli lewat CDP, satu profil per portal.

Alasannya praktis: Jobstreet menolak semua HTTP client (403 dari Cloudflare) dan
Dealls tidak punya endpoint publik. Browser sungguhan juga yang membuat sesi
login tetap hidup antar run, jadi tidak perlu login ulang tiap kali.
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
    """Yang dipakai portal dari browser: buka, ambil halaman, tutup.

    Chrome dan Camoufox dua-duanya memenuhi ini, jadi portal tidak perlu tahu mana
    yang dipakai.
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
    raise BrowserError("Chrome tidak ketemu. Set LAMARIN_CHROME ke path binary Chrome.")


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
        except Exception as exc:  # noqa: BLE001 - chrome belum siap, ulangi
            last = str(exc)
            time.sleep(0.4)
    raise BrowserError(f"DevTools port {port} tidak menjawab dalam {timeout}s: {last}")


class Chrome:
    """Satu instance Chrome per portal, profil persisten di ~/.config/lamarin."""

    def __init__(self, portal: str, port: int | None = None, window: str | None = None) -> None:
        self.portal = portal
        self.profile = paths.profile_dir(portal)
        self.port = port or _free_port()
        # ukuran jendela tidak selalu sama, orang juga tidak selalu maximize
        self.window = window or f"{random.randint(1240, 1440)},{random.randint(860, 1000)}"
        self.proc: subprocess.Popen | None = None
        self._pw = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None

    def start(self):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise BrowserError(
                "Tidak ada display. Jalankan di sesi desktop, "
                "atau pakai xvfb-run untuk mode tanpa layar."
            )
        args = [
            chrome_binary(),
            f"--user-data-dir={self.profile}",
            f"--remote-debugging-port={self.port}",
            "--remote-allow-origins=*",
            # tanpa --disable-blink-features: menyambung lewat CDP saja sudah bikin
            # navigator.webdriver false, sementara flag itu memunculkan banner
            # "unsupported command-line flag" yang kelihatan di layar
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,MediaRouter",
            f"--window-size={self.window}",
            "--lang=id-ID",
        ]
        self.proc = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
        )
        _wait_devtools(self.port)
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}")
        assert browser is not None, "chrome tidak mau tersambung lewat CDP"
        self.browser = browser
        self.context = browser.contexts[0] if browser.contexts else browser.new_context()
        return self.context

    def page(self) -> Page:
        assert self.context is not None, "start() dulu"
        pages = [p for p in self.context.pages if p.url not in ("about:blank", "chrome://newtab/")]
        if pages:
            return pages[0]
        if self.context.pages:
            return self.context.pages[0]
        return self.context.new_page()

    def new_page(self):
        assert self.context is not None, "start() dulu"
        return self.context.new_page()

    def close(self) -> None:
        try:
            if self._pw:
                self._pw.stop()
        except Exception:  # noqa: BLE001 - koneksi sudah mati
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
def session(portal: str) -> Iterator[Chrome]:
    chrome = Chrome(portal)
    try:
        chrome.start()
        yield chrome
    finally:
        chrome.close()


BACKEND_ENV = "LAMARIN_BROWSER"


def backend() -> str:
    """Mesin browser: chrome (default) atau camoufox."""
    from .config import secret

    value = (secret(BACKEND_ENV) or "chrome").strip().lower()
    return value if value in ("chrome", "camoufox") else "chrome"


class CamoufoxSession:
    """Camoufox: Firefox yang sudah ditambal urusan fingerprint.

    Dipakai kalau portal mulai curiga pada Chrome. Sesi tetap disimpan per portal,
    jadi login sekali dan seterusnya.
    """

    def __init__(self, portal: str) -> None:
        self.portal = portal
        self.profile = paths.profile_dir(portal) / "camoufox"
        self.profile.mkdir(parents=True, exist_ok=True)
        self._cm = None
        self.context: BrowserContext | None = None

    def start(self):
        try:
            from camoufox.sync_api import Camoufox  # pyright: ignore[reportMissingImports]
        except ImportError as exc:  # pragma: no cover - dependensi opsional
            raise BrowserError(
                "camoufox belum terpasang. Jalankan: "
                "pip install camoufox && python -m camoufox fetch"
            ) from exc
        self._cm = Camoufox(
            user_data_dir=str(self.profile),
            persistent_context=True,
            headless=False,
            humanize=True,
            # identitas disamakan dengan mesin ini, supaya tidak ada tanda
            # "UA bilang Windows tapi canvas Linux"
            os=["linux"],
            locale=["id-ID", "en-US"],
        )
        self.context = cast("BrowserContext", self._cm.__enter__())
        return self.context

    def page(self) -> Page:
        assert self.context is not None, "start() dulu"
        pages = [p for p in self.context.pages if p.url not in ("about:blank", "about:newtab")]
        if pages:
            return pages[0]
        if self.context.pages:
            return self.context.pages[0]
        return self.context.new_page()

    def new_page(self) -> Page:
        assert self.context is not None, "start() dulu"
        return self.context.new_page()

    def close(self) -> None:
        if self._cm is None:
            return
        try:
            self._cm.__exit__(None, None, None)
        except Exception:  # noqa: BLE001 - proses sudah mati
            pass


def open_browser(portal: str) -> Session:
    """Mesin browser sesuai LAMARIN_BROWSER, dengan profil terpisah per portal."""
    if backend() == "camoufox":
        return CamoufoxSession(portal)
    return Chrome(portal)


def is_login_wall(page) -> bool:
    """Deteksi tembok login, termasuk yang muncul sebagai modal di atas lowongan."""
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

    # modal "apply with an account" ala Kalibrr dan Glints
    try:
        frames = page.locator(
            'iframe[src*="accounts.google"], iframe[src*="oauth"],'
            ' iframe[src*="login"], iframe[src*="signin"]'
        )
        if frames.count():
            return True
    except Exception:  # noqa: BLE001 - frame bisa hilang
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
    except Exception:  # noqa: BLE001 - modal bisa hilang saat diperiksa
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
    except Exception:  # noqa: BLE001 - halaman belum siap
        return False
    return any(marker in body for marker in markers)
