"""lamarin CLI.

Every command does one job. If you need something more involved, chain them
yourself: search first, look, then apply.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import NoReturn

import typer
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from . import __version__, cvcheck, daily, paths, providers
from . import autopilot as autopilot_mod
from . import doctor as doctor_mod
from . import insights as insights_mod
from . import prep as prep_mod
from . import sessions as sessions_mod
from . import update as update_mod
from .answers import normalise, resolve
from .config import Config, load, save, secret_source, set_secret
from .human import Rate
from .llm import LLM
from .models import STATUSES
from .portals import PORTALS
from .portals.ats import SUPPORTED as ATS_KINDS
from .portals.ats import parse_board
from .report import apps_table, console, export_csv, jobs_table, panel_html
from .runner import DEFAULT_PORTALS, Runner
from .store import Store
from .tailor import save_letter, write_letter

_OPENED_TUI = False


def _after_command(*_args: object, **_kwargs: object) -> None:
    """One dim line when a newer release exists. Never on a pipe, never in JSON."""
    if _OPENED_TUI or os.environ.get("LAMARIN_NO_UPDATE"):
        return
    argv = sys.argv[1:]
    if "--json" in argv or "--version" in argv:
        return
    if any(arg in ("update", "changelog", "serve") for arg in argv):
        return
    if len(argv) >= 2 and argv[0] == "model":
        return
    if not load().apply.check_updates:
        return
    line = update_mod.notice()
    if line:
        console.print(f"[dim]{line}[/]")


app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    result_callback=_after_command,
    help="Apply for jobs from the terminal. No arguments: opens the TUI.",
)
config_app = typer.Typer(no_args_is_help=True, help="Config in ~/.config/lamarin.")
app.add_typer(config_app, name="config")
ats_app = typer.Typer(
    no_args_is_help=True, help="Company ATS boards (Greenhouse, Lever, Ashby, Workday)."
)
app.add_typer(ats_app, name="ats")
answer_app = typer.Typer(no_args_is_help=True, help="Answer bank for application form questions.")
app.add_typer(answer_app, name="answer")
model_app = typer.Typer(
    no_args_is_help=True, help="The model that writes letters and answers form questions."
)
app.add_typer(model_app, name="model")
approvals_app = typer.Typer(no_args_is_help=True, help="Applications waiting for your yes.")
app.add_typer(approvals_app, name="approvals")
autopilot_app = typer.Typer(no_args_is_help=True, help="Scheduled runs, kill switch, resume.")
app.add_typer(autopilot_app, name="autopilot")
inbox_app = typer.Typer(no_args_is_help=True, help="Read replies and update statuses.")
app.add_typer(inbox_app, name="inbox")

HOME = {
    "kalibrr": "https://www.kalibrr.com/",
    "glints": "https://glints.com/id",
    "dealls": "https://dealls.com/",
    "jobstreet": "https://id.jobstreet.com/",
    "linkedin": "https://www.linkedin.com/login",
    "karir": "https://karir.com/",
    "kitalulus": "https://www.kitalulus.com/",
    "lokerid": "https://www.loker.id/",
    "techinasia": "https://www.techinasia.com/jobs",
    "indeed": "https://id.indeed.com/",
}

LOGIN_ORDER = (
    "kalibrr",
    "glints",
    "dealls",
    "karir",
    "kitalulus",
    "lokerid",
    "techinasia",
    "jobstreet",
    "linkedin",
)


def _send_mode(cfg, mode: str = "", submit: bool = False, assist: bool = False) -> str:
    """An explicit apply sends; only --assist or submit_on_apply=false holds it."""
    send = bool(submit or (cfg.apply.submit_on_apply and not assist))
    cfg.apply.never_submit = not send
    if send:
        cfg.apply.auto_ack = True
    return mode or ("auto" if send else "assisted")


def _fail(message: str, command: str) -> NoReturn:
    """Every error ends with one command that fixes it."""
    console.print(f"[red]{message}[/]")
    if command:
        console.print(f"fix: [bold]{command}[/]")
    raise typer.Exit(code=1)


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", "-V", help="Print the version and exit."),
) -> None:
    """Without a subcommand, lamarin opens the TUI. In a pipe or cron, it prints help."""
    if version:
        console.print(f"lamarin v{__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is not None:
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        console.print(ctx.get_help())
        raise typer.Exit()
    from .tui import run

    global _OPENED_TUI
    _OPENED_TUI = True
    run()


@app.command()
def tui() -> None:
    """Open the colour TUI, the same as running lamarin without arguments."""
    from .tui import run

    run()


def _runner() -> Runner:
    return Runner(load(), Store())


PROFILE_ROWS = (
    "name",
    "email",
    "phone",
    "city",
    "headline",
    "years",
    "seniority",
    "education",
    "major",
    "gpa",
    "grad_year",
    "skills",
    "roles",
    "linkedin",
    "github",
    "cv_path",
)


def show_profile(cfg: Config, title: str = "profile", confidence: dict | None = None) -> None:
    """One table with the fields a form actually asks about."""
    table = Table(header_style="bold", title=title)
    table.add_column("field", width=14)
    table.add_column("value", max_width=52)
    table.add_column("sure", width=6, justify="right")
    for key in PROFILE_ROWS:
        value = getattr(cfg.profile, key, "")
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        score = ""
        if confidence and key in confidence:
            score = f"{confidence[key]:.2f}"
            if confidence[key] < 0.75:
                score = f"[yellow]{score}[/]"
        table.add_row(key, str(value) if str(value).strip() else "[dim]empty[/]", score)
    console.print(table)


def fill_from_cv(cfg: Config, cv: str = "", overwrite: bool = False, ask: bool = False) -> int:
    """Read a CV and put what it finds into the profile. Returns how many fields landed."""
    from .cv import CvError, apply_profile, extract_text, find_cv, parse

    path = (
        Path(cv).expanduser()
        if cv
        else Path(cfg.profile.cv_path).expanduser()
        if cfg.profile.cv_path
        else find_cv()
    )
    if path is None or not str(path).strip():
        raise CvError(
            "no CV found. Point at one: lamarin init --cv ~/Downloads/cv.pdf, "
            "or fill it in by hand: lamarin init --manual"
        )
    text = extract_text(path)
    result = parse(text)
    cfg.profile.cv_path = str(path.resolve())
    filled = apply_profile(cfg.profile, result, overwrite=overwrite)
    save(cfg)
    paths.ensure_secrets()
    show_profile(cfg, title=f"read from {path.name}", confidence=result.confidence)
    if result.low_confidence():
        console.print(
            "[yellow]asked once[/]: fields the CV parser is unsure about: "
            + ", ".join(result.low_confidence())
        )
        if ask and sys.stdin.isatty():
            for key in result.low_confidence():
                if not hasattr(cfg.profile, key):
                    continue
                current = getattr(cfg.profile, key)
                shown = (
                    ", ".join(str(v) for v in current)
                    if isinstance(current, list)
                    else str(current)
                )
                answer = typer.prompt(
                    f"{key} (enter keeps '{shown[:40]}')", default="", show_default=False
                ).strip()
                if not answer:
                    continue
                if isinstance(current, list):
                    setattr(cfg.profile, key, _split(answer))
                elif isinstance(current, float):
                    try:
                        setattr(cfg.profile, key, float(answer))
                    except ValueError:
                        continue
                else:
                    setattr(cfg.profile, key, answer)
            save(cfg)
    if result.missing:
        console.print(f"[yellow]not found[/]: {', '.join(result.missing)}")
        console.print("patch one later: [bold]lamarin config set profile.phone 0812...[/]")
    console.print(f"{len(filled)} fields filled from the CV.")
    return len(filled)


@app.command()
def cv(
    path: str = typer.Option("", "--path", "-p", help="CV file to read."),
    overwrite: bool = typer.Option(
        False, "--overwrite", help="Replace fields that already have a value."
    ),
) -> None:
    """Read the CV again and show what it gives. Nothing is guessed."""
    from .cv import CvError

    cfg = load()
    try:
        fill_from_cv(cfg, path, overwrite=overwrite)
    except CvError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1) from exc


@app.command()
def init(
    force: bool = typer.Option(False, "--force", "-f", help="Overwrite the existing config."),
    nama: str = typer.Option("", "--name", help="Quick fill: full name."),
    email: str = typer.Option("", "--email", help="Quick fill: email."),
    phone: str = typer.Option("", "--phone", help="Quick fill: phone/WhatsApp number."),
    kota: str = typer.Option("", "--city", help="Quick fill: city of residence."),
    skill: str = typer.Option("", "--skill", help="Quick fill: skills, comma separated."),
    cv: str = typer.Option("", "--cv", help="CV to read. Default: search common folders."),
    cepat: bool = typer.Option(False, "--quick", help="Use the given values, no questions."),
    manual: bool = typer.Option(False, "--manual", help="Answer one question at a time."),
) -> None:
    """Read your CV and fill the profile from it.

    `lamarin init` on its own finds a CV in Downloads/Documents/Desktop, extracts what it
    can, and shows the result. Nothing is typed twice, and nothing is guessed: whatever it
    could not read is listed, with the one command that fixes it.
    """
    paths.ensure()
    cfg = load()
    if cfg.profile.name and not force:
        console.print(
            f"[yellow]config already exists[/] for {cfg.profile.name}. "
            "Use --force to fill it again."
        )
        raise typer.Exit()
    isi_cepat = any((nama, email, phone, kota, skill, cepat))
    if manual:
        if not sys.stdin.isatty():
            console.print("[red]--manual butuh terminal untuk tanya jawab[/]")
            raise typer.Exit(code=2)
    elif isi_cepat:
        profile = cfg.profile
        profile.name = nama or profile.name
        profile.email = email or profile.email
        profile.phone = phone or profile.phone
        profile.city = kota or profile.city
        profile.skills = _split(skill) or profile.skills
        profile.cv_path = cv or profile.cv_path
        profile.locations = profile.locations or ([profile.city] if profile.city else [])
        save(cfg)
        paths.ensure_secrets()
        console.print(Panel.fit(f"config: {paths.CONFIG_FILE}\nnama: {profile.name or 'kosong'}"))
        console.print(
            'lanjut: [bold]lamarin login kalibrr[/], lalu [bold]lamarin search "backend"[/]'
        )
        return
    else:
        from .cv import CvError

        try:
            fill_from_cv(cfg, cv)
        except CvError as exc:
            console.print(f"[red]{exc}[/]")
            raise typer.Exit(code=2) from exc
        _maybe_bind_model(cfg)
        console.print('next: [bold]lamarin[/] for the TUI, or [bold]lamarin search "backend"[/]')
        return
    profile = cfg.profile
    profile.name = typer.prompt("Full name")
    profile.email = typer.prompt("Email", default=profile.email or "")
    profile.phone = typer.prompt("Phone/WhatsApp number", default=profile.phone or "")
    profile.city = typer.prompt("City of residence", default=profile.city or "")
    profile.headline = typer.prompt("Short headline", default=profile.headline or "")
    profile.years = float(typer.prompt("Experience (years)", default=str(profile.years or 1)))
    profile.seniority = typer.prompt("Level (intern/junior/mid/senior)", default=profile.seniority)
    profile.skills = _split(
        typer.prompt("Skills, comma separated", default=", ".join(profile.skills) or "python, sql")
    )
    profile.roles = _split(
        typer.prompt(
            "Roles you want, comma separated",
            default=", ".join(profile.roles) or "backend, data analyst",
        )
    )
    profile.locations = _split(
        typer.prompt(
            "Locations you want, comma separated",
            default=", ".join(profile.locations) or profile.city,
        )
    )
    profile.salary_floor = int(
        typer.prompt(
            "Minimum salary (millions per month, 0 if flexible)", default=str(profile.salary_floor)
        )
    )
    profile.cv_path = typer.prompt("Path to CV PDF", default=profile.cv_path or "")
    profile.country = typer.prompt("Country", default=profile.country)
    profile.birth_date = typer.prompt(
        "Birth date YYYY-MM-DD (leave empty to skip auto-fill)",
        default=profile.birth_date,
    )
    profile.gender = typer.prompt("Gender (L/P, leave empty to skip)", default=profile.gender)
    profile.education = typer.prompt("Last education", default=profile.education or "S1")
    profile.major = typer.prompt("Major", default=profile.major)
    profile.gpa = typer.prompt("GPA", default=profile.gpa)
    profile.grad_year = typer.prompt("Graduation year", default=profile.grad_year)
    profile.expected_salary = typer.prompt(
        "Expected salary (write it as is, e.g. Rp 9.000.000)", default=profile.expected_salary
    )
    profile.availability = typer.prompt("Start date / notice period", default=profile.availability)
    profile.relocate = typer.confirm(
        "Willing to relocate outside your city?", default=profile.relocate
    )
    profile.shift_ok = typer.confirm(
        "Willing to work shifts or overtime?", default=profile.shift_ok
    )
    profile.linkedin = typer.prompt("LinkedIn", default=profile.linkedin)
    profile.github = typer.prompt("GitHub", default=profile.github)
    profile.portfolio = typer.prompt("Portfolio/website", default=profile.portfolio)
    profile.blacklist = _split(
        typer.prompt(
            "Words that make you skip a job, comma separated",
            default=", ".join(profile.blacklist),
        )
    )
    profile.highlights = _split(
        typer.prompt(
            "One concrete result you can point to, comma separated (optional)",
            default=", ".join(profile.highlights),
        )
    )
    cfg.apply.auto_ack = typer.confirm(
        "Allow the agent to press send when you pass --submit? (auto_ack)",
        default=cfg.apply.auto_ack,
    )
    cfg.ats.boards = _split(
        typer.prompt(
            "Company ATS boards, comma separated (leave empty for none)",
            default=", ".join(cfg.ats.boards),
        )
    )
    provider = typer.prompt(
        "Cover letter provider (none/openai/ollama)", default=cfg.llm.provider
    ).strip()
    cfg.llm.provider = provider
    if provider not in ("none", "", "ollama"):
        cfg.llm.base_url = typer.prompt("base_url", default=cfg.llm.base_url)
        cfg.llm.model = typer.prompt("model", default=cfg.llm.model)
        cfg.llm.api_key_env = typer.prompt("API key variable name", default=cfg.llm.api_key_env)
    target = save(cfg)
    _maybe_bind_model(cfg)
    console.print(Panel.fit(f"config: {target}\nCV: {profile.cv_path or 'not set'}"))
    console.print('next: [bold]lamarin login kalibrr[/], then [bold]lamarin search "backend"[/]')


def _key_label(cfg: Config) -> str:
    name = cfg.llm.api_key_env
    if not name:
        return "not needed"
    source = secret_source(name)
    if source == "environment":
        return f"env {name}"
    if source == "secrets.env":
        return "secrets.env"
    return "missing"


def _save_model(cfg: Config, preset: providers.Provider, key: str = "") -> None:
    cfg.llm.provider = preset.name
    cfg.llm.base_url = preset.base_url
    cfg.llm.model = preset.model
    cfg.llm.api_key_env = preset.key_env
    save(cfg)
    if key and preset.key_env:
        set_secret(preset.key_env, key)


def _report_model(cfg: Config, probe: bool = True) -> None:
    table = Table(header_style="bold", show_header=False)
    table.add_column("field", width=10)
    table.add_column("value")
    table.add_row("provider", cfg.llm.provider or "none")
    table.add_row("model", cfg.llm.model or "-")
    table.add_row("base_url", cfg.llm.base_url or "-")
    table.add_row("key", _key_label(cfg))
    console.print(table)
    if not probe:
        return
    llm = LLM(cfg.llm)
    if not llm.enabled:
        console.print("[dim]model is off, letters and form answers use templates.[/]")
        return
    ok, detail = llm.probe()
    console.print(("[green]" if ok else "[red]") + detail + "[/]")


def _model_wizard(cfg: Config) -> None:
    table = Table(header_style="bold")
    table.add_column("name", width=12)
    table.add_column("base_url", max_width=38)
    table.add_column("model", max_width=26)
    table.add_column("note", max_width=24)
    for preset in providers.PRESETS.values():
        table.add_row(preset.name, preset.base_url or "(ask)", preset.model or "(ask)", preset.note)
    console.print(table)
    current = cfg.llm.provider if providers.get(cfg.llm.provider) else "openrouter"
    name = typer.prompt("provider", default=current).strip().lower()
    preset = providers.get(name) or providers.spec(name)
    base_url = typer.prompt("base_url", default=cfg.llm.base_url or preset.base_url)
    model = typer.prompt("model", default=cfg.llm.model or preset.model)
    key_env = "" if not preset.needs_key else preset.key_env
    if preset.needs_key and (preset.name == "custom" or not key_env):
        key_env = typer.prompt("key variable", default=key_env or "OPENAI_API_KEY")
    key = ""
    if key_env:
        existing = secret_source(key_env)
        hint = f"key already in {existing}, leave empty to keep" if existing else "paste it"
        key = typer.prompt(
            f"api key ({key_env}), {hint}", hide_input=True, default="", show_default=False
        )
    chosen = providers.spec(name, base_url=base_url, model=model, key_env=key_env)
    _save_model(cfg, chosen, key.strip())
    _report_model(cfg)


def _maybe_bind_model(cfg: Config) -> None:
    """Offered once after init, and never on a pipe: cron has no one to answer."""
    if cfg.llm.provider not in ("", "none") or not sys.stdin.isatty():
        return
    if not typer.confirm("bind a model now for letters and form answers", default=True):
        console.print("skipped. later: [bold]lamarin model set[/]")
        return
    _model_wizard(cfg)


@model_app.command("show")
def model_show() -> None:
    """Show the bound model, the key variable, and whether the key is present."""
    _report_model(load(), probe=False)


@model_app.command("set")
def model_set(
    provider: str = typer.Option("", "--provider", "-p", help="Preset name, or a custom one."),
    model: str = typer.Option("", "--model", help="Model id, as the provider writes it."),
    base_url: str = typer.Option("", "--base-url", help="OpenAI compatible base URL."),
    key_env: str = typer.Option("", "--key-env", help="Variable name that holds the key."),
    key_stdin: bool = typer.Option(False, "--key-stdin", help="Read the key from stdin."),
    test: bool = typer.Option(True, "--test/--no-test", help="Call the model once to check it."),
) -> None:
    """Bind a model. With no flags and a terminal, it asks one question at a time."""
    cfg = load()
    if not provider and sys.stdin.isatty():
        _model_wizard(cfg)
        return
    if not provider:
        console.print(f"[red]name a provider[/]: {', '.join(providers.NAMES)}")
        raise typer.Exit(code=2)
    preset = providers.spec(provider, base_url=base_url, model=model, key_env=key_env)
    if not preset.base_url or not preset.model:
        console.print("[red]base_url and model are required for a custom provider[/]")
        raise typer.Exit(code=2)
    key = ""
    if key_stdin:
        key = sys.stdin.read().strip()
        if not key:
            console.print("[red]--key-stdin was given but stdin was empty[/]")
            raise typer.Exit(code=2)
    _save_model(cfg, preset, key)
    _report_model(cfg, probe=test)


@model_app.command("test")
def model_test() -> None:
    """Send one small prompt and report what came back."""
    llm = LLM(load().llm)
    if not llm.enabled:
        console.print("[yellow]no model bound[/]. run: lamarin model set")
        raise typer.Exit(code=1)
    ok, detail = llm.probe()
    console.print(("[green]" if ok else "[red]") + detail + "[/]")
    if not ok:
        raise typer.Exit(code=1)


@model_app.command("off")
def model_off() -> None:
    """Stop using a model. The key stays in secrets.env until you remove it."""
    cfg = load()
    cfg.llm.provider = "none"
    save(cfg)
    console.print("model off, letters and form answers use templates and the answer bank")


@app.command()
def doctor(
    root: str = typer.Argument(".", help="Repo root to check."),
    no_browser: bool = typer.Option(
        False, "--no-browser", help="Only scan for secrets, skip the Chrome and profile checks."
    ),
) -> None:
    """Check for leaked credentials and personal data before you push."""
    install = update_mod.detect_install()
    seen = update_mod.read_cache().get("latest") or "unknown"
    console.print(
        f"version [bold]{__version__}[/]  install [bold]{install.method}[/]  latest seen {seen}"
    )
    findings, problems = doctor_mod.run(Path(root))
    cfg = load()
    if not no_browser:
        problems = problems + doctor_mod.check_browser()
        problems = problems + doctor_mod.check_sessions()
        problems = problems + doctor_mod.check_model(cfg)
        for note in doctor_mod.check_tools():
            console.print(f"[yellow]note[/] {note}")
        table = Table(header_style="bold", title="sessions")
        table.add_column("board", width=11)
        table.add_column("state", max_width=24)
        table.add_column("expires", width=10)
        for row in sessions_mod.status():
            table.add_row(row["portal"], row["state"], str(row.get("expires") or "-"))
        console.print(table)
        with Store() as store:
            quota = doctor_mod.check_quota(store, cfg)
        console.print(
            f"quota today: {quota['used_today']}/{quota['daily_cap']} "
            f"(hourly cap {quota['hourly_cap']}, pending approvals {quota['pending_approvals']})"
        )
        console.print(
            f"model: {cfg.llm.provider}:{cfg.llm.model} key {_key_label(cfg)}"
            + (
                "  (templates in use: lamarin model set)"
                if cfg.llm.provider in ("", "none")
                else ""
            )
        )
        missing_sessions = [row for row in sessions_mod.status() if row["state"] == "no session"]
        if missing_sessions:
            console.print(
                "boards not logged in yet: "
                + ", ".join(row["portal"] for row in missing_sessions)
                + ". Guided flow: lamarin login --all"
            )
    if not findings and not problems:
        console.print("[green]PASS[/] no credentials or personal data got committed")
        return
    for problem in problems:
        console.print(f"[red]FAIL[/] {problem}")
    for finding in findings:
        console.print(f"[red]FINDING[/] {finding.render()}")
    console.print(f"\n{len(findings)} findings, {len(problems)} config problems")
    raise typer.Exit(code=1)


@app.command()
def search(
    query: str = typer.Argument(..., help="Keyword, e.g. 'backend'."),
    portal: str = typer.Option(",".join(DEFAULT_PORTALS), "--portal", "-p"),
    limit: int = typer.Option(20, "--limit", "-n", help="Max per portal."),
    min_score: int = typer.Option(0, "--min-score", "-s"),
) -> None:
    """Search for jobs on several portals at once."""
    with _runner() as runner:
        jobs = runner.search(query, portal, limit, min_score)
    if not jobs:
        console.print(
            '[yellow]no jobs passed the filter[/]. Search something first: lamarin search "backend"'
        )
        return
    console.print(jobs_table(jobs))


@app.command("list")
def list_jobs(
    min_score: int = typer.Option(0, "--min-score", "-s"),
    portal: str = typer.Option("", "--portal", "-p"),
    limit: int = typer.Option(40, "--limit", "-n"),
    query: str = typer.Option("", "--query", "-q"),
    semua: bool = typer.Option(False, "--all", help="Include ones already applied to."),
) -> None:
    """See saved jobs, sorted by score."""
    with Store() as store:
        jobs = store.jobs(
            min_score=min_score,
            portal=portal or None,
            limit=limit,
            unapplied=not semua,
            query=query or None,
        )
    if not jobs:
        console.print(
            '[yellow]no saved jobs yet[/]. Start one: lamarin search "backend", '
            "or bring a link: lamarin probe --url <url>"
        )
        return
    console.print(jobs_table(jobs, "saved", console.width))


@app.command()
def tailor(job_id: str = typer.Argument(..., help="Job ID or ID prefix.")) -> None:
    """Draft a cover letter for one job, without sending anything."""
    cfg = load()
    with Store() as store:
        job = store.job(job_id)
    if job is None:
        _fail(f"job not found: {job_id}", "lamarin list")
    from .letter_check import check
    from .tailor import variant_for
    from .tailor_cv import ensure as ensure_cv

    variant = variant_for(job, cfg.pacing.seed)
    letter, source = write_letter(job, cfg, variant)
    path = save_letter(job, letter)
    problems = check(letter, job, cfg)
    console.print(
        Panel(
            letter,
            title=f"{job.title} @ {job.company}",
            subtitle=f"source: {source}  template: {variant}",
        )
    )
    console.print(f"saved: {path}")
    cv = ensure_cv(job, cfg)
    if cv:
        console.print(f"tailored CV: {cv}")
    if problems:
        console.print("[yellow]letter checks[/]: " + "; ".join(problems))
    else:
        console.print("[green]letter checks pass[/]")


@app.command()
def apply(
    ids: list[str] = typer.Argument(None, help="Job ID, more than one is fine."),
    mode: str = typer.Option("", "--mode", "-m", help="manual/assisted/auto."),
    min_score: int = typer.Option(-1, "--min-score", "-s", help="-1 uses config."),
    force: bool = typer.Option(False, "--force", help="Ignore quiet hours."),
    submit: bool = typer.Option(
        False, "--submit", help="Accepted for older scripts; apply sends by default."
    ),
    assist: bool = typer.Option(False, "--assist", help="Fill the form but do not press send."),
    again: bool = typer.Option(
        False, "--again", help="Apply even if this posting was done before."
    ),
    close: bool = typer.Option(False, "--close", help="Close the browser when the run ends."),
    url: str = typer.Option(
        "", "--url", help="Apply to a job from a link, without searching first."
    ),
) -> None:
    """Apply to saved jobs, or to one link you bring yourself. Clicking lamar means take it."""
    from .link import enrich, job_from_url
    from .portals.base import http_client
    from .score import score_job

    if not ids and not url:
        _fail("name at least one job ID, or use --url", "lamarin list")
    cfg = load()
    chosen_mode = _send_mode(cfg, mode, submit, assist)
    store = Store()
    results = []
    ids = ids or []
    jobs = [job for job in (store.job(job_id) for job_id in ids) if job is not None]
    if url:
        fresh = job_from_url(url)
        if fresh is None:
            _fail(f"link not recognised: {url}", "lamarin list")
        with http_client() as client:
            enrich(fresh, client)
        score_job(fresh, cfg.profile, cfg.apply)
        store.upsert(fresh)
        store.score(fresh)
        jobs.append(store.job(fresh.id) or fresh)
        console.print(f"from link: [bold]{fresh.portal}[/] {fresh.url}")
        console.print(f"  {fresh.title[:60]} @ {fresh.company[:40]} (score {fresh.score})")
    if not jobs:
        console.print("[red]no matching ID[/]")
        raise typer.Exit(code=1)
    runner = Runner(cfg, store, quiet=not force, again=again)
    kept = False
    # a link the user brought is a deliberate choice: the score is information,
    # not a gate. It only applies when the threshold was not asked for.
    threshold = min_score if min_score >= 0 else (0 if url else None)
    try:
        results = runner.apply(jobs, chosen_mode, threshold)
        rows = [(app, store.job(app.job_id)) for app in results]
    finally:
        kept = _hold_browser(results, close)
        if kept:
            runner.keep_open = True
        runner.close()
    if not results:
        console.print("[yellow]nothing applied[/]")
        return
    console.print(apps_table([(app, job) for app, job in rows if job is not None]))
    _wait_before_closing(runner, kept)


def _hold_browser(results: list, close: bool) -> bool:
    """A filled form is worth nothing if the window closes under the user's hands."""
    if close or not sys.stdin.isatty():
        return False
    return any(app.status in ("ready", "manual") for app in results)


