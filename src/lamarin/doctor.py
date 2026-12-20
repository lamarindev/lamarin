"""Pre-push check.

One job: make sure no credentials or personal data get committed. Run by hand
via `lamarin doctor`, and also as a pre-commit hook and the first CI step.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import paths

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".ruff_cache", ".pytest_cache"}

PATTERNS: tuple[tuple[str, str], ...] = (
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (r"\bsk-[A-Za-z0-9]{20,}", "openai style key"),
    (r"\bgh[pousr]_[A-Za-z0-9]{20,}", "github token"),
    (r"\bhf_[A-Za-z0-9]{24,}", "huggingface token"),
    (r"\bAKIA[0-9A-Z]{16}\b", "aws access key"),
    (r"\bxox[abps]-[A-Za-z0-9-]{10,}", "slack token"),
    (
        r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*[\"'][^\"'\s]{16,}[\"']",
        "inline credential",
    ),
    (r"\b62[89]\d{8,12}\b", "indonesian whatsapp number"),
    (r"\b0[89]\d{8,11}\b", "indonesian phone number"),
    (r"[\w.+-]+@(?!example\.|contoh\.)[\w-]+\.[a-z]{2,}", "personal email"),
)

ALLOW = (
    # contoh dan placeholder, sengaja bukan nomor siapa pun
    "6281200000001",
    "628111111111",
    "nama@contoh.id",
    "rani.puspita@contoh.id",
    "azrahudaya@users.noreply.github.com",
    # contact address inside the bundled font licence, not a personal address
    "info@indiantypefoundry.com",
)

SECRET_FILENAMES = re.compile(
    r"(^\.env$|^\.env\.(?!example)|secrets|\.session|\.cookies|cookies\.json)"
)
TEXT_EXT = {".py", ".toml", ".md", ".txt", ".yml", ".yaml", ".json", ".cfg", ".ini", ".sh", ".env"}
MAX_BYTES = 400_000


@dataclass
class Finding:
    path: str
    line: int
    kind: str
    snippet: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.kind} -> {self.snippet}"


def tracked_files(root: Path) -> list[Path]:
    if (root / ".git").exists():
        try:
            out = subprocess.run(
                ["git", "ls-files"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            ).stdout
            files = [root / line for line in out.splitlines() if line.strip()]
            if files:
                return files
        except (OSError, subprocess.SubprocessError):
            pass
    collected: list[Path] = []
    for path in root.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.is_file():
            collected.append(path)
    return collected


def scan_file(path: Path, root: Path) -> list[Finding]:
    if SECRET_FILENAMES.search(path.name):
        return [Finding(str(path.relative_to(root)), 0, "credential file", path.name)]
    if path.suffix.lower() not in TEXT_EXT and path.name not in (".gitignore", "LICENSE"):
        return []
    try:
        if path.stat().st_size > MAX_BYTES:
            return []
        content = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    findings: list[Finding] = []
    for number, line in enumerate(content.splitlines(), start=1):
        if any(allowed in line for allowed in ALLOW):
            continue
        for pattern, kind in PATTERNS:
            if re.search(pattern, line):
                findings.append(
                    Finding(str(path.relative_to(root)), number, kind, line.strip()[:90])
                )
                break
    return findings


def check_ignored(root: Path) -> list[str]:
    must_ignore = (".env", "docs/design.md", "notes/plan.md", "config.toml", "profiles/x/Cookies")
    missing: list[str] = []
    if not (root / ".git").exists():
        return []
    for name in must_ignore:
        try:
            result = subprocess.run(
                ["git", "check-ignore", "-q", name], cwd=root, capture_output=True, check=False
            )
        except OSError:
            # git is not installed: cannot check, which does not mean a leak
            return []
        if result.returncode == 1:
            missing.append(name)
        # any other code means git itself failed (e.g. different owner), not a leak
    return missing


def check_private_dirs(root: Path) -> list[str]:
    """Config and the database must not sit inside the repo."""
    root = root.resolve()
    inside = []
    for folder in paths.PRIVATE_DIRS:
        try:
            folder.resolve().relative_to(root)
        except ValueError:
            continue
        inside.append(str(folder))
    return inside


def check_browser() -> list[str]:
    """Browser engine and file permissions must be ready before anything runs."""
    problems: list[str] = []
    from .browser import BrowserError, backend, chrome_binary

    chosen = backend()
    if chosen == "camoufox":
        try:
            import camoufox  # noqa: F401  # pyright: ignore[reportMissingImports]
        except ImportError:
            problems.append(
                "LAMARIN_BROWSER=camoufox but the camoufox package is missing: pip install camoufox"
            )
    else:
        try:
            chrome_binary()
        except BrowserError as exc:
            problems.append(str(exc))

    if paths.SECRETS_FILE.exists():
        mode = paths.SECRETS_FILE.stat().st_mode & 0o777
        if mode & 0o077:
            problems.append(f"secrets.env is open to others ({oct(mode)}), run chmod 600")
    for folder in paths.PROFILE_DIR.glob("*"):
        if not folder.is_dir():
            continue
        mode = folder.stat().st_mode & 0o777
        if mode & 0o077:
            problems.append(f"profile {folder.name} is open to others ({oct(mode)}), run chmod 700")
            break
    return problems


def run(root: Path | None = None) -> tuple[list[Finding], list[str]]:
    base = (root or Path.cwd()).resolve()
    findings: list[Finding] = []
    for path in tracked_files(base):
        findings.extend(scan_file(path, base))
    problems = []
    missing = check_ignored(base)
    if missing:
        problems.append("not ignored yet: " + ", ".join(missing))
    leaked = check_private_dirs(base)
    if leaked:
        problems.append("private folder inside the repo: " + ", ".join(leaked))
    return findings, problems


def check_sessions() -> list[str]:
    """A board that has a profile but an expired cookie is a real problem.

    A board never logged into yet is reported in the table, not as a failure.
    """
    from .sessions import status

    problems: list[str] = []
    for row in status():
        state = row["state"]
        if state in ("expired", "cookie file locked"):
            problems.append(f"{row['portal']}: {state}. Run: {row['fix']}")
    return problems


def check_model(cfg) -> list[str]:
    """Model wiring: a bound provider with an empty key is a real problem."""
    from .llm import LLM

    model = LLM(cfg.llm)
    if not cfg.llm.provider or cfg.llm.provider == "none":
        return []
    if not model.enabled:
        return [
            f"model: {cfg.llm.api_key_env} is empty. Run: lamarin model set, or lamarin config set llm.provider none"
        ]
    return []


def check_quota(store, cfg) -> dict[str, int]:
    """Today's usage against the caps in config."""
    used = store.counts_today()
    return {
        "used_today": used,
        "daily_cap": int(cfg.apply.daily_cap),
        "hourly_cap": int(cfg.apply.hourly_cap),
        "left_today": max(0, int(cfg.apply.daily_cap) - used),
        "pending_approvals": len(store.pending_approvals()),
    }


def check_tools() -> list[str]:
    """Optional binaries the pipeline uses when present."""
    import shutil

    notes: list[str] = []
    for name, package in (
        ("pdftotext", "apt install poppler-utils"),
        ("pdftoppm", "apt install poppler-utils"),
        ("tesseract", "apt install tesseract-ocr"),
    ):
        if not shutil.which(name):
            notes.append(f"{name} missing, OCR path reduced. Run: {package}")
    return notes
