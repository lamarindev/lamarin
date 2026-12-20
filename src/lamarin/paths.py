"""File locations for lamarin. All state is written outside the repo, that is the main
defence so nothing ends up on GitHub."""

from __future__ import annotations

import os
from pathlib import Path

APP = "lamarin"


def _xdg(env: str, fallback: str) -> Path:
    raw = os.environ.get(env)
    return Path(raw).expanduser() if raw else Path.home() / fallback


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config") / APP
DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / APP
STATE_DIR = _xdg("XDG_STATE_HOME", ".local/state") / APP

CONFIG_FILE = CONFIG_DIR / "config.toml"
SECRETS_FILE = CONFIG_DIR / "secrets.env"
PROFILE_DIR = CONFIG_DIR / "profiles"
DB_FILE = DATA_DIR / "lamarin.db"
LETTER_DIR = DATA_DIR / "letters"
LOG_FILE = STATE_DIR / "lamarin.log"
RATE_FILE = STATE_DIR / "rate.json"

PRIVATE_DIRS = (CONFIG_DIR, DATA_DIR, STATE_DIR)


def ensure() -> None:
    for d in (CONFIG_DIR, DATA_DIR, STATE_DIR, PROFILE_DIR, LETTER_DIR, DATA_DIR / "cvs"):
        d.mkdir(parents=True, exist_ok=True)
        d.chmod(0o700)
    if SECRETS_FILE.exists():
        SECRETS_FILE.chmod(0o600)


SECRETS_TEMPLATE = """# lamarin secret variables. chmod 600, never committed to the repo.
# OPENAI_API_KEY=
# LAMARIN_BROWSER=chrome
# LAMARIN_CHROME=/usr/bin/google-chrome
"""


def ensure_secrets() -> Path:
    """Create the secrets.env template if missing, so its contents are clear."""
    ensure()
    if not SECRETS_FILE.exists():
        SECRETS_FILE.write_text(SECRETS_TEMPLATE, encoding="utf-8")
        SECRETS_FILE.chmod(0o600)
    return SECRETS_FILE


def profile_dir(portal: str) -> Path:
    d = PROFILE_DIR / portal
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)
    return d


def runner_lock() -> Path:
    return STATE_DIR / "running.pid"
