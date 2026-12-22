"""Config at ~/.config/lamarin/config.toml. Never stores credentials:
API keys are read from environment variables whose names are written here."""

from __future__ import annotations

import copy
import os
import tomllib
from dataclasses import MISSING, asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from . import paths


@dataclass
class Profile:
    name: str = ""
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    phone: str = ""
    city: str = ""
    headline: str = ""
    years: float = 0.0
    seniority: str = "junior"
    skills: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=lambda: ["id", "en"])
    salary_floor: int = 0
    remote_ok: bool = True
    cv_path: str = ""
    cv_variants: dict[str, str] = field(default_factory=dict)
    # other files a form may ask for: key is a word from the label, value is the path
    documents: dict[str, str] = field(default_factory=dict)
    highlights: list[str] = field(default_factory=list)
    blacklist: list[str] = field(default_factory=list)

    # used to answer application forms, not for scoring
    country: str = "Indonesia"
    address: str = ""
    postal_code: str = ""
    birth_date: str = ""
    gender: str = ""
    marital_status: str = ""
    education: str = ""
    major: str = ""
    gpa: str = ""
    grad_year: str = ""
    expected_salary: str = ""
    availability: str = "1 bulan"
    relocate: bool = True
    shift_ok: bool = True
    portfolio: str = ""
    linkedin: str = ""
    github: str = ""
    twitter: str = ""
    source: str = ""
    allow_sensitive: bool = False
    answers: dict[str, str] = field(default_factory=dict)
    # per-skill rating overrides for Glints matrices: {"react": "Menengah", "aws": "Dasar"}
    skill_levels: dict[str, str] = field(default_factory=dict)


@dataclass
class Apply:
    default_mode: str = "assisted"
    auto_ack: bool = False
    safe_mode: bool = True
    daily_cap: int = 10
    hourly_cap: int = 4
    session_cap: int = 4
    min_score: int = 55
    quiet_hours: str = "22:00-07:00"
    break_every_min: int = 25
    break_for_min: int = 4
    skip_probability: float = 0.08
    never_submit: bool = True
    auto_fill: bool = True
    check_updates: bool = True
    follow_up_days: int = 7
    # one write always wins: the apply command is the consent for an explicit run.
    submit_on_apply: bool = True
    # LinkedIn Easy Apply stays human-sent by default. Set this true to let an
    # explicit apply run submit the modal without a second click.
    linkedin_auto: bool = False
    # autopilot only sends when every required field is at least this confident
    confident_threshold: float = 0.75
    # read the full posting on boards whose search results only carry a title
    fetch_details: bool = True
    # skip postings the scam detector flags
    scam_block: bool = True
    portals: dict[str, str] = field(default_factory=dict)
    portals_enabled: list[str] = field(
        default_factory=lambda: [
            "kalibrr",
            "glints",
            "dealls",
            "karir",
            "kitalulus",
            "lokerid",
            "techinasia",
            "ats",
        ]
    )


@dataclass
class Ui:
    language: str = "en"


@dataclass
class Autopilot:
    enabled: bool = False
    # cron expression: minute hour day month weekday
    schedule: str = "0 9 * * 1-5"
    daily_budget: int = 10
    approvals: bool = True
    approval_channel: str = "desktop"
    telegram_token_env: str = "TELEGRAM_BOT_TOKEN"
    telegram_chat: str = ""
    notify_command: str = "notify-send"


@dataclass
class Scoring:
    semantic: bool = True
    # hash works offline; api uses the bound provider's embeddings endpoint
    embed_provider: str = "hash"
    embed_model: str = "text-embedding-3-small"
    learn: bool = True


@dataclass
class Captcha:
    solver: str = "none"
    service: str = "2captcha"
    api_key_env: str = "CAPTCHA_API_KEY"
    poll_seconds: float = 8.0


@dataclass
class Browser:
    engine: str = "chrome"
    # rotate_proxy uses proxies round robin, sticky per portal
    proxies: list[str] = field(default_factory=list)
    rotate_proxy: bool = False
    # engine level identity matching; never scripted JS patches
    stealth: bool = True


@dataclass
class Inbox:
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    user: str = ""
    password_env: str = "IMAP_PASSWORD"
    calendar_dir: str = ""


@dataclass
class Ats:
    """Company ATS boards, format `kind:token`."""

    boards: list[str] = field(default_factory=list)
    # companies watched automatically on every search
    watch: list[str] = field(default_factory=list)


@dataclass
class Pacing:
    min_delay: float = 0.8
    max_delay: float = 3.2
    typing_speed: float = 1.0
    scroll_chunks: int = 3
    seed: int = 0


