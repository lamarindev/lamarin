"""TUI lamarin.

Dijalankan dengan `lamarin` tanpa argumen. Panel kiri untuk daftar lowongan, kanan untuk
isi satu lowongan, bawah untuk apa yang sedang dikerjakan agent.

Semua aksi berat (cari, lamar) jalan di worker thread supaya layar tidak membeku.
"""

from __future__ import annotations

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Header, Input, RichLog, Static

from .config import load
from .models import Job, plain
from .runner import Runner
from .store import Store
from .tailor import save_letter, write_letter

ACCENT = "#7dd3fc"
MUTED = "#8b98a5"
OK = "#34d399"
WARN = "#fbbf24"
BAD = "#f87171"
TEXT = "#d6dde6"

DEFAULT_BOARDS = "kalibrr,glints,dealls,ats"


def score_style(score: int) -> str:
    if score >= 70:
        return ACCENT
    if score >= 50:
        return WARN
    return MUTED


def detail_text(job: Job) -> Text:
    text = Text()
    text.append(job.title + "\n", style=f"bold {TEXT}")
    where = " · ".join(part for part in (job.company, job.portal, job.location) if part)
    text.append(where + "\n", style=MUTED)
    text.append(f"skor {job.score}", style=f"bold {score_style(job.score)}")
    if job.posted_at:
        text.append(f"  ·  posting {job.posted_at}", style=MUTED)
    if job.closes_at:
        style = BAD if job.closed() else MUTED
        text.append(f"  ·  tutup {job.closes_at}", style=style)
    text.append("\n\n")
    for note in job.notes[:8]:
        text.append(f"  {note}\n", style=MUTED)
    if job.description:
        text.append("\n" + plain(job.description)[:900] + "\n", style=TEXT)
    if job.url:
        text.append("\n" + job.url, style=f"underline {ACCENT}")
    return text


