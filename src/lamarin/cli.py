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
from .config import load, save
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


@app.command()
def init(
    force: bool = typer.Option(False, "--force", "-f", help="Overwrite the existing config."),
    nama: str = typer.Option("", "--name", help="Quick fill: full name."),
    email: str = typer.Option("", "--email", help="Quick fill: email."),
    phone: str = typer.Option("", "--phone", help="Quick fill: phone/WhatsApp number."),
    kota: str = typer.Option("", "--city", help="Quick fill: city of residence."),
    skill: str = typer.Option("", "--skill", help="Quick fill: skills, comma separated."),
    cv: str = typer.Option("", "--cv", help="Quick fill: path to CV PDF."),
    cepat: bool = typer.Option(False, "--quick", help="Use the given values, no questions."),
) -> None:
    """Fill in profile and preferences. Once.

    Without a terminal, use --name and friends: `lamarin init --name "Name" --quick`.
    """
    paths.ensure()
    cfg = load()
    if cfg.profile.name and not force:
        console.print(
            f"[yellow]config already exists[/] for {cfg.profile.name}. "
            "Use --force to fill it again."
        )
        raise typer.Exit()
    isi_cepat = any((nama, email, phone, kota, skill, cv, cepat))
    if isi_cepat:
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
        console.print(Panel.fit(f"config: {paths.CONFIG_FILE}\nname: {profile.name or 'empty'}"))
        console.print(
            'next: [bold]lamarin login kalibrr[/], then [bold]lamarin search "backend"[/]'
        )
        return
    if not sys.stdin.isatty():
        console.print(
            "[red]no terminal for questions[/]. Use: "
            'lamarin init --name "Your Name" --email nama@contoh.id --quick'
        )
        raise typer.Exit(code=2)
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
    tanpa_browser: bool = typer.Option(
        False, "--no-browser", help="Only scan for secrets, skip the Chrome and profile checks."
    ),
) -> None:
    """Check for leaked credentials and personal data before you push."""
    findings, problems = doctor_mod.run(Path(root))
    if not tanpa_browser:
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
    url: str = typer.Option(
        "", "--url", help="Apply to a job from a link, without searching first."
    ),
) -> None:
    """Apply to saved jobs, or to one link you bring yourself."""
    from .link import job_from_url

    if not ids and not url:
        console.print("[red]name at least one job ID, or use --url[/]")
        raise typer.Exit(code=1)
    cfg = load()
    cfg.apply.never_submit = not submit
    store = Store()
    ids = ids or []
    jobs = [job for job in (store.job(job_id) for job_id in ids) if job is not None]
    if url:
        fresh = job_from_url(url)
        if fresh is None:
            console.print(f"[red]link not recognised[/]: {url}")
            raise typer.Exit(code=1)
        store.upsert(fresh)
        store.score(fresh)
        jobs.append(store.job(fresh.id) or fresh)
        console.print(f"from link: [bold]{fresh.portal}[/] {fresh.url}")
    if not jobs:
        console.print("[red]no matching ID[/]")
        raise typer.Exit(code=1)
    runner = Runner(cfg, store, quiet=not force)
    try:
        results = runner.apply(jobs, mode or None, None if min_score < 0 else min_score)
        rows = [(app, store.job(app.job_id)) for app in results]
    finally:
        runner.close()
    if not results:
        console.print("[yellow]nothing applied[/]")
        return
    console.print(apps_table([(app, job) for app, job in rows if job is not None]))


@app.command()
def run(
    query: str = typer.Argument(..., help="Search keyword."),
    portal: str = typer.Option(",".join(DEFAULT_PORTALS), "--portal", "-p"),
    limit: int = typer.Option(15, "--limit", "-n"),
    mode: str = typer.Option("", "--mode", "-m"),
    min_score: int = typer.Option(-1, "--min-score", "-s"),
    force: bool = typer.Option(False, "--force", help="Ignore quiet hours."),
) -> None:
    """Search then immediately apply to the jobs that score high enough."""
    cfg = load()
    store = Store()
    runner = Runner(cfg, store, quiet=not force)
    try:
        jobs = runner.search(query, portal, limit, 0)
        if not jobs:
            console.print("[yellow]no jobs[/]")
            return
        console.print(jobs_table(jobs))
        results = runner.apply(jobs, mode or None, None if min_score < 0 else min_score)
        rows = [(app, store.job(app.job_id)) for app in results]
    finally:
        runner.close()
    if results:
        console.print(apps_table([(app, job) for app, job in rows if job is not None]))


@app.command()
def track(
    status: str = typer.Option("", "--status", help=f"Filter: {', '.join(STATUSES)}."),
) -> None:
    """Application history."""
    with Store() as store:
        rows = store.applications(status or None)
    if not rows:
        console.print("[yellow]no applications yet[/]")
        return
    console.print(apps_table(rows))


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
) -> None:
    """Search, show, then run the agent. This is the daily command."""
    cfg = load()
    cfg.apply.never_submit = not submit
    store = Store()
    runner = Runner(cfg, store, quiet=not force)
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
        if not typer.confirm(f"run the agent for {len(shortlist)} jobs?", default=True):
            console.print("cancelled")
            return
        results = runner.apply(shortlist, mode or None, threshold)
        rows = [(app, store.job(app.job_id)) for app in results]
    finally:
        runner.close()
    if not results:
        console.print("[yellow]nothing applied[/]")
        return
    console.print(apps_table([(app, job) for app, job in rows if job is not None]))
    stuck = [app for app in results if app.status == "ready"]
    if stuck:
        console.print(
            f"[yellow]{len(stuck)} stopped and wait for you[/]. Check: lamarin panel --open"
        )


@app.command()
def probe(
    job_id: str = typer.Argument("", help="Job ID or ID prefix."),
    url: str = typer.Option("", "--url", help="Check a job link you found yourself."),
) -> None:
    """Open one job, run the agent without submitting, report the scenario."""
    from .human import Human
    from .link import job_from_url
    from .portals.base import Ctx, http_client

    cfg = load()
    cfg.apply.never_submit = True
    store = Store()
    if url:
        job = job_from_url(url)
        if job is None:
            console.print(f"[red]link not recognised[/]: {url}")
            store.close()
            raise typer.Exit(code=1)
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
    try:
        app, report = portal.inspect(ctx, job, letter, "assisted")
    finally:
        if ctx.chrome is not None:
            ctx.chrome.close()
        ctx.client.close()
        store.close()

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
