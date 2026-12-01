"""Chrome asli lewat CDP, satu profil per portal.

Alasannya praktis: Jobstreet menolak semua HTTP client (403 dari Cloudflare) dan
Dealls tidak punya endpoint publik. Browser sungguhan juga yang membuat sesi
login tetap hidup antar run, jadi tidak perlu login ulang tiap kali.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import paths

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

    def __init__(self, portal: str, port: int | None = None, window: str = "1280,900") -> None:
        self.portal = portal
        self.profile = paths.profile_dir(portal)
        self.port = port or _free_port()
        self.window = window
        self.proc: subprocess.Popen | None = None
        self._pw = None
        self.browser = None
        self.context = None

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
            "--disable-blink-features=AutomationControlled",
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
        self.browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}")
        self.context = (
            self.browser.contexts[0] if self.browser.contexts else self.browser.new_context()
        )
        return self.context

    def page(self):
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


def is_login_wall(page) -> bool:
    url = (page.url or "").lower()
    if any(token in url for token in ("/login", "/signin", "/masuk", "/auth")):
        return True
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
