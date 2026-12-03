"""lamarin CLI.

Every command does one job. If you need something more involved, chain them
yourself: search first, look, then apply.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer
from rich.panel import Panel
from rich.table import Table

from . import __version__, paths
from . import doctor as doctor_mod
from .answers import normalise, resolve
from .config import Config, load, save
from .human import Rate
from .models import STATUSES
from .portals import PORTALS
from .portals.ats import SUPPORTED as ATS_KINDS
from .portals.ats import parse_board
from .report import apps_table, console, export_csv, jobs_table, panel_html
from .runner import DEFAULT_PORTALS, Runner
from .store import Store
from .tailor import save_letter, write_letter

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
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

HOME = {
    "kalibrr": "https://www.kalibrr.com/",
    "glints": "https://glints.com/id",
    "dealls": "https://dealls.com/",
    "jobstreet": "https://id.jobstreet.com/",
    "linkedin": "https://www.linkedin.com/login",
}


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


def show_profile(cfg: Config, title: str = "profile") -> None:
    """One table with the fields a form actually asks about."""
    table = Table(header_style="bold", title=title)
    table.add_column("field", width=14)
    table.add_column("value", max_width=58)
    for key in PROFILE_ROWS:
        value = getattr(cfg.profile, key, "")
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        table.add_row(key, str(value) if str(value).strip() else "[dim]empty[/]")
    console.print(table)


def fill_from_cv(cfg: Config, cv: str = "", overwrite: bool = False) -> int:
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
    show_profile(cfg, title=f"read from {path.name}")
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
    console.print(Panel.fit(f"config: {target}\nCV: {profile.cv_path or 'not set'}"))
    console.print('next: [bold]lamarin login kalibrr[/], then [bold]lamarin search "backend"[/]')


@app.command()
def doctor(
    root: str = typer.Argument(".", help="Repo root to check."),
    no_browser: bool = typer.Option(
        False, "--no-browser", help="Only scan for secrets, skip the Chrome and profile checks."
    ),
) -> None:
    """Check for leaked credentials and personal data before you push."""
    findings, problems = doctor_mod.run(Path(root))
    if not no_browser:
        problems = problems + doctor_mod.check_browser()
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
        console.print("[yellow]no jobs passed the filter[/]")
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
        console.print("[yellow]no saved jobs yet. Run search first.[/]")
        return
    console.print(jobs_table(jobs, "saved", console.width))


@app.command()
def tailor(job_id: str = typer.Argument(..., help="Job ID or ID prefix.")) -> None:
    """Draft a cover letter for one job, without sending anything."""
    cfg = load()
    with Store() as store:
        job = store.job(job_id)
    if job is None:
        console.print("[red]job not found[/]")
        raise typer.Exit(code=1)
    letter, source = write_letter(job, cfg)
    path = save_letter(job, letter)
    console.print(Panel(letter, title=f"{job.title} @ {job.company}", subtitle=f"source: {source}"))
    console.print(f"saved: {path}")


@app.command()
def apply(
    ids: list[str] = typer.Argument(None, help="Job ID, more than one is fine."),
    mode: str = typer.Option("", "--mode", "-m", help="manual/assisted/auto."),
    min_score: int = typer.Option(-1, "--min-score", "-s", help="-1 uses config."),
    force: bool = typer.Option(False, "--force", help="Ignore quiet hours."),
    submit: bool = typer.Option(False, "--submit", help="Let the agent press the send button."),
    again: bool = typer.Option(
        False, "--again", help="Apply even if this posting was done before."
    ),
    close: bool = typer.Option(False, "--close", help="Close the browser when the run ends."),
    url: str = typer.Option(
        "", "--url", help="Apply to a job from a link, without searching first."
    ),
) -> None:
    """Apply to saved jobs, or to one link you bring yourself."""
    from .link import enrich, job_from_url
    from .portals.base import http_client
    from .score import score_job

    if not ids and not url:
        console.print("[red]name at least one job ID, or use --url[/]")
        raise typer.Exit(code=1)
    cfg = load()
    cfg.apply.never_submit = not submit
    store = Store()
    results = []
    ids = ids or []
    jobs = [job for job in (store.job(job_id) for job_id in ids) if job is not None]
    if url:
        fresh = job_from_url(url)
        if fresh is None:
            console.print(f"[red]link not recognised[/]: {url}")
            raise typer.Exit(code=1)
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
        results = runner.apply(jobs, mode or None, threshold)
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
        results = runner.apply(jobs, mode or None, None if min_score < 0 else min_score)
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
        console.print("[yellow]no applications yet[/]")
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
    days: int = typer.Option(0, "--days", help="0 uses apply.follow_up_days."),
    json_out: bool = typer.Option(False, "--json", help="One JSON object per line."),
) -> None:
    """Applications sent a while ago with no answer. The ones worth chasing."""
    cfg = load()
    after = days or cfg.apply.follow_up_days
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
def login(portal: str = typer.Argument(..., help=f"One of: {', '.join(PORTALS)}.")) -> None:
    """Open the Chrome profile for that portal, log in by hand, then press Enter."""
    key = portal.lower()
    if key not in PORTALS:
        console.print(f"[red]unknown portal[/]. Choose: {', '.join(PORTALS)}")
        raise typer.Exit(code=1)
    from .browser import backend, open_browser

    paths.ensure_secrets()
    chrome = open_browser(key)
    chrome.start()
    console.print(f"engine: [bold]{backend()}[/]  profile: {chrome.profile}")
    page = chrome.page()
    page.goto(HOME.get(key, "about:blank"), wait_until="domcontentloaded", timeout=60000)
    console.print(
        f"{backend()} window with profile [bold]{key}[/] is open. "
        "Log in there, then press Enter here."
    )
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass
    chrome.close()
    console.print(f"session {key} saved in {paths.profile_dir(key)}")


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
def go(
    query: str = typer.Argument(..., help="Job keyword."),
    portal: str = typer.Option(",".join(DEFAULT_PORTALS), "--portal", "-p"),
    limit: int = typer.Option(15, "--limit", "-n", help="Jobs per portal."),
    count: int = typer.Option(5, "--count", "-j", help="How many applications to run."),
    mode: str = typer.Option("", "--mode", "-m"),
    min_score: int = typer.Option(-1, "--min-score", "-s"),
    force: bool = typer.Option(False, "--force", help="Ignore quiet hours."),
    submit: bool = typer.Option(False, "--submit", help="Let the agent press the send button."),
    again: bool = typer.Option(
        False, "--again", help="Apply even if this posting was done before."
    ),
    close: bool = typer.Option(False, "--close", help="Close the browser when the run ends."),
) -> None:
    """Search, show, then run the agent. This is the daily command."""
    cfg = load()
    cfg.apply.never_submit = not submit
    store = Store()
    runner = Runner(cfg, store, quiet=not force, again=again)
    results = []
    kept = False
    try:
        jobs = runner.search(query, portal, limit, 0)
        if not jobs:
            console.print("[yellow]no jobs[/]")
            return
        console.print(jobs_table(jobs[: max(count * 2, 8)], "search results"))
        threshold = cfg.apply.min_score if min_score < 0 else min_score
        shortlist = [job for job in jobs if job.score >= threshold][:count]
        if not shortlist:
            console.print(f"[yellow]nothing scored at least {threshold}[/]")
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
        results = runner.apply(shortlist, mode or None, threshold)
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
        f"captcha   : {'yes' if report.captcha else 'no'}",
        f"stopped   : {report.stopped}",
    ]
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


if __name__ == "__main__":
    app()
