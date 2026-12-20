"""lamarin TUI.

Started by `lamarin` with no arguments. One bar carries the version and the live
counters, the left pane lists jobs, the right pane holds the selected posting,
the log underneath says what the agent is doing.

Search and apply run on a worker thread so the screen keeps responding.
"""

from __future__ import annotations

from datetime import date

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import DataTable, Footer, Input, RichLog, Static

from . import __version__
from .config import load
from .models import Job, plain
from .runner import Runner
from .store import Store
from .tailor import save_letter, write_letter

ACCENT = "#7dd3fc"
MUTED = "#93a1b0"
OK = "#34d399"
WARN = "#fbbf24"
BAD = "#f87171"
TEXT = "#d6dde6"
RULE = "#26313d"

DEFAULT_BOARDS = "kalibrr,glints,dealls,ats"

COL_SCORE = 5
COL_TITLE = 34
COL_COMPANY = 16
COL_BOARD = 8
COL_CLOSES = 7


def score_style(score: int) -> str:
    if score >= 70:
        return ACCENT
    if score >= 50:
        return WARN
    return MUTED


def meter(score: int) -> str:
    """Five cells, one per 20 points. A zero score means the job was never scored."""
    if score <= 0:
        return "·"
    filled = max(1, min(5, round(score / 20)))
    return "█" * filled + "░" * (5 - filled)


def closes_label(job: Job) -> tuple[str, str]:
    """Days until the posting closes, plus the colour that urgency deserves."""
    if not job.closes_at:
        return "", MUTED
    try:
        day = date.fromisoformat(job.closes_at[:10])
    except ValueError:
        return job.closes_at[:COL_CLOSES], MUTED
    days = (day - date.today()).days
    if days < 0:
        return "closed", BAD
    if days == 0:
        return "today", BAD
    return f"{days}d", BAD if days <= 2 else MUTED


def clip(value: str, width: int) -> str:
    value = " ".join((value or "").split())
    if len(value) <= width:
        return value
    return value[: width - 1] + "…"


def short_link(url: str, width: int = 64) -> str:
    stripped = url.split("://", 1)[-1]
    stripped = stripped.split("?", 1)[0]
    return clip(stripped, width)


def detail_text(job: Job, width: int = 44) -> Text:
    text = Text()
    text.append(job.title + "\n", style=f"bold {TEXT}")
    where = " · ".join(p for p in (job.company, job.portal, job.location) if p)
    text.append(where + "\n\n", style=MUTED)

    text.append("score ", style=MUTED)
    if job.score > 0:
        text.append(meter(job.score), style=score_style(job.score))
        text.append(f" {job.score}", style=f"bold {score_style(job.score)}")
    else:
        text.append("not scored yet", style=MUTED)
    if job.posted_at:
        text.append(f"   posted {job.posted_at[:10]}", style=MUTED)
    label, colour = closes_label(job)
    if label:
        text.append("   closes ", style=MUTED)
        text.append(label, style=colour)

    if job.notes:
        text.append("\n\n")
        for note in job.notes[:8]:
            text.append(f"  {note}\n", style=MUTED)

    if job.description:
        text.append("\n" + "─" * 30 + "\n", style=RULE)
        text.append(plain(job.description)[:900] + "\n", style=TEXT)
    if job.url:
        text.append("\n" + short_link(job.url, width) + "\n", style=f"underline {ACCENT}")
    return text


def empty_text() -> Text:
    text = Text()
    text.append("no jobs in the database yet\n\n", style=f"bold {TEXT}")
    text.append("press ", style=MUTED)
    text.append("/", style=ACCENT)
    text.append(" and type a role, then enter.\n", style=MUTED)
    text.append(
        "the search runs kalibrr, glints, dealls, karir, kitalulus, loker.id,\n", style=MUTED
    )
    text.append("tech in asia and the company ats boards.\n", style=MUTED)
    return text