def _wait_before_closing(runner: Runner, kept: bool) -> None:
    if not kept:
        return
    console.print(
        "[yellow]browser left open[/]. Finish the forms there, then press Enter to close it."
    )
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass
    if runner.ctx.chrome is not None:
        runner.ctx.chrome.close()


@app.command()
def run(
    query: str = typer.Argument(..., help="Search keyword."),
    portal: str = typer.Option(",".join(DEFAULT_PORTALS), "--portal", "-p"),
    limit: int = typer.Option(15, "--limit", "-n"),
    mode: str = typer.Option("", "--mode", "-m"),
    min_score: int = typer.Option(-1, "--min-score", "-s"),
    force: bool = typer.Option(False, "--force", help="Ignore quiet hours."),
    again: bool = typer.Option(
        False, "--again", help="Apply even if this posting was done before."
    ),
    close: bool = typer.Option(False, "--close", help="Close the browser when the run ends."),
) -> None:
    """Search then immediately apply to the jobs that score high enough."""
    cfg = load()
    chosen_mode = _send_mode(cfg, mode)
    store = Store()
    runner = Runner(cfg, store, quiet=not force, again=again)
    results = []
    kept = False
    try:
        jobs = runner.search(query, portal, limit, 0)
        if not jobs:
            console.print("[yellow]no jobs[/]")
            return
        console.print(jobs_table(jobs))
        results = runner.apply(jobs, chosen_mode, None if min_score < 0 else min_score)
        rows = [(app, store.job(app.job_id)) for app in results]
    finally:
        kept = _hold_browser(results, close)
        if kept:
            runner.keep_open = True
        runner.close()
    if results:
        console.print(apps_table([(app, job) for app, job in rows if job is not None]))
        _wait_before_closing(runner, kept)