class LamarinApp(App[None]):
    TITLE = "lamarin"
    SUB_TITLE = "lamar dari terminal"
    CSS = f"""
    Screen {{ background: #0d1117; color: {TEXT}; }}
    #query {{ dock: top; margin: 0; border: tall #26313d; background: #111823; }}
    #panes {{ height: 1fr; }}
    #left {{ width: 60%; }}
    #right {{ width: 40%; }}
    DataTable {{ height: 1fr; border: tall #26313d; background: #111823; }}
    #detail {{ height: 1fr; border: tall #26313d; padding: 0 1; background: #111823; }}
    #log {{ height: 8; border: tall #26313d; padding: 0 1; background: #111823; }}
    #status {{ height: 1; padding: 0 1; background: #111823; color: {MUTED}; }}
    """
    BINDINGS = [
        Binding("slash", "focus_search", "cari"),
        Binding("ctrl+s", "search", "cari sekarang"),
        Binding("a", "apply", "lamar"),
        Binding("t", "tailor", "surat"),
        Binding("m", "mark", "tandai"),
        Binding("r", "reload", "muat ulang"),
        Binding("q", "quit", "keluar"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.jobs: list[Job] = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Input(placeholder="cari lowongan, misal: backend   (enter untuk jalan)", id="query")
        with Horizontal(id="panes"):
            with Vertical(id="left"):
                yield DataTable(id="jobs", cursor_type="row", zebra_stripes=True)
            with Vertical(id="right"):
                yield Static("pilih lowongan di kiri", id="detail")
                yield RichLog(id="log", markup=True, wrap=True)
        yield Static("", id="status")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#jobs", DataTable)
        table.add_column("skor", width=5)
        table.add_column("posisi", width=32)
        table.add_column("perusahaan", width=22)
        table.add_column("portal", width=9)
        self.reload_jobs()
        self.log_line(f"[{ACCENT}]siap[/]. tekan / untuk cari, enter untuk jalan")
        self.query_one("#jobs", DataTable).focus()

    # util
    def log_line(self, message: str) -> None:
        self.query_one("#log", RichLog).write(message)

    def set_status(self) -> None:
        cfg = load()
        with Store() as store:
            stats = store.stats()
        quota = f"{stats.get('submitted', 0)}/{cfg.apply.daily_cap} hari ini"
        mode = "submit mati" if cfg.apply.never_submit else "submit boleh"
        self.query_one("#status", Static).update(
            f"lowongan {stats['lowongan']} · lamaran {stats['lamaran']} · kuota {quota}"
            f" · {mode} · board {len(cfg.ats.boards)} ats"
        )

    def reload_jobs(self) -> None:
        with Store() as store:
            self.jobs = store.jobs(limit=200, unapplied=False)
        table = self.query_one("#jobs", DataTable)
        table.clear()
        for job in self.jobs:
            table.add_row(
                Text(str(job.score), style=score_style(job.score), justify="right"),
                job.title[:32],
                job.company[:22],
                job.portal,
                key=job.id,
            )
        self.set_status()
        self.query_one("#jobs", DataTable).focus()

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
        job = self.selected()
        if job:
            self.query_one("#detail", Static).update(detail_text(job))

    # aksi
    def action_focus_search(self) -> None:
        self.query_one("#query", Input).focus()

    def action_search(self) -> None:
        query = self.query_one("#query", Input).value.strip()
        if query:
            self.run_search(query)
        else:
            self.action_focus_search()
            self.log_line(f"[{WARN}]isi kata kunci dulu[/]")

    def action_reload(self) -> None:
        self.reload_jobs()
        self.log_line(f"[{MUTED}]daftar dimuat ulang[/]")

    def action_tailor(self) -> None:
        job = self.selected()
        if job is None:
            return
        cfg = load()
        letter, source = write_letter(job, cfg)
        path = save_letter(job, letter)
        self.log_line(f"[{OK}]surat siap[/] ({source}) {path.name}")
        self.query_one("#detail", Static).update(
            detail_text(job) + Text("\n\n" + letter, style=MUTED)
        )

    def action_apply(self) -> None:
        job = self.selected()
        if job is None:
            return
        self.log_line(f"[{ACCENT}]buka {job.portal}: {job.title[:40]}[/]")
        self.run_apply(job.id)

    def action_mark(self) -> None:
        job = self.selected()
        if job is None:
            return
        with Store() as store:
            store.mark(job.id, "submitted", "ditandai manual dari TUI")
        self.log_line(f"[{OK}]ditandai terkirim[/] {job.title[:40]}")
        self.reload_jobs()

    # workers
    @work(thread=True, exclusive=True)
    def run_search(self, query: str) -> None:
        self.call_from_thread(self.log_line, f"[{ACCENT}]cari '{query}' ...[/]")
        cfg = load()
        store = Store()
        runner = Runner(cfg, store, quiet=False)
        try:
            found = runner.search(query, DEFAULT_BOARDS, 12, 0)
        except Exception as exc:  # noqa: BLE001 - tampilkan, jangan matikan TUI
            self.call_from_thread(self.log_line, f"[{BAD}]gagal: {type(exc).__name__} {exc}[/]")
            return
        finally:
            runner.close()
        self.call_from_thread(self.log_line, f"[{OK}]{len(found)} lowongan[/]")
        self.call_from_thread(self.reload_jobs)

    @work(thread=True, exclusive=True)
    def run_apply(self, job_id: str) -> None:
        cfg = load()
        cfg.apply.never_submit = True
        store = Store()
        job = store.job(job_id)
        if job is None:
            store.close()
            self.call_from_thread(self.log_line, f"[{BAD}]lowongan hilang dari database[/]")
            return
        runner = Runner(cfg, store, quiet=False)
        try:
            results = runner.apply([job], "assisted", min_score=0, gap=False)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.log_line, f"[{BAD}]gagal: {type(exc).__name__} {exc}[/]")
            return
        finally:
            runner.close()
        for app in results:
            style = OK if app.status in ("ready", "submitted") else WARN
            self.call_from_thread(self.log_line, f"[{style}]{app.status}[/] {app.note[:120]}")
        self.call_from_thread(self.reload_jobs)


def run() -> None:
    LamarinApp().run()
