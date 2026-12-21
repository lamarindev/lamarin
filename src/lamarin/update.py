"""Version checks and upgrades.

The rules here exist because an installer that guesses is worse than no installer:
the upgrade goes through whichever tool installed lamarin, nothing personal is
touched, and a failed check says nothing instead of breaking the command that ran.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import __version__, paths

REPO = "lamarindev/lamarin"
REPO_URL = f"https://github.com/{REPO}"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
API_RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=10"
RAW_VERSION = f"https://raw.githubusercontent.com/{REPO}/main/pyproject.toml"
TTL = 24 * 60 * 60
TIMEOUT = 1.5


@dataclass
class Release:
    version: str
    url: str = ""
    notes: str = ""
    source: str = ""


@dataclass
class Install:
    method: str
    detail: str
    command: list[str]


def parse_version(text: str) -> tuple[int, ...]:
    core = (text or "").strip().lstrip("vV").split("-")[0].split("+")[0]
    parts: list[int] = []
    for piece in core.split("."):
        if not piece.isdigit():
            break
        parts.append(int(piece))
    return tuple(parts) or (0,)


def newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def cache_path() -> Path:
    return paths.STATE_DIR / "update.json"


def history_path() -> Path:
    return paths.STATE_DIR / "update.log"


def read_cache() -> dict:
    try:
        return json.loads(cache_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_cache(data: dict) -> None:
    paths.ensure()
    cache_path().write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout, follow_redirects=True)


def fetch_latest(timeout: float = TIMEOUT) -> Release | None:
    """Latest tagged release, or main's version when no release exists yet."""
    headers = {
        "accept": "application/vnd.github+json",
        "user-agent": f"lamarin/{__version__}",
    }
    try:
        with _client(timeout) as client:
            response = client.get(API_LATEST, headers=headers)
            if response.status_code == 200:
                data = response.json()
                tag = str(data.get("tag_name") or "")
                if tag:
                    return Release(
                        tag.lstrip("vV"),
                        str(data.get("html_url") or ""),
                        str(data.get("body") or ""),
                        "release",
                    )
            raw = client.get(RAW_VERSION, headers={"user-agent": headers["user-agent"]})
            if raw.status_code == 200:
                version = tomllib.loads(raw.text)["project"]["version"]
                return Release(str(version), f"{REPO_URL}/releases", "", "pyproject")
    except (httpx.HTTPError, ImportError, KeyError, ValueError, tomllib.TOMLDecodeError, OSError):
        return None
    return None


def fetch_releases(timeout: float = 4.0) -> list[Release]:
    headers = {
        "accept": "application/vnd.github+json",
        "user-agent": f"lamarin/{__version__}",
    }
    try:
        with _client(timeout) as client:
            response = client.get(API_RELEASES, headers=headers)
            if response.status_code != 200:
                return []
            items = response.json()
    except (httpx.HTTPError, ImportError, ValueError, OSError):
        return []
    out = []
    for item in items if isinstance(items, list) else []:
        tag = str(item.get("tag_name") or "").lstrip("vV")
        if tag:
            out.append(
                Release(
                    tag, str(item.get("html_url") or ""), str(item.get("body") or ""), "release"
                )
            )
    return out


def latest_cached(force: bool = False, timeout: float = TIMEOUT) -> Release | None:
    """One request per day at most. A dead network falls back to the last answer."""
    cache = read_cache()
    fresh = time.time() - float(cache.get("checked_at") or 0) < TTL
    if cache.get("latest") and fresh and not force:
        return Release(
            str(cache["latest"]),
            str(cache.get("url") or ""),
            str(cache.get("notes") or ""),
            "cache",
        )
    release = fetch_latest(timeout)
    if release is None:
        if cache.get("latest"):
            return Release(str(cache["latest"]), str(cache.get("url") or ""), "", "cache")
        return None
    write_cache(
        {
            "checked_at": time.time(),
            "latest": release.version,
            "url": release.url,
            "notes": release.notes[:4000],
            "source": release.source,
        }
    )
    return release


def detect_install() -> Install:
    """Which tool owns this copy, so the upgrade uses the same one."""
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        dist = distribution("lamarin")
        base = str(dist.locate_file(""))
        direct = dist.read_text("direct_url.json")
    except (PackageNotFoundError, OSError):
        return Install("unknown", "lamarin is not installed as a package", [])
    editable = False
    checkout = ""
    ref = "main"
    if direct:
        try:
            info = json.loads(direct)
            checkout = str(info.get("url") or "")
            editable = bool((info.get("dir_info") or {}).get("editable"))
            ref = str((info.get("vcs_info") or {}).get("requested_revision") or "main")
        except json.JSONDecodeError:
            pass
    source = f"git+{REPO_URL}@{ref}"
    if editable:
        target = checkout or str(Path(base).resolve())
        return Install("editable", target, ["git", "-C", target, "pull"])
    if "/uv/tools/" in base:
        return Install("uv", base, ["uv", "tool", "install", "--force", source])
    if "/pipx/venvs/" in base:
        return Install("pipx", base, ["pipx", "install", "--force", source])
    return Install("pip", base, [sys.executable, "-m", "pip", "install", "--upgrade", source])


def upgrade(install: Install, version: str) -> tuple[bool, str]:
    command = list(install.command)
    source = f"git+{REPO_URL}@v{version}"
    if install.method in ("uv", "pipx", "pip"):
        command[-1] = source
    elif install.method == "editable":
        return False, (
            "this copy runs from a checkout, so git pull there and restart. nothing was changed."
        )
    if not command:
        return False, "no upgrade command for this install"
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    output = (result.stdout + result.stderr).strip()
    return result.returncode == 0, output[-2000:]


def log_update(before: str, after: str, method: str, ok: bool) -> None:
    paths.ensure()
    line = json.dumps(
        {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "from": before,
            "to": after,
            "method": method,
            "ok": ok,
        },
        ensure_ascii=False,
    )
    with history_path().open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def history(limit: int = 20) -> list[dict]:
    try:
        lines = history_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def running_pid() -> int:
    try:
        return int((paths.STATE_DIR / "running.pid").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def other_instance_running() -> int:
    pid = running_pid()
    if not pid or pid == os.getpid():
        return 0
    try:
        os.kill(pid, 0)
    except OSError:
        return 0
    return pid


def notice() -> str:
    """One line for the end of a command, empty when there is nothing to say."""
    if not sys.stdout.isatty() or os.environ.get("LAMARIN_NO_UPDATE"):
        return ""
    try:
        release = latest_cached()
        if release is None or not newer(release.version, __version__):
            return ""
        return f"v{release.version} is available (you are on {__version__}). run: lamarin update"
    except Exception:  # noqa: BLE001 - a failed update check must never break the command
        return ""


def upgrade_binary() -> str:
    """Version reported by the launcher on PATH, which is what the user will run next."""
    found = shutil.which("lamarin")
    if not found:
        return ""
    try:
        result = subprocess.run(
            [found, "--version"], capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return (result.stdout or "").strip()