@app.command()
def track(
    status: str = typer.Option("", "--status", help=f"Filter: {', '.join(STATUSES)}."),
    set_to: str = typer.Option("", "--set", help="Job ID whose status you want to record."),
    to: str = typer.Option("", "--to", help="New status for --set."),
    note: str = typer.Option("", "--note", help="Short note, usually what happens next."),
    json_out: bool = typer.Option(False, "--json", help="One JSON object per line."),
) -> None:
    """Application history, and the place to record what happened after sending."""
    if set_to:
        if to not in STATUSES:
            console.print(
                f"[red]unknown status[/]: {to or '(empty)'}. Choose: {', '.join(STATUSES)}"
            )
            raise typer.Exit(code=1)
        with Store() as store:
            try:
                store.mark(set_to, to, note or f"set to {to}")
            except KeyError as exc:
                console.print(f"[red]{exc}[/]")
                raise typer.Exit(code=1) from exc
        console.print(f"{set_to[:8]}: {to}{' - ' + note if note else ''}")
        return
    with Store() as store:
        rows = store.applications(status or None)
    if not rows:
        console.print(
            "[yellow]no applications yet[/]. First one: lamarin apply <id>, "
            'or search then apply: lamarin go "backend"'
        )
        return
    if json_out:
        for app, job in rows:
            typer.echo(
                json.dumps(
                    {
                        "job": job.id[:8],
                        "status": app.status,
                        "mode": app.mode,
                        "title": job.title,
                        "company": job.company,
                        "portal": app.portal,
                        "created": app.created_at,
                        "submitted": app.submitted_at,
                        "note": app.note,
                    }
                )
            )
        return
    console.print(apps_table(rows))


