"""Tampilan tabel dan ekspor CSV. Semua keluaran teks, jadi bisa dipipe."""
from __future__ import annotations

import csv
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
}


def short(text: str, width: int) -> str:
    clean = " ".join((text or "").split())
    return clean if len(clean) <= width else clean[: width - 1] + "…"


def jobs_table(jobs: list[Job], title: str = "lowongan") -> Table:
    table = Table(title=f"{title} ({len(jobs)})", show_lines=False, header_style="bold")
    table.add_column("id", style="dim", width=8, no_wrap=True)
    table.add_column("skor", justify="right", width=4)
    table.add_column("posisi", max_width=34)
    table.add_column("perusahaan", max_width=22)
    table.add_column("portal", width=9)
    table.add_column("lokasi", max_width=16)
    table.add_column("posting", width=10)
    for job in jobs:
        table.add_row(
            job.id[:8],
            str(job.score),
            short(job.title, 34),
            short(job.company, 22),
            job.portal,
            short(job.location, 16),
            job.posted_at or "-",
        )
    return table


def apps_table(rows: list[tuple[Application, Job]]) -> Table:
    table = Table(title=f"lamaran ({len(rows)})", header_style="bold")
    table.add_column("id", style="dim", width=8, no_wrap=True)
    table.add_column("status", width=10)
    table.add_column("mode", width=9)
    table.add_column("posisi", max_width=32)
    table.add_column("perusahaan", max_width=20)
    table.add_column("dibuat", width=16)
    for app, job in rows:
        table.add_row(
            job.id[:8],
            f"[{STATUS_COLOR.get(app.status, 'white')}]{app.status}[/]",
            app.mode,
            short(job.title, 32),
            short(job.company, 20),
            app.created_at[:16].replace("T", " "),
        )
    return table


def export_csv(rows: list[tuple[Application, Job]], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "job_id",
                "portal",
                "posisi",
                "perusahaan",
                "lokasi",
                "skor",
                "url",
                "status",
                "mode",
                "dibuat",
                "dikirim",
                "catatan",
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