class LamarinApp(App[None]):
    TITLE = f"lamarin v{__version__}"
    SUB_TITLE = "apply from the terminal"
    CSS = f"""
    Screen {{ background: #0b1016; color: {TEXT}; }}
    #bar {{ height: 1; background: #111823; padding: 0 1; }}
    #brand {{ width: auto; }}
    #counters {{ width: 1fr; content-align: right middle; color: {MUTED}; }}
    #query {{ height: 3; margin: 0; border: tall {RULE}; background: #111823; }}
    #panes {{ height: 1fr; }}
    #left {{ width: 60%; }}
    #right {{ width: 40%; }}
    DataTable {{ height: 1fr; border: tall {RULE}; background: #111823; }}
    #detail {{ height: 1fr; border: tall {RULE}; padding: 0 1; background: #111823; }}
    #log {{ height: 8; border: tall {RULE}; padding: 0 1; background: #111823; }}
    #status {{ height: 1; padding: 0 1; background: #111823; color: {MUTED}; }}
    """
    BINDINGS = [
        Binding("slash", "focus_search", "search"),
        Binding("ctrl+s", "search", "search now"),
        Binding("a", "apply", "apply"),
        Binding("t", "tailor", "letter"),
        Binding("m", "mark", "mark"),
        Binding("r", "reload", "reload"),
        Binding("escape", "focus_table", "list"),
        Binding("q", "quit", "quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.jobs: list[Job] = []
        self.busy = ""
        self.title_col = None
        self.closes_col = None
        self.has_closes = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="bar"):
            yield Static(
                f"[b {ACCENT}]lamarin v{__version__}[/]  [{MUTED}]apply from the terminal[/]",
                id="brand",
            )
            yield Static("", id="counters")
        yield Input(placeholder="search jobs, e.g. backend   (enter to run)", id="query")
        with Horizontal(id="panes"):
            with Vertical(id="left"):
                yield DataTable(id="jobs", cursor_type="row", zebra_stripes=True)
            with VerticalScroll(id="right"):
                yield Static(empty_text(), id="detail")
                yield RichLog(id="log", markup=True, wrap=True)
        yield Static("", id="status")
        yield Footer()

    def on_resize(self) -> None:
        if self.is_mounted:
            self.fit_columns()
            self.render_rows()

    def on_mount(self) -> None:
        table = self.query_one("#jobs", DataTable)
        table.add_column("score", width=COL_SCORE)
        self.title_col = table.add_column("title", width=COL_TITLE)
        table.add_column("company", width=COL_COMPANY)
        table.add_column("board", width=COL_BOARD)
        self.fit_columns()
        self.reload_jobs()
        self.log_line(f"[{ACCENT}]ready[/]. press / to search, enter to run")
        table.focus()

    # util
    def log_line(self, message: str) -> None:
        self.query_one("#log", RichLog).write(message)

    def counters(self) -> None:
        cfg = load()
        with Store() as store:
            stats = store.stats()
        quota = f"{stats.get('submitted', 0)}/{cfg.apply.daily_cap}"
        mode = "submit off" if cfg.apply.never_submit else "submit on"
        busy = f"  [b {ACCENT}]{self.busy}[/]  " if self.busy else "  "
        profil = "" if cfg.profile.name else " · [b]no profile yet, run lamarin init[/]"
        self.query_one("#counters", Static).update(
            f"jobs {stats['jobs']} · applied {stats['applications']} · quota {quota}"
            f" · {len(cfg.ats.boards)} ats boards · {mode}{profil}{busy}"
        )

    def status_line(self) -> None:
        job = self.selected()
        if job is None:
            self.query_one("#status", Static).update("no selection")
            return
        label, _ = closes_label(job)
        parts = [clip(job.title, 52), job.company, job.portal]
        if label:
            parts.append(f"closes {label}")
        if job.salary:
            parts.append(job.salary)
        self.query_one("#status", Static).update(" · ".join(p for p in parts if p))

    def reload_jobs(self) -> None:
        with Store() as store:
            self.jobs = store.jobs(limit=200, unapplied=False)
        self.sync_closes_column()
        self.render_rows()
        table = self.query_one("#jobs", DataTable)
        if self.jobs:
            table.move_cursor(row=0)
            self.show_job(0)
        else:
            self.query_one("#detail", Static).update(empty_text())
        self.counters()
        self.status_line()
        table.focus()

    def render_rows(self) -> None:
        """Draw the rows with the column widths the terminal can afford."""
        table = self.query_one("#jobs", DataTable)
        title_w, _ = self.pane_widths()
        table.clear()
        for job in self.jobs:
            label, colour = closes_label(job)
            cells = [
                Text(meter(job.score), style=score_style(job.score)),
                clip(job.title, title_w - 1),
                clip(job.company, COL_COMPANY - 1),
                job.portal[:COL_BOARD],
            ]
            if self.has_closes:
                cells.append(Text(label, style=colour))
            table.add_row(*cells, key=job.id)

    def sync_closes_column(self) -> None:
        """Only show the closing column when at least one job carries a date.

        A column that is empty for every row is noise, so it appears when the
        data earns it and disappears when it does not.
        """
        wanted = any(job.closes_at for job in self.jobs)
        table = self.query_one("#jobs", DataTable)
        if wanted == self.has_closes:
            return
        if wanted:
            self.closes_col = table.add_column("closes", width=COL_CLOSES)
        elif self.closes_col is not None:
            table.remove_column(self.closes_col)
            self.closes_col = None
        self.has_closes = wanted

    def pane_widths(self) -> tuple[int, int]:
        """Split the terminal between the table and the detail pane.

        The table gets a fixed share, the title column absorbs whatever is left
        so the last column is never clipped at 80 or 120 columns.
        """
        total = max(60, self.size.width)
        left = int(total * 0.6) - 4
        extra = COL_CLOSES if getattr(self, "has_closes", False) else 0
        title = max(18, left - (COL_SCORE + COL_COMPANY + COL_BOARD + extra + 5))
        right = max(30, total - left - 6)
        return title, right

    def fit_columns(self) -> None:
        title, _ = self.pane_widths()
        table = self.query_one("#jobs", DataTable)
        key = self.title_col
        if key is not None:
            table.columns[key].width = title

    def show_job(self, row: int) -> None:
        if 0 <= row < len(self.jobs):
            _, right = self.pane_widths()
            self.query_one("#detail", Static).update(detail_text(self.jobs[row], right - 4))

    def selected(self) -> Job | None:
        table = self.query_one("#jobs", DataTable)
        if not self.jobs or table.cursor_row < 0:
            return None
        row = table.cursor_row
        if row >= len(self.jobs):
            return None
        return self.jobs[row]

    # events
    @on(Input.Submitted, "#query")
    def search_from_input(self, event: Input.Submitted) -> None:
        query = event.value.strip()
        if query:
            self.run_search(query)

    @on(DataTable.RowHighlighted, "#jobs")
    def show_detail(self, event: DataTable.RowHighlighted) -> None:
        self.show_job(event.cursor_row)
        self.status_line()

    # actions
    def action_focus_search(self) -> None:
        self.query_one("#query", Input).focus()

    def action_focus_table(self) -> None:
        self.query_one("#jobs", DataTable).focus()

    def action_search(self) -> None:
        query = self.query_one("#query", Input).value.strip()
        if query:
            self.run_search(query)
        else:
            self.action_focus_search()
            self.log_line(f"[{WARN}]type a keyword first[/]")

    def action_reload(self) -> None:
        self.reload_jobs()
        self.log_line(f"[{MUTED}]list reloaded[/]")

    def action_tailor(self) -> None:
        job = self.selected()
        if job is None:
            return
        cfg = load()
        letter, source = write_letter(job, cfg)
        path = save_letter(job, letter)
        self.log_line(f"[{OK}]letter ready[/] ({source}) {path.name}")
        self.query_one("#detail", Static).update(
            detail_text(job) + Text("\n\n" + letter, style=MUTED)
        )

    def action_apply(self) -> None:
        job = self.selected()
        if job is None:
            return
        self.log_line(f"[{ACCENT}]open {job.portal}: {job.title[:40]}[/]")
        self.run_apply(job.id)

    def action_mark(self) -> None:
        job = self.selected()
        if job is None:
            return
        with Store() as store:
            store.mark(job.id, "submitted", "marked by hand from the TUI")
        self.log_line(f"[{OK}]marked as sent[/] {job.title[:40]}")
        self.reload_jobs()

    # workers
    @work(thread=True, exclusive=True)
    def run_search(self, query: str) -> None:
        payload = f"searching '{query}'"

        def start() -> None:
            self.busy = payload
            self.counters()
            self.log_line(f"[{ACCENT}]{payload} ...[/]")

        self.call_from_thread(start)
        cfg = load()
        store = Store()
        runner = Runner(cfg, store, quiet=False)
        try:
            found = runner.search(query, DEFAULT_BOARDS, 12, 0)
        except Exception as exc:  # noqa: BLE001 - show it, do not kill the TUI
            self.call_from_thread(self.log_line, f"[{BAD}]failed: {type(exc).__name__} {exc}[/]")
            self.call_from_thread(self.finish_busy)
            return
        finally:
            runner.close()
        self.call_from_thread(self.log_line, f"[{OK}]{len(found)} jobs[/]")
        self.call_from_thread(self.finish_busy)
        self.call_from_thread(self.reload_jobs)

    @work(thread=True, exclusive=True)
    def run_apply(self, job_id: str) -> None:
        cfg = load()
        # the human pressed a in the table, that is the consent to send
        send = bool(cfg.apply.submit_on_apply)
        cfg.apply.never_submit = not send
        if send:
            cfg.apply.auto_ack = True
        store = Store()
        job = store.job(job_id)
        if job is None:
            store.close()
            self.call_from_thread(self.log_line, f"[{BAD}]job is gone from the database[/]")
            return
        runner = Runner(cfg, store, quiet=False)
        try:
            results = runner.apply([job], "auto" if send else "assisted", min_score=0, gap=False)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.log_line, f"[{BAD}]failed: {type(exc).__name__} {exc}[/]")
            return
        finally:
            runner.close()
        for app in results:
            style = OK if app.status in ("ready", "submitted") else WARN
            self.call_from_thread(self.log_line, f"[{style}]{app.status}[/] {app.note[:120]}")
        self.call_from_thread(self.reload_jobs)

    def finish_busy(self) -> None:
        self.busy = ""
        self.counters()


def run() -> None:
    LamarinApp().run()