@app.command()
def followup(
    days: int = typer.Option(
        0, "--days", help="0 uses apply.follow_up_days. With --snooze: days to hide."
    ),
    json_out: bool = typer.Option(False, "--json", help="One JSON object per line."),
    draft: bool = typer.Option(False, "--draft", help="Write ready to send .eml files."),
    mark: str = typer.Option("", "--mark", help="Record that you sent the follow-up for this job."),
    snooze: str = typer.Option("", "--snooze", help="Hide this job's follow-up for --days days."),
) -> None:
    """Applications sent a while ago with no answer. The ones worth chasing."""
    cfg = load()
    after = days or cfg.apply.follow_up_days
    if mark or snooze:
        with Store() as store:
            job = store.job(mark or snooze)
            if job is None:
                _fail(f"job not found: {mark or snooze}", "lamarin list")
            if store.application(job.id) is None:
                _fail(
                    f"no application on record for {job.id[:8]}",
                    f"lamarin track --set {job.id[:8]} --to submitted",
                )
            if mark:
                store.mark_followup(job.id)
                console.print(
                    f"followed up: {escape(job.title[:50])} at {escape(job.company[:30])}. "
                    f"Next reminder in {cfg.apply.follow_up_days} days."
                )
            else:
                span = days or 7
                until = (date.today() + timedelta(days=span)).isoformat()
                store.snooze_followup(job.id, until)
                console.print(f"snoozed until {until}: {escape(job.title[:50])}")
        return
    if draft:
        from .inbox import draft_followups

        with Store() as store:
            written = draft_followups(store, cfg, after)
        if not written:
            console.print(
                f"[green]nothing to draft[/]. No application older than {after} days is still waiting."
            )
            return
        for path in written:
            console.print(f"draft: {path}")
        return
    with Store() as store:
        rows = store.due_followups(after)
    if not rows:
        console.print(f"[green]nothing to chase[/]. nothing sent more than {after} days ago")
        return
    if json_out:
        for app, job in rows:
            typer.echo(
                json.dumps(
                    {
                        "job": job.id[:8],
                        "title": job.title,
                        "company": job.company,
                        "portal": app.portal,
                        "sent": app.submitted_at or app.created_at,
                    }
                )
            )
        return
    table = Table(title=f"waiting more than {after} days", header_style="bold")
    table.add_column("id", style="dim", width=8, no_wrap=True)
    table.add_column("sent", width=10, no_wrap=True)
    table.add_column("title", max_width=32, no_wrap=True)
    table.add_column("company", max_width=20, no_wrap=True)
    table.add_column("portal", width=9, no_wrap=True)
    for app, job in rows:
        table.add_row(
            job.id[:8],
            (app.submitted_at or app.created_at)[:10],
            job.title[:32],
            job.company[:20],
            app.portal,
        )
    console.print(table)
    console.print('record an answer: lamarin track --set <id> --to interview --note "..."')


@app.command()
def export(
    path: str = typer.Option(
        "", "--path", "-o", help="Default ~/.local/share/lamarin/applications.csv."
    ),
) -> None:
    """Export application history to CSV."""
    target = Path(path).expanduser() if path else paths.DATA_DIR / "applications.csv"
    with Store() as store:
        rows = store.applications()
    if not rows:
        console.print("[yellow]no applications to export[/]")
        return
    console.print(f"saved: {export_csv(rows, target)}")