@dataclass
class LLM:
    provider: str = "none"
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    api_key_env: str = "OPENAI_API_KEY"
    temperature: float = 0.7
    max_tokens: int = 700
    timeout: float = 45.0
    letter_words: int = 120
    letter_style: str = ""


@dataclass
class Config:
    profile: Profile = field(default_factory=Profile)
    apply: Apply = field(default_factory=Apply)
    pacing: Pacing = field(default_factory=Pacing)
    llm: LLM = field(default_factory=LLM)
    ats: Ats = field(default_factory=Ats)
    ui: Ui = field(default_factory=Ui)
    autopilot: Autopilot = field(default_factory=Autopilot)
    scoring: Scoring = field(default_factory=Scoring)
    captcha: Captcha = field(default_factory=Captcha)
    browser: Browser = field(default_factory=Browser)
    inbox: Inbox = field(default_factory=Inbox)
    path: Path = field(default=paths.CONFIG_FILE, repr=False, compare=False)

    @property
    def portal_mode(self) -> dict[str, str]:
        """Effective mode per portal: config override, the rest default_mode."""
        base = {p: self.apply.default_mode for p in self.apply.portals_enabled}
        base.update(self.apply.portals)
        return base


def _fmt(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_fmt(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_fmt(str(k))} = {_fmt(v)}" for k, v in value.items()) + " }"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _merge(cls, data: dict) -> Any:
    known = {f.name: f for f in fields(cls)}
    kwargs = {}
    for key, value in data.items():
        if key not in known:
            continue
        factory = known[key].default_factory
        current = factory() if factory is not MISSING else None
        if isinstance(current, list) and isinstance(value, list):
            kwargs[key] = list(value)
        elif isinstance(current, dict) and isinstance(value, dict):
            kwargs[key] = dict(value)
        else:
            kwargs[key] = value
    return cls(**kwargs)


def load(path: Path | None = None) -> Config:
    target = path or paths.CONFIG_FILE
    cfg = Config(path=target)
    if not target.exists():
        return cfg
    data = tomllib.loads(target.read_text(encoding="utf-8"))
    for section in SECTIONS:
        if section in data:
            setattr(cfg, section, _merge(type(getattr(cfg, section)), data[section]))
    return cfg


SECTIONS = (
    "profile",
    "apply",
    "pacing",
    "llm",
    "ats",
    "ui",
    "autopilot",
    "scoring",
    "captcha",
    "browser",
    "inbox",
)


def save(cfg: Config, path: Path | None = None) -> Path:
    target = path or cfg.path
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# written by lamarin, credentials are never stored here", ""]
    for section in SECTIONS:
        lines.append(f"[{section}]")
        for key, value in asdict(getattr(cfg, section)).items():
            lines.append(f"{key} = {_fmt(value)}")
        lines.append("")
    target.write_text("\n".join(lines), encoding="utf-8")
    target.chmod(0o600)
    return target


def secrets() -> dict[str, str]:
    """Read ~/.config/lamarin/secrets.env as KEY=VALUE, used when the
    environment does not provide them."""
    found: dict[str, str] = {}
    if not paths.SECRETS_FILE.exists():
        return found
    for line in paths.SECRETS_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        found[key.strip()] = value.strip().strip('"').strip("'")
    return found


def secret(name: str) -> str:
    return os.environ.get(name) or secrets().get(name, "")


def secret_source(name: str) -> str:
    """Where a key comes from, without ever returning the key itself."""
    if not name:
        return ""
    if os.environ.get(name):
        return "environment"
    return "secrets.env" if secrets().get(name) else ""


def set_secret(name: str, value: str) -> Path:
    """Write one key into secrets.env, replacing the old line and keeping the rest."""
    paths.ensure_secrets()
    entry = f"{name}={value}"
    lines = paths.SECRETS_FILE.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith(f"{name}="):
            lines[index] = entry
            break
    else:
        lines.append(entry)
    paths.SECRETS_FILE.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    paths.SECRETS_FILE.chmod(0o600)
    return paths.SECRETS_FILE


def soft_copy(cfg: Config) -> Config:
    return copy.deepcopy(cfg)


def load_merged(path: Path | None = None, **overrides: Any) -> Config:
    cfg = load(path)
    for key, value in overrides.items():
        if value is None:
            continue
        if "." in key:
            section, _, attr = key.partition(".")
            setattr(getattr(cfg, section), attr, value)
        else:
            setattr(cfg, key, value)
    return cfg
