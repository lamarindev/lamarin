"""Table views and CSV export. All output is text, so it can be piped."""

from __future__ import annotations

import csv
import html
from pathlib import Path

from rich.console import Console
from rich.table import Table

from .models import Application, Job

console = Console()

STATUS_COLOR = {
    "submitted": "green",
    "ready": "yellow",
    "manual": "cyan",
    "draft": "white",
    "skipped": "dim",
    "failed": "red",
    "closed": "dim",
    "screening": "cyan",
    "interview": "green",
    "offer": "bold green",
    "rejected": "red",
    "ghosted": "dim",
}


def short(text: str, width: int) -> str:
    clean = " ".join((text or "").split())
    return clean if len(clean) <= width else clean[: width - 1] + "…"


def jobs_table(jobs: list[Job], title: str = "jobs", width: int | None = None) -> Table:
    """Job table that stays readable in a narrow terminal.

    Below 96 columns, location and posting date are dropped so a row does not wrap
    into three lines. One job per row, always. The width defaults to the console, so
    every caller gets the narrow layout without asking for it.
    """
    width = width if width is not None else console.width
    narrow = width < 96
    posisi_width = max(18, width - 71) if narrow else 34
    table = Table(title=f"{title} ({len(jobs)})", header_style="bold")
    table.add_column("id", style="dim", width=8, no_wrap=True)
    table.add_column("score", justify="right", width=5, no_wrap=True)
    table.add_column("title", max_width=posisi_width, no_wrap=True)
    table.add_column("company", max_width=22, no_wrap=True)
    table.add_column("portal", width=9, no_wrap=True)
    if not narrow:
        table.add_column("location", max_width=16, no_wrap=True)
        table.add_column("posted", width=10, no_wrap=True)
    for job in jobs:
        cells = [
            job.id[:8],
            str(job.score),
            short(job.title, posisi_width),
            short(job.company, 22),
            job.portal,
        ]
        if not narrow:
            cells += [short(job.location, 16), job.posted_at or "-"]
        table.add_row(*cells)
    return table


def apps_table(rows: list[tuple[Application, Job]], width: int | None = None) -> Table:
    width = width if width is not None else console.width
    narrow = width < 96
    table = Table(title=f"applications ({len(rows)})", header_style="bold")
    table.add_column("id", style="dim", width=8, no_wrap=True)
    table.add_column("status", width=10, no_wrap=True)
    table.add_column("mode", width=9, no_wrap=True)
    table.add_column("title", max_width=30 if narrow else 32, no_wrap=True)
    table.add_column("company", max_width=18 if narrow else 20, no_wrap=True)
    if not narrow:
        table.add_column("created", width=16, no_wrap=True)
    for app, job in rows:
        cells = [
            job.id[:8],
            f"[{STATUS_COLOR.get(app.status, 'white')}]{app.status}[/]",
            app.mode,
            short(job.title, 32),
            short(job.company, 20),
        ]
        if not narrow:
            cells.append(app.created_at[:16].replace("T", " "))
        table.add_row(*cells)
    return table


def export_csv(rows: list[tuple[Application, Job]], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "job_id",
                "portal",
                "title",
                "company",
                "location",
                "score",
                "url",
                "status",
                "mode",
                "created",
                "sent",
                "notes",
            ]
        )
        for app, job in rows:
            writer.writerow(
                [
                    job.id,
                    job.portal,
                    job.title,
                    job.company,
                    job.location,
                    job.score,
                    job.url,
                    app.status,
                    app.mode,
                    app.created_at,
                    app.submitted_at,
                    app.note,
                ]
            )
    return path


PANEL_CSS = """
body{font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;color:#111;background:#fff;
     margin:0 auto;max-width:1080px;padding:28px}
h1{font-size:20px;margin:0 0 4px}
p.sum{margin:0 0 24px;color:#444}
h2{font-size:14px;text-transform:uppercase;letter-spacing:.06em;margin:28px 0 8px}
table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}
th{font-weight:600;border-bottom:2px solid #111}
td.n{text-align:right}
a{color:#111}
tr:hover td{background:#fafafa}
.empty{color:#666}
"""


def _cell(value: object) -> str:
    return html.escape(str(value if value is not None else ""))


def _link(url: str, label: str = "open") -> str:
    safe = _cell(url)
    if not safe:
        return ""
    return f'<a href="{safe}" rel="noreferrer">{_cell(label)}</a>'


def panel_html(rows: list[tuple[Application, Job]], jobs: list[Job], stats: dict[str, int]) -> str:
    """One static HTML page: what you applied to, what you have not touched."""
    summary = " | ".join(f"{_cell(k)}: {_cell(v)}" for k, v in stats.items())
    applied = []
    for app, job in rows:
        applied.append(
            "<tr>"
            f"<td>{_cell(app.status)}</td>"
            f"<td>{_cell(job.title)}</td>"
            f"<td>{_cell(job.company)}</td>"
            f"<td>{_cell(job.portal)}</td>"
            f"<td class='n'>{_cell(job.score)}</td>"
            f"<td>{_cell(app.created_at[:16].replace('T', ' '))}</td>"
            f"<td>{_cell(app.note[:90])}</td>"
            f"<td>{_link(job.url)}</td>"
            "</tr>"
        )
    pending = []
    for job in jobs:
        pending.append(
            "<tr>"
            f"<td class='n'>{_cell(job.score)}</td>"
            f"<td>{_cell(job.title)}</td>"
            f"<td>{_cell(job.company)}</td>"
            f"<td>{_cell(job.portal)}</td>"
            f"<td>{_cell(job.location)}</td>"
            f"<td>{_cell(job.posted_at)}</td>"
            f"<td>{_link(job.url)}</td>"
            "</tr>"
        )

    applied_head = (
        "<tr><th>status</th><th>title</th><th>company</th><th>portal</th>"
        "<th>score</th><th>created</th><th>notes</th><th></th></tr>"
    )
    pending_head = (
        "<tr><th>score</th><th>title</th><th>company</th><th>portal</th>"
        "<th>location</th><th>posted</th><th></th></tr>"
    )
    applied_body = "".join(applied) or (
        "<tr><td class='empty' colspan='8'>no applications yet</td></tr>"
    )
    pending_body = "".join(pending) or (
        "<tr><td class='empty' colspan='7'>no saved jobs yet</td></tr>"
    )
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<title>lamarin</title><style>"
        + PANEL_CSS
        + "</style></head><body><h1>lamarin</h1>"
        + f"<p class='sum'>{summary}</p>"
        + "<h2>applications</h2><table><thead>"
        + applied_head
        + "</thead><tbody>"
        + applied_body
        + "</tbody></table>"
        + "<h2>not touched yet</h2><table><thead>"
        + pending_head
        + "</thead><tbody>"
        + pending_body
        + "</tbody></table></body></html>"
    )