@app.command()
def login(
    portal: str = typer.Argument(
        "", help=f"One board, or empty for the guided tour of all: {', '.join(LOGIN_ORDER)}."
    ),
    all_boards: bool = typer.Option(False, "--all", help="Walk every board one after another."),
) -> None:
    """Open each board's Chrome profile in one guided flow, then report session expiry."""
    from .browser import backend, open_browser

    keys = list(LOGIN_ORDER) if (all_boards or not portal) else [portal.lower()]
    if portal and portal.lower() not in PORTALS:
        _fail(f"unknown portal {portal}. Choose: {', '.join(PORTALS)}", "lamarin portals")
    paths.ensure_secrets()
    if len(keys) > 1 and not sys.stdin.isatty():
        _fail("guided login needs a terminal", "lamarin login kalibrr")
    for index, key in enumerate(keys, start=1):
        if key not in PORTALS:
            continue
        print(f"[{index}/{len(keys)}] {key}")
        chrome = open_browser(key)
        chrome.start()
        console.print(f"engine: [bold]{backend()}[/]  profile: {chrome.profile}")
        page = chrome.page()
        page.goto(HOME.get(key, "about:blank"), wait_until="domcontentloaded", timeout=60000)
        console.print(
            f"Log in to [bold]{key}[/] in the window, then press Enter here to save and continue."
        )
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
        chrome.close()
        info = sessions_mod.portal_session(key)
        console.print(f"{key}: {info['state']} (expires {info.get('expires') or '-'})")
    table = Table(header_style="bold", title="sessions")
    table.add_column("board", width=11)
    table.add_column("state", max_width=26)
    table.add_column("expires", width=10)
    table.add_column("fix", max_width=28)
    for row in sessions_mod.status():
        table.add_row(row["portal"], row["state"], str(row.get("expires") or "-"), row["fix"])
    console.print(table)


@app.command("portals")
def portals_cmd() -> None:
    """List portals and what they can do."""
    table = Table(header_style="bold")
    table.add_column("name")
    table.add_column("label")
    table.add_column("needs login")
    table.add_column("auto allowed")
    table.add_column("suggested mode")
    for portal in PORTALS.values():
        table.add_row(
            portal.name,
            portal.label,
            "yes" if portal.needs_login else "no",
            "yes" if portal.allows_auto else "no",
            portal.mode_hint,
        )
    console.print(table)


@app.command()
def today(json_out: bool = typer.Option(False, "--json", help="Print one JSON object.")) -> None:
    """What needs you today: gaps, follow-ups, approvals, and ready jobs."""
    cfg = load()
    with Store() as store:
        snap = daily.snapshot(store, cfg)
    if json_out:
        typer.echo(json.dumps(snap, ensure_ascii=False))
        return
    if snap["needs"]:
        console.print("[bold]Needs you[/]")
        for index, item in enumerate(snap["needs"], 1):
            console.print(f"{index}. {escape(item['text'])}", soft_wrap=True)
            console.print(f"   [bold]{escape(item['command'])}[/]", soft_wrap=True)
    else:
        console.print("[green]All clear.[/] nothing needs your hand right now.")
    if snap["ready"]:
        console.print("\n[bold]Ready to send[/]")
        for job in snap["ready"]:
            console.print(
                f"  {job['id']}  {job['score']:>3}  {escape(job['title'][:34])} at "
                f"{escape(job['company'][:22])}  -> {job['command']}",
                soft_wrap=True,
            )
    quota = snap["quota"]
    waiting = snap["waiting"]
    console.print(
        f"\nwaiting: {waiting['submitted']} applied, {waiting['approvals_pending']} approvals, "
        f"{waiting['followups_due']} follow-ups, {waiting['questions_waiting']} questions"
        f" · quota {quota['used_today']}/{quota['daily_cap']} used today"
    )


@app.command("cv-check")
def cv_check(
    job_id: str = typer.Argument(..., help="Job ID or ID prefix."),
    json_out: bool = typer.Option(False, "--json", help="Print one JSON object."),
) -> None:
    """Score the tailored CV against one posting, keyword by keyword. No model."""
    cfg = load()
    with Store() as store:
        job = store.job(job_id)
    if job is None:
        _fail(f"job not found: {job_id}", "lamarin list")
    result = cvcheck.audit(cfg.profile, job)
    if json_out:
        typer.echo(json.dumps(result))
        return
    style = "green" if result["score"] >= 80 else "yellow" if result["score"] >= 60 else "red"
    console.print(
        f"[bold]ATS check[/] [{style}]{result['score']}/100[/] ({result['label']}) "
        f"for {escape(job.title)} at {escape(job.company)}"
    )
    table = Table(header_style="bold")
    table.add_column("check", width=18)
    table.add_column("result", width=6)
    table.add_column("detail", max_width=64)
    for item in result["checks"]:
        color = {"pass": "green", "warn": "yellow", "fail": "red"}[item["status"]]
        table.add_row(item["label"], f"[{color}]{item['status']}[/]", escape(item["detail"]))
    console.print(table)
    keywords = result["keywords"]
    if keywords["total"]:
        console.print(
            f"keywords: {len(keywords['matched'])}/{keywords['total']} present "
            f"({result['coverage']}% weighted)"
        )
        if keywords["missing"]:
            console.print("missing: " + ", ".join(keywords["missing"]))
    fixes = [item for item in result["checks"] if item["status"] != "pass" and item["fix"]]
    if fixes:
        console.print(f"fix ({fixes[0]['label'].lower()}): [bold]{fixes[0]['fix']}[/]")
        if any(item["id"] == "keywords" for item in fixes):
            console.print("[dim]add only skills you can defend in an interview[/dim]")
    console.print(f"[dim]{result['note']}[/dim]")


@app.command()
def status() -> None:
    """Database summary and today's quota."""
    cfg = load()
    rate = Rate(paths.RATE_FILE, cfg.apply.hourly_cap, cfg.apply.daily_cap)
    with Store() as store:
        stats = store.stats()
        events = store.events(5)
    console.print(Panel.fit("\n".join(f"{k}: {v}" for k, v in stats.items()), title="database"))
    console.print(f"today's quota: {stats.get('submitted', 0)}/{cfg.apply.daily_cap}")
    for portal, snap in rate.snapshot().items():
        console.print(f"  {portal}: {snap['day']} today, {snap['hour']} this hour")
    for event in events:
        console.print(f"  [dim]{event['at'][:16]}[/] {event['kind']}: {event['detail'][:70]}")


@config_app.command("show")
def config_show() -> None:
    """Show the active config."""
    cfg = load()
    console.print(Panel.fit(f"file: {cfg.path}", title="config"))
    console.print(cfg)
    console.print(f"mode per portal: {cfg.portal_mode}")


@config_app.command("path")
def config_path() -> None:
    """Config, database and profile paths. One per line, kept whole in narrow terminals."""
    paths.ensure()
    lokasi = (
        ("config  ", paths.CONFIG_FILE),
        ("secrets ", paths.SECRETS_FILE),
        ("database", paths.DB_FILE),
        ("profile ", paths.PROFILE_DIR),
        ("letters ", paths.LETTER_DIR),
    )
    for label, value in lokasi:
        console.print(f"{label} : {value}", soft_wrap=True)
    console.print("secrets and profiles live outside the repo, chmod 600/700.")


@config_app.command("set")
def config_set(
    key: str = typer.Argument(..., help="section.field, e.g. apply.auto_ack."),
    value: str = typer.Argument(..., help="New value. Lists use commas, dicts use k=v."),
) -> None:
    """Set one value, including the switches no command asks about."""
    cfg = load()
    section, _, attr = key.partition(".")
    if not section or not attr or not hasattr(cfg, section):
        console.print(f"[red]unknown key[/]: {key}. Try apply.auto_ack or profile.source")
        raise typer.Exit(code=1)
    target = getattr(cfg, section)
    if not hasattr(target, attr):
        known = ", ".join(sorted(target.__dataclass_fields__))
        console.print(f"[red]unknown field[/] {attr}. Choose one of: {known}")
        raise typer.Exit(code=1)
    current = getattr(target, attr)
    try:
        parsed = _coerce(current, value)
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1) from exc
    setattr(target, attr, parsed)
    save(cfg)
    console.print(f"{key} = {parsed!r}")


@config_app.command("get")
def config_get(key: str = typer.Argument(..., help="section.field, e.g. apply.auto_ack.")) -> None:
    """Print one value."""
    cfg = load()
    section, _, attr = key.partition(".")
    if (
        not section
        or not attr
        or not hasattr(cfg, section)
        or not hasattr(getattr(cfg, section), attr)
    ):
        console.print(f"[red]unknown key[/]: {key}")
        raise typer.Exit(code=1)
    console.print(f"{key} = {getattr(getattr(cfg, section), attr)!r}")


def _coerce(current: object, value: str) -> object:
    """Keep the config type, so `true` becomes a bool and not the word."""
    if isinstance(current, bool):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "on", "ya"):
            return True
        if lowered in ("false", "0", "no", "off", "tidak"):
            return False
        raise ValueError(f"expected true or false, got {value!r}")
    if isinstance(current, int):
        try:
            return int(value)
        except ValueError as exc:
            raise ValueError(f"expected a whole number, got {value!r}") from exc
    if isinstance(current, float):
        try:
            return float(value)
        except ValueError as exc:
            raise ValueError(f"expected a number, got {value!r}") from exc
    if isinstance(current, list):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(current, dict):
        pairs: dict[str, str] = {}
        for part in value.split(","):
            name, _, item = part.partition("=")
            if name.strip():
                pairs[name.strip()] = item.strip()
        return pairs
    return value


@ats_app.command("add")
def ats_add(spec: str = typer.Argument(..., help="Career URL or kind:token.")) -> None:
    """Save one ATS board so search includes it."""
    try:
        board = parse_board(spec)
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1) from exc
    cfg = load()
    entry = str(board)
    if entry in cfg.ats.boards:
        console.print(f"board already exists: {entry}")
        return
    cfg.ats.boards = [*cfg.ats.boards, entry]
    save(cfg)
    console.print(f"added: {entry} ({len(cfg.ats.boards)} boards)")
    console.print('try: lamarin search "engineer" -p ats -n 5')


@ats_app.command("list")
def ats_list() -> None:
    """Saved ATS boards."""
    cfg = load()
    if not cfg.ats.boards:
        console.print("[yellow]no boards yet[/]. Example: lamarin ats add greenhouse:gitlab")
        console.print(f"supported: {', '.join(ATS_KINDS)}")
        return
    for spec in cfg.ats.boards:
        console.print(f"  {spec}")


@ats_app.command("rm")
def ats_rm(spec: str = typer.Argument(..., help="kind:token to remove.")) -> None:
    """Remove a board from config."""
    cfg = load()
    target = spec.strip()
    if target not in cfg.ats.boards:
        console.print(f"[red]no board {target}[/]")
        raise typer.Exit(code=1)
    cfg.ats.boards = [b for b in cfg.ats.boards if b != target]
    save(cfg)
    console.print(f"removed: {target}")


@ats_app.command("check")
def ats_check(spec: str = typer.Argument(..., help="URL or kind:token to test.")) -> None:
    """Test one board without saving anything."""
    try:
        board = parse_board(spec)
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1) from exc
    cfg = load()
    cfg.ats.boards = [str(board)]
    store = Store()
    runner = Runner(cfg, store, quiet=False)
    try:
        found = PORTALS["ats"].search(runner.ctx, "", 3)
    finally:
        runner.close()
    if not found:
        console.print(f"[yellow]{board} returned no jobs[/]")
        raise typer.Exit(code=1)
    console.print(jobs_table(found, f"ats {board}"))


@app.command()
def panel(
    open_browser: bool = typer.Option(False, "--open", help="Open the result in the browser."),
) -> None:
    """Build one local HTML page: applications, status, and jobs not touched yet."""
    with Store() as store:
        rows = store.applications()
        jobs = store.jobs(limit=60)
        stats = store.stats()
    target = paths.STATE_DIR / "panel.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(panel_html(rows, jobs, stats), encoding="utf-8")
    console.print(f"panel: {target}")
    if open_browser:
        import webbrowser

        webbrowser.open(target.as_uri())


@app.command()
def serve(
    port: int = typer.Option(8788, "--port", "-p", help="Port on 127.0.0.1."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not open a browser."),
) -> None:
    """Serve the panel with the floating assistant on 127.0.0.1."""
    from .web import serve as start_server

    try:
        httpd = start_server(port=port, open_browser=not no_open)
    except OSError as exc:
        console.print(f"[red]port {port} is not usable[/]: {exc}")
        raise typer.Exit(code=1) from exc
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    console.print(f"panel: [bold]{url}[/]  (ctrl+c to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        console.print("stopped")
    finally:
        httpd.server_close()


@app.command("update")
def update_cmd(
    check: bool = typer.Option(False, "--check", help="Only report. Exit 1 when behind."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
    force: bool = typer.Option(False, "--force", help="Upgrade while another run is active."),
) -> None:
    """Fetch the latest release and reinstall through the tool that installed lamarin."""
    release = update_mod.latest_cached(force=True, timeout=6.0)
    if release is None:
        console.print("[red]cannot reach github[/]. check the connection and try again")
        raise typer.Exit(code=1)
    if not update_mod.newer(release.version, __version__):
        console.print(f"lamarin v{__version__} is the latest")
        return
    console.print(f"lamarin v{__version__} -> v{release.version}")
    lines = [line for line in release.notes.splitlines() if line.strip()][:8]
    if lines:
        console.print("\n".join(lines), markup=False)
    if check:
        console.print("run: [bold]lamarin update[/]")
        raise typer.Exit(code=1)
    install = update_mod.detect_install()
    console.print(f"install: {install.method} ({install.detail})")
    if install.method == "unknown":
        console.print(
            "install it again: curl -fsSL "
            "https://raw.githubusercontent.com/lamarindev/lamarin/main/install.sh | sh"
        )
        raise typer.Exit(code=1)
    if install.method == "editable":
        console.print(
            f"this copy runs from a checkout. update it there: git -C {install.detail} pull"
        )
        return
    running = update_mod.other_instance_running()
    if running and not force:
        console.print(f"[yellow]another lamarin is running (pid {running})[/]. stop it, or --force")
        raise typer.Exit(code=1)
    if not yes:
        if not sys.stdin.isatty():
            console.print("[red]no terminal to confirm[/]. add --yes")
            raise typer.Exit(code=2)
        if not typer.confirm(f"upgrade to v{release.version}", default=True):
            console.print("cancelled")
            return
    ok, output = update_mod.upgrade(install, release.version)
    if output:
        console.print(output, markup=False)
    update_mod.log_update(__version__, release.version, install.method, ok)
    if not ok:
        console.print("[red]upgrade failed[/]. the old version is still installed")
        raise typer.Exit(code=1)
    seen = update_mod.upgrade_binary()
    console.print(f"done. {seen or 'lamarin'} is on PATH now")


@app.command("changelog")
def changelog_cmd(
    local: bool = typer.Option(False, "--local", help="Show update history from this machine."),
    limit: int = typer.Option(5, "--limit", "-n", help="Releases to show."),
) -> None:
    """Release notes from github, or the upgrades this machine has done."""
    if local:
        rows = update_mod.history()
        if not rows:
            console.print("[dim]no updates recorded on this machine[/]")
            return
        table = Table(header_style="bold")
        table.add_column("when", width=20)
        table.add_column("from", width=10)
        table.add_column("to", width=10)
        table.add_column("method", width=10)
        table.add_column("ok", width=4)
        for row in rows:
            table.add_row(
                str(row.get("at") or ""),
                str(row.get("from") or ""),
                str(row.get("to") or ""),
                str(row.get("method") or ""),
                "yes" if row.get("ok") else "no",
            )
        console.print(table)
        return
    releases = update_mod.fetch_releases()
    if not releases:
        console.print("[yellow]no releases found[/]. tags may not exist yet")
        return
    for release in releases[:limit]:
        console.print(f"[bold]v{release.version}[/]  {release.url}", markup=False)
        body = [line for line in release.notes.splitlines() if line.strip()][:10]
        if body:
            console.print("\n".join(body), markup=False)
        console.print()


@app.command()
def go(
    query: str = typer.Argument(..., help="Job keyword."),
    portal: str = typer.Option(",".join(DEFAULT_PORTALS), "--portal", "-p"),
    limit: int = typer.Option(15, "--limit", "-n", help="Jobs per portal."),
    count: int = typer.Option(5, "--count", "-j", help="How many applications to run."),
    mode: str = typer.Option("", "--mode", "-m"),
    min_score: int = typer.Option(-1, "--min-score", "-s"),
    force: bool = typer.Option(False, "--force", help="Ignore quiet hours."),
    submit: bool = typer.Option(
        False, "--submit", help="Accepted for older scripts; go sends by default."
    ),
    assist: bool = typer.Option(False, "--assist", help="Fill the forms but do not press send."),
    again: bool = typer.Option(
        False, "--again", help="Apply even if this posting was done before."
    ),
    close: bool = typer.Option(False, "--close", help="Close the browser when the run ends."),
) -> None:
    """Search, show, then run the agent. This is the daily command."""
    cfg = load()
    chosen_mode = _send_mode(cfg, mode, submit, assist)
    store = Store()
    runner = Runner(cfg, store, quiet=not force, again=again)
    results = []
    kept = False
    try:
        jobs = runner.search(query, portal, limit, 0)
        if not jobs:
            console.print(
                "[yellow]no jobs[/]. Try a wider keyword or another board: "
                'lamarin search "backend" -p kalibrr,kitalulus,techinasia'
            )
            return
        console.print(jobs_table(jobs[: max(count * 2, 8)], "search results"))
        threshold = cfg.apply.min_score if min_score < 0 else min_score
        shortlist = [job for job in jobs if job.score >= threshold][:count]
        if not shortlist:
            console.print(
                f"[yellow]nothing scored at least {threshold}[/]. Lower it: "
                f'lamarin go "{query}" --min-score {max(0, threshold - 20)}'
            )
            return
        console.print(f"\n{len(shortlist)} candidates:")
        for job in shortlist:
            console.print(f"  {job.id[:8]}  {job.score:>3}  {job.title[:46]} @ {job.company[:24]}")
        if submit and not cfg.apply.auto_ack:
            console.print(
                "[yellow]--submit alone does not send[/]. Set the switch once: "
                "[bold]lamarin config set apply.auto_ack true[/]"
            )
        if not typer.confirm(f"run the agent for {len(shortlist)} jobs?", default=True):
            console.print("cancelled")
            return
        results = runner.apply(shortlist, chosen_mode, threshold)
        rows = [(app, store.job(app.job_id)) for app in results]
    finally:
        kept = _hold_browser(results, close)
        if kept:
            runner.keep_open = True
        runner.close()
    if not results:
        console.print("[yellow]nothing applied[/]")
        return
    console.print(apps_table([(app, job) for app, job in rows if job is not None]))
    stuck = [app for app in results if app.status == "ready"]
    if stuck and not kept:
        console.print(
            f"[yellow]{len(stuck)} stopped and wait for you[/]. Check: lamarin panel --open"
        )
    _wait_before_closing(runner, kept)


@app.command()
def probe(
    job_id: str = typer.Argument("", help="Job ID or ID prefix."),
    url: str = typer.Option("", "--url", help="Check a job link you found yourself."),
    close: bool = typer.Option(False, "--close", help="Close the browser when the probe ends."),
    save_fixture: bool = typer.Option(
        False, "--save-fixture", help="Save the form HTML under tests/fixtures/forms/."
    ),
) -> None:
    """Open one job, run the agent without submitting, report the scenario."""
    from .human import Human
    from .link import enrich, job_from_url
    from .portals.base import Ctx, http_client
    from .score import score_job

    cfg = load()
    cfg.apply.never_submit = True
    store = Store()
    if url:
        job = job_from_url(url)
        if job is None:
            console.print(f"[red]link not recognised[/]: {url}")
            store.close()
            raise typer.Exit(code=1)
        with http_client() as client:
            enrich(job, client)
        score_job(job, cfg.profile, cfg.apply)
    elif job_id:
        job = store.job(job_id)
    else:
        console.print("[red]name a job ID, or use --url[/]")
        store.close()
        raise typer.Exit(code=1)
    if job is None:
        console.print("[red]job not found[/]")
        store.close()
        raise typer.Exit(code=1)
    portal = PORTALS.get(job.portal)
    if portal is None:
        console.print(f"[red]unknown portal {job.portal}[/]")
        raise typer.Exit(code=1)

    human = Human(
        min_delay=cfg.pacing.min_delay,
        max_delay=cfg.pacing.max_delay,
        typing_speed=cfg.pacing.typing_speed,
        seed=cfg.pacing.seed or None,
    )
    ctx = Ctx(cfg=cfg, store=store, human=human, client=http_client())
    if save_fixture:
        fixture_name = str((job.raw or {}).get("kind") or portal.name)
        ctx.fixture_path = Path("tests/fixtures/forms") / f"{fixture_name}.html"
    letter, source = write_letter(job, cfg)
    keep = False
    app = report = None
    try:
        app, report = portal.inspect(ctx, job, letter, "assisted")
        keep = (not close) and sys.stdin.isatty() and bool(report and report.filled)
    finally:
        if not keep and ctx.chrome is not None:
            ctx.chrome.close()
        ctx.client.close()
        store.close()

    if app is None:
        console.print("[red]the portal returned nothing[/]")
        return
    if report is None:
        console.print(
            Panel.fit(
                f"portal   : {portal.name}\njob      : {job.title[:56]}\nresult   : {app.note}",
                title="scenario",
            )
        )
        return

    lines = [
        f"portal    : {portal.name}",
        f"job       : {job.title[:60]} @ {job.company[:30]}",
        f"letter    : {source}",
        f"steps     : {report.steps}",
        f"filled    : {report.filled} fields",
        f"confidence: {report.min_confidence:.2f} ({'confident' if report.confident else 'not confident'})",
        f"captcha   : {'yes' if report.captcha else 'no'}",
        f"stopped   : {report.stopped}",
    ]
    if report.low_confidence:
        lines.append("low confidence: " + "; ".join(report.low_confidence[:5]))
    if report.unknown:
        lines.append("unanswered:")
        lines += [f"  - {caption[:90]}" for caption in report.unknown[:10]]
    if app.note:
        lines.append(f"note      : {app.note[:150]}")
    console.print(Panel("\n".join(lines), title="scenario"))
    if keep and ctx.chrome is not None:
        console.print("[yellow]browser left open[/]. Look at the form, then press Enter to close.")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
        ctx.chrome.close()


@answer_app.command("list")
def answer_list(
    unanswered: bool = typer.Option(False, "--unanswered", help="Only the ones not answered yet."),
) -> None:
    """Form questions the agent has seen."""
    with Store() as store:
        rows = store.questions(unanswered=unanswered)
    cfg = load()
    rows = [row for row in rows if row["answer"] or resolve(row["label"], cfg.profile) is None]
    if not rows:
        console.print("[green]no gaps[/]. every question seen so far can be answered")
        return
    table = Table(header_style="bold")
    table.add_column("seen", width=7, justify="right")
    table.add_column("portal", width=10)
    table.add_column("question", max_width=62)
    table.add_column("answer", max_width=30)
    for row in rows:
        table.add_row(
            str(row["seen"]),
            row["portal"] or "-",
            row["label"][:62],
            (row["answer"] or "[dim]none[/]")[:30],
        )
    console.print(table)
    pending = sum(1 for row in rows if not row["answer"])
    if pending:
        console.print(f"\n{pending} unanswered. Copy this command and fill in the answer:")
        for row in rows:
            if row["answer"]:
                continue
            label = row["label"].replace('"', "")
            console.print(f'  lamarin answer set "{label[:60]}" ""')


@answer_app.command("set")
def answer_set(
    label: str = typer.Argument(..., help="The question, or part of it."),
    value: str = typer.Argument(..., help="The answer."),
) -> None:
    """Save the answer to one form question."""
    with Store() as store:
        rows = store.questions()
        exact = [row for row in rows if normalise(row["label"]) == normalise(label)]
        near = exact or [row for row in rows if normalise(label) in normalise(row["label"])]
        target = near[0]["label"] if near else " ".join(label.split())
        store.answer_question(target, value)
    console.print(f"saved: {target} = {value}")


@answer_app.command("export")
def answer_export(
    path: str = typer.Option(
        "", "--path", "-o", help="Default ~/.local/share/lamarin/answers.json."
    ),
) -> None:
    """Save the answer bank to one JSON file, for moving machines."""
    target = Path(path).expanduser() if path else paths.DATA_DIR / "answers.json"
    with Store() as store:
        data = store.answers()
    if not data:
        console.print("[yellow]answer bank is still empty[/]")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    console.print(f"saved: {target} ({len(data)} answers)")


@answer_app.command("import")
def answer_import(path: str = typer.Argument(..., help="JSON file from export.")) -> None:
    """Merge an answer bank from a file. Existing entries are not overwritten."""
    source = Path(path).expanduser()
    if not source.exists():
        console.print(f"[red]file not found[/]: {source}")
        raise typer.Exit(code=1)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        console.print(f"[red]cannot read file[/]: {exc}")
        raise typer.Exit(code=1) from exc
    if not isinstance(data, dict):
        console.print("[red]contents are not a JSON object[/]")
        raise typer.Exit(code=1)
    with Store() as store:
        existing = store.answers()
        fresh = {str(k): str(v) for k, v in data.items() if str(k) not in existing}
        for label, value in fresh.items():
            store.answer_question(label, value)
    console.print(
        f"{len(fresh)} answers added, {len(data) - len(fresh)} skipped because they exist"
    )


@app.command()
def undo() -> None:
    """Undo the last status change made by mark or track --set."""
    with Store() as store:
        row = store.undo_last()
    if row is None:
        console.print("[yellow]nothing to undo[/]. Status changes appear here after track --set.")
        return
    console.print(f"undone: {row['job_id'][:8]} back to {row['before'].get('status', 'previous')}")


@app.command()
def sessions() -> None:
    """Login sessions per board and when they expire."""
    table = Table(header_style="bold")
    table.add_column("board", width=11)
    table.add_column("state", max_width=26)
    table.add_column("expires", width=10)
    table.add_column("fix", max_width=34)
    rows = sessions_mod.status()
    for row in rows:
        table.add_row(row["portal"], row["state"], str(row.get("expires") or "-"), row["fix"])
    console.print(table)
    stale = [
        row
        for row in rows
        if not row["state"].startswith("ok") and row["state"] != "session, no expiry"
    ]
    if stale:
        console.print("refresh them in one guided flow: lamarin login --all")


@app.command()
def insights(
    json_out: bool = typer.Option(False, "--json", help="Print the funnel as JSON."),
) -> None:
    """Funnel per board, role and template, plus concrete suggestions."""
    with Store() as store:
        groups = insights_mod.funnel(store)
    advice = insights_mod.suggestions(groups)
    if json_out:
        typer.echo(json.dumps({"funnel": groups, "suggestions": advice}, indent=2))
        return
    for kind in ("portal", "role", "template"):
        if not groups[kind]:
            continue
        table = Table(header_style="bold", title=kind)
        table.add_column(kind, width=16)
        table.add_column("sent", justify="right", width=6)
        table.add_column("replied", justify="right", width=8)
        table.add_column("interview", justify="right", width=9)
        table.add_column("offer", justify="right", width=6)
        for key, bucket in sorted(groups[kind].items(), key=lambda pair: -pair[1]["sent"]):
            table.add_row(
                key,
                str(bucket["sent"]),
                str(bucket["replied"]),
                str(bucket["interview"]),
                str(bucket["offer"]),
            )
        console.print(table)
    for line in advice:
        console.print(f"- {line}")


@inbox_app.command("sync")
def inbox_sync(limit: int = typer.Option(60, "--limit", "-n")) -> None:
    """Read unseen mail over IMAP, update statuses, write interview .ics files."""
    from .inbox import sync

    cfg = load()
    with Store() as store:
        try:
            changed = sync(store, cfg, limit)
        except RuntimeError as exc:
            _fail(str(exc), "lamarin config set inbox.user you@example.com")
        except Exception as exc:  # noqa: BLE001 - network or login failures
            _fail(f"inbox sync failed: {type(exc).__name__}: {exc}", "lamarin doctor")
    if not changed:
        console.print(
            "[green]inbox is quiet[/]. Nothing new matched. Set the account: "
            "lamarin config set inbox.user you@example.com"
        )
        return
    for row in changed:
        target = row.get("company") or row["sender"][:30]
        status = row.get("status") or row["kind"]
        mark = "->" if row["matched"] else "  "
        console.print(f"{mark} {row['kind']:<8} {target[:34]:<34} {status}")


@app.command()
def prep(job_id: str = typer.Argument(..., help="Job ID or ID prefix.")) -> None:
    """Interview pack: posting summary, likely questions, what you put on the form."""
    cfg = load()
    with Store() as store:
        try:
            text = prep_mod.prep_pack(store, cfg, job_id)
            job = store.job(job_id)
        except KeyError as exc:
            _fail(str(exc), "lamarin track")
    if job is None:
        _fail(f"job not found: {job_id}", "lamarin track")
    target = paths.DATA_DIR / "prep" / f"{job.id[:8]}-prep.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    console.print(text)
    console.print(f"saved: {target}")


@app.command()
def offers() -> None:
    """Compare every offer on record, best monthly salary first."""
    with Store() as store:
        rows = prep_mod.offers(store)
    if not rows:
        console.print(
            "[yellow]no offers on record yet[/]. Record one: "
            'lamarin track --set <id> --to offer --note "9 jt, hybrid"'
        )
        return
    table = Table(header_style="bold", title="offers")
    table.add_column("id", width=8)
    table.add_column("company", max_width=22)
    table.add_column("role", max_width=28)
    table.add_column("monthly", width=14)
    table.add_column("location", max_width=14)
    table.add_column("note", max_width=26)
    for row in rows:
        salary = row["salary_monthly"] or row["salary"] or "-"
        table.add_row(
            row["id"],
            row["company"][:22],
            row["role"][:28],
            str(salary),
            "remote" if row["remote"] else row["location"][:14],
            row["note"][:26],
        )
    console.print(table)


@app.command("tailor-cv")
def tailor_cv_cmd(job_id: str = typer.Argument(..., help="Job ID or ID prefix.")) -> None:
    """Build the ATS friendly CV for one job: same facts, reordered for the posting."""
    from .tailor_cv import ensure

    cfg = load()
    with Store() as store:
        job = store.job(job_id)
    if job is None:
        _fail(f"job not found: {job_id}", "lamarin list")
    target = ensure(job, cfg)
    if not target:
        _fail(
            "CV could not be rendered. Install Chrome or set profile.name first.",
            'lamarin config set profile.name "Your Name"',
        )
    console.print(f"tailored CV: {target}")
    result = cvcheck.audit(cfg.profile, job)
    missing = result["keywords"]["missing"]
    extra = (" · missing: " + ", ".join(missing[:4])) if missing else ""
    console.print(f"ATS check: {result['score']}/100 ({result['label']}){extra}")
    console.print(f"details: lamarin cv-check {job.id[:8]}")


@approvals_app.command("list")
def approvals_list() -> None:
    """Show applications waiting for a yes."""
    with Store() as store:
        rows = store.pending_approvals()
    if not rows:
        console.print("[green]queue is empty[/]. Fill it: lamarin autopilot tick --search")
        return
    table = Table(header_style="bold")
    table.add_column("id", width=4)
    table.add_column("job", width=8)
    table.add_column("title", max_width=34)
    table.add_column("company", max_width=22)
    table.add_column("score", width=5, justify="right")
    for row in rows:
        payload = row["payload"]
        table.add_row(
            str(row["id"]),
            row["job_id"][:8],
            str(payload.get("title", ""))[:34],
            str(payload.get("company", ""))[:22],
            str(payload.get("score", "")),
        )
    console.print(table)
    console.print("approve one: lamarin approvals approve <id>")


@approvals_app.command("approve")
def approvals_approve(approval_id: int = typer.Argument(...)) -> None:
    """Approve one queued application; the next tick sends it."""
    with Store() as store:
        row = store.approval(approval_id)
        if row is None:
            _fail(f"approval {approval_id} not found", "lamarin approvals list")
        store.decide_approval(approval_id, "approved")
    console.print(f"approved: {approval_id}. Send it: lamarin autopilot tick")


@approvals_app.command("reject")
def approvals_reject(approval_id: int = typer.Argument(...)) -> None:
    """Drop one queued application."""
    with Store() as store:
        row = store.approval(approval_id)
        if row is None:
            _fail(f"approval {approval_id} not found", "lamarin approvals list")
        store.decide_approval(approval_id, "rejected")
    console.print(f"rejected: {approval_id}")


@autopilot_app.command("tick")
def autopilot_tick(
    force: bool = typer.Option(False, "--force", help="Ignore quiet hours and budget."),
    search: bool = typer.Option(False, "--search", help="Search first, then queue or apply."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """One autopilot pass: resume, queue, or send what is confident."""
    cfg = load()
    with Store() as store:
        summary = autopilot_mod.tick(store, cfg, force=force, search=search)
    if json_out:
        typer.echo(autopilot_mod.dump(summary))
    else:
        console.print(autopilot_mod.describe(summary))
        if summary.get("search_error"):
            console.print(f"[yellow]search failed[/]: {summary['search_error']}")


@autopilot_app.command("install")
def autopilot_install() -> None:
    """Install the systemd user timer (cron when systemd is absent)."""
    cfg = load()
    console.print(autopilot_mod.install(cfg))
    console.print(
        f'schedule: {cfg.autopilot.schedule} (edit: lamarin config set autopilot.schedule "0 9 * * 1-5")'
    )


@autopilot_app.command("uninstall")
def autopilot_uninstall() -> None:
    """Remove the timer and the cron line."""
    console.print(autopilot_mod.uninstall())


@autopilot_app.command("status")
def autopilot_status() -> None:
    """Timer state and kill switch."""
    info = autopilot_mod.status()
    console.print(
        f"installed: {info['installed']}  active: {info['active'] or '-'}  stopped: {info['stopped']}"
    )
    console.print(f"timer: {info['timer_file']}")


@autopilot_app.command("stop")
def autopilot_stop() -> None:
    """Kill switch: stop before the next application."""
    path = autopilot_mod.stop()
    console.print(f"stop switch on: {path}. Resume: lamarin autopilot resume")


@autopilot_app.command("resume")
def autopilot_resume() -> None:
    """Clear the kill switch."""
    console.print("resumed" if autopilot_mod.resume() else "kill switch was not on")


@app.command()
def smoke(
    count: int = typer.Option(300, "--count", "-n", help="Simulated applications."),
    model_sample: int = typer.Option(
        8, "--model-sample", help="Letters written by the bound model."
    ),
    report: str = typer.Option("~/lamarin-smoke-report.pdf", "--report", "-o"),
    json_out: str = typer.Option("", "--json", help="Also save the raw numbers."),
) -> None:
    """Run hundreds of simulated applications through the pipeline, write a PDF report."""
    from .smoke import run_and_save

    result = run_and_save(
        count, model_sample, Path(report), Path(json_out).expanduser() if json_out else None
    )
    console.print(
        f"scored {result['scoring']['n']} postings, letters {result['letters']['pass']}/"
        f"{result['letters']['n']} passed, forms "
        f"{sum(item['pass'] for item in result['forms'].values())}/"
        f"{sum(item['n'] for item in result['forms'].values())} passed, "
        f"model letters {result['model']['n']}"
    )
    console.print(f"report: {result['report']}")


if __name__ == "__main__":
    app()
