"""CLI lamarin.

Semua perintah punya satu pekerjaan. Kalau butuh yang lebih rumit, gabungkan
sendiri: search dulu, periksa, baru apply.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer
from rich.panel import Panel
from rich.table import Table

from . import doctor as doctor_mod
from . import paths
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
    help="Lamar kerja dari terminal. Tanpa argumen: buka TUI.",
)
config_app = typer.Typer(no_args_is_help=True, help="Config di ~/.config/lamarin.")
app.add_typer(config_app, name="config")
ats_app = typer.Typer(
    no_args_is_help=True, help="Board ATS perusahaan (Greenhouse, Lever, Ashby, Workday)."
)
app.add_typer(ats_app, name="ats")
answer_app = typer.Typer(no_args_is_help=True, help="Bank jawaban untuk pertanyaan form lamaran.")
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
def main(ctx: typer.Context) -> None:
    """Tanpa subperintah, lamarin membuka TUI. Di pipa atau cron, yang keluar bantuan."""
    if ctx.invoked_subcommand is not None:
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        console.print(ctx.get_help())
        raise typer.Exit()
    from .tui import run

    run()


@app.command()
def tui() -> None:
    """Buka TUI berwarna, sama seperti menjalankan lamarin tanpa argumen."""
    from .tui import run

    run()


def _runner() -> Runner:
    return Runner(load(), Store())


@app.command()
def init(
    force: bool = typer.Option(False, "--force", "-f", help="Timpa config yang sudah ada."),
    nama: str = typer.Option("", "--nama", help="Isi cepat: nama lengkap."),
    email: str = typer.Option("", "--email", help="Isi cepat: email."),
    phone: str = typer.Option("", "--phone", help="Isi cepat: nomor HP/WA."),
    kota: str = typer.Option("", "--kota", help="Isi cepat: kota domisili."),
    skill: str = typer.Option("", "--skill", help="Isi cepat: skill, pisah koma."),
    cv: str = typer.Option("", "--cv", help="Isi cepat: path CV PDF."),
    cepat: bool = typer.Option(False, "--cepat", help="Pakai isian yang ada, tanpa tanya."),
) -> None:
    """Isi profil dan preferensi. Sekali saja.

    Tanpa terminal, pakai --nama dan kawan-kawan: `lamarin init --nama "Nama" --cepat`.
    """
    paths.ensure()
    cfg = load()
    if cfg.profile.name and not force:
        console.print(
            f"[yellow]config sudah ada[/] untuk {cfg.profile.name}. Pakai --force buat isi ulang."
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
        console.print(Panel.fit(f"config: {paths.CONFIG_FILE}\nnama: {profile.name or 'kosong'}"))
        console.print(
            'lanjut: [bold]lamarin login kalibrr[/], lalu [bold]lamarin search "backend"[/]'
        )
        return
    if not sys.stdin.isatty():
        console.print(
            "[red]tidak ada terminal untuk tanya jawab[/]. Pakai: "
            'lamarin init --nama "Nama Kamu" --email nama@contoh.id --cepat'
        )
        raise typer.Exit(code=2)
    profile = cfg.profile
    profile.name = typer.prompt("Nama lengkap")
    profile.email = typer.prompt("Email", default=profile.email or "")
    profile.phone = typer.prompt("Nomor HP/WA", default=profile.phone or "")
    profile.city = typer.prompt("Kota domisili", default=profile.city or "")
    profile.headline = typer.prompt("Headline singkat", default=profile.headline or "")
    profile.years = float(typer.prompt("Pengalaman (tahun)", default=str(profile.years or 1)))
    profile.seniority = typer.prompt("Level (intern/junior/mid/senior)", default=profile.seniority)
    profile.skills = _split(
        typer.prompt("Skill, pisah koma", default=", ".join(profile.skills) or "python, sql")
    )
    profile.roles = _split(
        typer.prompt(
            "Posisi yang dicari, pisah koma",
            default=", ".join(profile.roles) or "backend, data analyst",
        )
    )
    profile.locations = _split(
        typer.prompt(
            "Lokasi yang mau, pisah koma", default=", ".join(profile.locations) or profile.city
        )
    )
    profile.salary_floor = int(
        typer.prompt(
            "Gaji minimum (juta per bulan, 0 kalau bebas)", default=str(profile.salary_floor)
        )
    )
    profile.cv_path = typer.prompt("Path CV PDF", default=profile.cv_path or "")
    profile.country = typer.prompt("Negara", default=profile.country)
    profile.birth_date = typer.prompt(
        "Tanggal lahir YYYY-MM-DD (kosongkan kalau tidak mau diisi otomatis)",
        default=profile.birth_date,
    )
    profile.gender = typer.prompt(
        "Jenis kelamin (L/P, kosongkan kalau tidak mau)", default=profile.gender
    )
    profile.education = typer.prompt("Pendidikan terakhir", default=profile.education or "S1")
    profile.major = typer.prompt("Jurusan", default=profile.major)
    profile.gpa = typer.prompt("IPK", default=profile.gpa)
    profile.grad_year = typer.prompt("Tahun lulus", default=profile.grad_year)
    profile.expected_salary = typer.prompt(
        "Ekspektasi gaji (tulis apa adanya, misal Rp 9.000.000)", default=profile.expected_salary
    )
    profile.availability = typer.prompt("Bisa mulai / notice period", default=profile.availability)
    profile.relocate = typer.confirm("Bersedia ditempatkan di luar kota?", default=profile.relocate)
    profile.shift_ok = typer.confirm("Bersedia kerja shift atau lembur?", default=profile.shift_ok)
    profile.linkedin = typer.prompt("LinkedIn", default=profile.linkedin)
    profile.github = typer.prompt("GitHub", default=profile.github)
    profile.portfolio = typer.prompt("Portfolio/website", default=profile.portfolio)
    profile.blacklist = _split(
        typer.prompt("Kata yang bikin skip, pisah koma", default=", ".join(profile.blacklist))
    )
    cfg.ats.boards = _split(
        typer.prompt(
            "Board ATS perusahaan, pisah koma (kosongkan kalau tidak)",
            default=", ".join(cfg.ats.boards),
        )
    )
    provider = typer.prompt(
        "Provider surat lamaran (none/openai/ollama)", default=cfg.llm.provider
    ).strip()
    cfg.llm.provider = provider
    if provider not in ("none", "", "ollama"):
        cfg.llm.base_url = typer.prompt("base_url", default=cfg.llm.base_url)
        cfg.llm.model = typer.prompt("model", default=cfg.llm.model)
        cfg.llm.api_key_env = typer.prompt("nama variabel API key", default=cfg.llm.api_key_env)
    target = save(cfg)
    console.print(Panel.fit(f"config: {target}\nCV: {profile.cv_path or 'belum diisi'}"))
    console.print('lanjut: [bold]lamarin login kalibrr[/], lalu [bold]lamarin search "backend"[/]')


@app.command()
def doctor(
    root: str = typer.Argument(".", help="Root repo yang diperiksa."),
    tanpa_browser: bool = typer.Option(
        False, "--tanpa-browser", help="Hanya pindai rahasia, lewati cek Chrome dan profil."
    ),
) -> None:
    """Cek kebocoran kredensial dan data pribadi sebelum push."""
    findings, problems = doctor_mod.run(Path(root))
    if not tanpa_browser:
        problems = problems + doctor_mod.check_browser()
    if not findings and not problems:
        console.print("[green]PASS[/] tidak ada kredensial atau data pribadi yang ikut ter-commit")
        return
    for problem in problems:
        console.print(f"[red]GAGAL[/] {problem}")
    for finding in findings:
        console.print(f"[red]TEMUAN[/] {finding.render()}")
    console.print(f"\n{len(findings)} temuan, {len(problems)} masalah konfigurasi")
    raise typer.Exit(code=1)


@app.command()
def search(
    query: str = typer.Argument(..., help="Kata kunci, misal 'backend'."),
    portal: str = typer.Option(",".join(DEFAULT_PORTALS), "--portal", "-p"),
    limit: int = typer.Option(20, "--limit", "-n", help="Maksimal per portal."),
    min_score: int = typer.Option(0, "--min-score", "-s"),
) -> None:
    """Cari lowongan di beberapa portal sekaligus."""
    with _runner() as runner:
        jobs = runner.search(query, portal, limit, min_score)
    if not jobs:
        console.print("[yellow]tidak ada lowongan yang lolos filter[/]")
        return
    console.print(jobs_table(jobs))


@app.command("list")
def list_jobs(
    min_score: int = typer.Option(0, "--min-score", "-s"),
    portal: str = typer.Option("", "--portal", "-p"),
    limit: int = typer.Option(40, "--limit", "-n"),
    query: str = typer.Option("", "--query", "-q"),
    semua: bool = typer.Option(False, "--all", help="Termasuk yang sudah dilamar."),
) -> None:
    """Lihat lowongan yang sudah tersimpan, urut skor."""
    with Store() as store:
        jobs = store.jobs(
            min_score=min_score,
            portal=portal or None,
            limit=limit,
            unapplied=not semua,
            query=query or None,
        )
    if not jobs:
        console.print("[yellow]belum ada lowongan tersimpan. Jalankan search dulu.[/]")
        return
    console.print(jobs_table(jobs, "tersimpan", console.width))


@app.command()
def tailor(job_id: str = typer.Argument(..., help="ID atau awalan ID lowongan.")) -> None:
    """Susun surat lamaran untuk satu lowongan, tanpa mengirim apa pun."""
    cfg = load()
    with Store() as store:
        job = store.job(job_id)
    if job is None:
        console.print("[red]lowongan tidak ditemukan[/]")
        raise typer.Exit(code=1)
    letter, source = write_letter(job, cfg)
    path = save_letter(job, letter)
    console.print(Panel(letter, title=f"{job.title} @ {job.company}", subtitle=f"sumber: {source}"))
    console.print(f"disimpan: {path}")


@app.command()
def apply(
    ids: list[str] = typer.Argument(None, help="ID lowongan, boleh lebih dari satu."),
    mode: str = typer.Option("", "--mode", "-m", help="manual/assisted/auto."),
    min_score: int = typer.Option(-1, "--min-score", "-s", help="-1 pakai config."),
    paksa: bool = typer.Option(False, "--paksa", help="Abaikan jam tenang."),
    submit: bool = typer.Option(False, "--submit", help="Izinkan agent menekan tombol kirim."),
    url: str = typer.Option("", "--url", help="Lamar lowongan dari tautan, tanpa mencari dulu."),
) -> None:
    """Lamar lowongan yang sudah tersimpan, atau satu tautan yang kamu bawa sendiri."""
    from .link import job_from_url

    if not ids and not url:
        console.print("[red]sebutkan minimal satu ID lowongan, atau pakai --url[/]")
        raise typer.Exit(code=1)
    cfg = load()
    cfg.apply.never_submit = not submit
    store = Store()
    ids = ids or []
    jobs = [job for job in (store.job(job_id) for job_id in ids) if job is not None]
    if url:
        baru = job_from_url(url)
        if baru is None:
            console.print(f"[red]tautan tidak dikenali[/]: {url}")
            raise typer.Exit(code=1)
        store.upsert(baru)
        store.score(baru)
        jobs.append(store.job(baru.id) or baru)
        console.print(f"dari tautan: [bold]{baru.portal}[/] {baru.url}")
    if not jobs:
        console.print("[red]tidak ada ID yang cocok[/]")
        raise typer.Exit(code=1)
    runner = Runner(cfg, store, quiet=not paksa)
    try:
        results = runner.apply(jobs, mode or None, None if min_score < 0 else min_score)
        rows = [(app, store.job(app.job_id)) for app in results]
    finally:
        runner.close()
    if not results:
        console.print("[yellow]tidak ada yang dilamar[/]")
        return
    console.print(apps_table([(app, job) for app, job in rows if job is not None]))


@app.command()
def run(
    query: str = typer.Argument(..., help="Kata kunci pencarian."),
    portal: str = typer.Option(",".join(DEFAULT_PORTALS), "--portal", "-p"),
    limit: int = typer.Option(15, "--limit", "-n"),
    mode: str = typer.Option("", "--mode", "-m"),
    min_score: int = typer.Option(-1, "--min-score", "-s"),
    paksa: bool = typer.Option(False, "--paksa", help="Abaikan jam tenang."),
) -> None:
    """Cari lalu langsung lamar yang skornya lolos."""
    cfg = load()
    store = Store()
    runner = Runner(cfg, store, quiet=not paksa)
    try:
        jobs = runner.search(query, portal, limit, 0)
        if not jobs:
            console.print("[yellow]tidak ada lowongan[/]")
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
    """Riwayat lamaran."""
    with Store() as store:
        rows = store.applications(status or None)
    if not rows:
        console.print("[yellow]belum ada lamaran[/]")
        return
    console.print(apps_table(rows))


@app.command()
def export(
    path: str = typer.Option(
        "", "--path", "-o", help="Default ~/.local/share/lamarin/lamaran.csv."
    ),
) -> None:
    """Ekspor riwayat lamaran ke CSV."""
    target = Path(path).expanduser() if path else paths.DATA_DIR / "lamaran.csv"
    with Store() as store:
        rows = store.applications()
    if not rows:
        console.print("[yellow]belum ada lamaran buat diekspor[/]")
        return
    console.print(f"tersimpan: {export_csv(rows, target)}")


@app.command()
def login(portal: str = typer.Argument(..., help=f"Salah satu: {', '.join(PORTALS)}.")) -> None:
    """Buka Chrome profil portal itu, login manual, lalu Enter."""
    key = portal.lower()
    if key not in PORTALS:
        console.print(f"[red]portal tidak dikenal[/]. Pilihan: {', '.join(PORTALS)}")
        raise typer.Exit(code=1)
    from .browser import backend, open_browser

    paths.ensure_secrets()
    chrome = open_browser(key)
    chrome.start()
    console.print(f"mesin: [bold]{backend()}[/]  profil: {chrome.profile}")
    page = chrome.page()
    page.goto(HOME.get(key, "about:blank"), wait_until="domcontentloaded", timeout=60000)
    console.print(
        f"jendela {backend()} profil [bold]{key}[/] sudah terbuka. "
        "Login di sana, lalu Enter di sini."
    )
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass
    chrome.close()
    console.print(f"sesi {key} tersimpan di {paths.profile_dir(key)}")


@app.command("portals")
def portals_cmd() -> None:
    """Daftar portal dan kemampuannya."""
    table = Table(header_style="bold")
    table.add_column("nama")
    table.add_column("label")
    table.add_column("butuh login")
    table.add_column("boleh auto")
    table.add_column("mode saran")
    for portal in PORTALS.values():
        table.add_row(
            portal.name,
            portal.label,
            "ya" if portal.needs_login else "tidak",
            "ya" if portal.allows_auto else "tidak",
            portal.mode_hint,
        )
    console.print(table)


@app.command()
def status() -> None:
    """Ringkasan database dan kuota hari ini."""
    cfg = load()
    rate = Rate(paths.RATE_FILE, cfg.apply.hourly_cap, cfg.apply.daily_cap)
    with Store() as store:
        stats = store.stats()
        events = store.events(5)
    console.print(Panel.fit("\n".join(f"{k}: {v}" for k, v in stats.items()), title="database"))
    console.print(f"kuota hari ini: {stats.get('submitted', 0)}/{cfg.apply.daily_cap}")
    for portal, snap in rate.snapshot().items():
        console.print(f"  {portal}: {snap['hari']} hari ini, {snap['jam']} jam ini")
    for event in events:
        console.print(f"  [dim]{event['at'][:16]}[/] {event['kind']}: {event['detail'][:70]}")


@config_app.command("show")
def config_show() -> None:
    """Tampilkan config aktif."""
    cfg = load()
    console.print(Panel.fit(f"file: {cfg.path}", title="config"))
    console.print(cfg)
    console.print(f"mode per portal: {cfg.portal_mode}")


@config_app.command("path")
def config_path() -> None:
    """Lokasi file config dan database. Satu path satu baris, utuh walau terminal sempit."""
    paths.ensure()
    lokasi = (
        ("config  ", paths.CONFIG_FILE),
        ("secrets ", paths.SECRETS_FILE),
        ("database", paths.DB_FILE),
        ("profil  ", paths.PROFILE_DIR),
        ("surat   ", paths.LETTER_DIR),
    )
    for label, value in lokasi:
        console.print(f"{label} : {value}", soft_wrap=True)
    console.print("secrets dan profil di luar repo, chmod 600/700.")


@ats_app.command("add")
def ats_add(spec: str = typer.Argument(..., help="URL karier atau kind:token.")) -> None:
    """Simpan satu board ATS biar ikut discan saat search."""
    try:
        board = parse_board(spec)
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(code=1) from exc
    cfg = load()
    entry = str(board)
    if entry in cfg.ats.boards:
        console.print(f"board sudah ada: {entry}")
        return
    cfg.ats.boards = [*cfg.ats.boards, entry]
    save(cfg)
    console.print(f"ditambahkan: {entry} ({len(cfg.ats.boards)} board)")
    console.print('coba: lamarin search "engineer" -p ats -n 5')


@ats_app.command("list")
def ats_list() -> None:
    """Board ATS yang tersimpan."""
    cfg = load()
    if not cfg.ats.boards:
        console.print("[yellow]belum ada board[/]. Contoh: lamarin ats add greenhouse:gitlab")
        console.print(f"yang didukung: {', '.join(ATS_KINDS)}")
        return
    for spec in cfg.ats.boards:
        console.print(f"  {spec}")


@ats_app.command("rm")
def ats_rm(spec: str = typer.Argument(..., help="kind:token yang mau dihapus.")) -> None:
    """Hapus board dari config."""
    cfg = load()
    target = spec.strip()
    if target not in cfg.ats.boards:
        console.print(f"[red]tidak ada board {target}[/]")
        raise typer.Exit(code=1)
    cfg.ats.boards = [b for b in cfg.ats.boards if b != target]
    save(cfg)
    console.print(f"dihapus: {target}")


@ats_app.command("check")
def ats_check(spec: str = typer.Argument(..., help="URL atau kind:token yang mau diuji.")) -> None:
    """Uji satu board tanpa menyimpan apa pun."""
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
        console.print(f"[yellow]{board} tidak mengembalikan lowongan[/]")
        raise typer.Exit(code=1)
    console.print(jobs_table(found, f"ats {board}"))


@app.command()
def panel(buka: bool = typer.Option(False, "--buka", help="Buka hasilnya di browser.")) -> None:
    """Bikin satu halaman HTML lokal: lamaran, status, dan lowongan yang belum disentuh."""
    with Store() as store:
        rows = store.applications()
        jobs = store.jobs(limit=60)
        stats = store.stats()
    target = paths.STATE_DIR / "panel.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(panel_html(rows, jobs, stats), encoding="utf-8")
    console.print(f"panel: {target}")
    if buka:
        import webbrowser

        webbrowser.open(target.as_uri())


@app.command()
def go(
    query: str = typer.Argument(..., help="Kata kunci lowongan."),
    portal: str = typer.Option(",".join(DEFAULT_PORTALS), "--portal", "-p"),
    limit: int = typer.Option(15, "--limit", "-n", help="Lowongan per portal."),
    jumlah: int = typer.Option(5, "--jumlah", "-j", help="Berapa lamaran dijalankan."),
    mode: str = typer.Option("", "--mode", "-m"),
    min_score: int = typer.Option(-1, "--min-score", "-s"),
    paksa: bool = typer.Option(False, "--paksa", help="Abaikan jam tenang."),
    submit: bool = typer.Option(False, "--submit", help="Izinkan agent menekan tombol kirim."),
) -> None:
    """Cari, tunjukkan, lalu jalankan agent. Ini perintah harian."""
    cfg = load()
    cfg.apply.never_submit = not submit
    store = Store()
    runner = Runner(cfg, store, quiet=not paksa)
    try:
        jobs = runner.search(query, portal, limit, 0)
        if not jobs:
            console.print("[yellow]tidak ada lowongan[/]")
            return
        console.print(jobs_table(jobs[: max(jumlah * 2, 8)], "hasil pencarian"))
        threshold = cfg.apply.min_score if min_score < 0 else min_score
        shortlist = [job for job in jobs if job.score >= threshold][:jumlah]
        if not shortlist:
            console.print(f"[yellow]tidak ada yang skornya minimal {threshold}[/]")
            return
        console.print(f"\n{len(shortlist)} kandidat:")
        for job in shortlist:
            console.print(f"  {job.id[:8]}  {job.score:>3}  {job.title[:46]} @ {job.company[:24]}")
        if not typer.confirm(f"jalankan agent untuk {len(shortlist)} lowongan?", default=True):
            console.print("dibatalkan")
            return
        results = runner.apply(shortlist, mode or None, threshold)
        rows = [(app, store.job(app.job_id)) for app in results]
    finally:
        runner.close()
    if not results:
        console.print("[yellow]tidak ada yang dilamar[/]")
        return
    console.print(apps_table([(app, job) for app, job in rows if job is not None]))
    stuck = [app for app in results if app.status == "ready"]
    if stuck:
        console.print(f"[yellow]{len(stuck)} berhenti menunggu kamu[/]. Cek: lamarin panel --buka")


@app.command()
def probe(
    job_id: str = typer.Argument("", help="ID atau awalan ID lowongan."),
    url: str = typer.Option("", "--url", help="Periksa tautan lowongan yang kamu temukan sendiri."),
) -> None:
    """Buka satu lowongan, jalankan agent tanpa submit, laporkan skenarionya."""
    from .human import Human
    from .link import job_from_url
    from .portals.base import Ctx, http_client

    cfg = load()
    cfg.apply.never_submit = True
    store = Store()
    if url:
        job = job_from_url(url)
        if job is None:
            console.print(f"[red]tautan tidak dikenali[/]: {url}")
            store.close()
            raise typer.Exit(code=1)
    elif job_id:
        job = store.job(job_id)
    else:
        console.print("[red]sebutkan ID lowongan, atau pakai --url[/]")
        store.close()
        raise typer.Exit(code=1)
    if job is None:
        console.print("[red]lowongan tidak ditemukan[/]")
        store.close()
        raise typer.Exit(code=1)
    portal = PORTALS.get(job.portal)
    if portal is None:
        console.print(f"[red]portal {job.portal} tidak dikenal[/]")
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
                f"portal   : {portal.name}\nlowongan : {job.title[:56]}\nhasil    : {app.note}",
                title="skenario",
            )
        )
        return

    lines = [
        f"portal    : {portal.name}",
        f"lowongan  : {job.title[:60]} @ {job.company[:30]}",
        f"surat     : {source}",
        f"langkah   : {report.steps}",
        f"terisi    : {report.filled} kolom",
        f"captcha   : {'ada' if report.captcha else 'tidak'}",
        f"berhenti  : {report.stopped}",
    ]
    if report.unknown:
        lines.append("belum terjawab:")
        lines += [f"  - {caption[:90]}" for caption in report.unknown[:10]]
    if app.note:
        lines.append(f"catatan   : {app.note[:150]}")
    console.print(Panel("\n".join(lines), title="skenario"))


@answer_app.command("list")
def answer_list(
    kosong: bool = typer.Option(False, "--kosong", help="Hanya yang belum dijawab."),
) -> None:
    """Pertanyaan form yang pernah ditemui agent."""
    with Store() as store:
        rows = store.questions(unanswered=kosong)
    cfg = load()
    rows = [row for row in rows if row["answer"] or resolve(row["label"], cfg.profile) is None]
    if not rows:
        console.print(
            "[green]tidak ada lubang[/]. semua pertanyaan yang pernah ditemui sudah bisa dijawab"
        )
        return
    table = Table(header_style="bold")
    table.add_column("dilihat", width=7, justify="right")
    table.add_column("portal", width=10)
    table.add_column("pertanyaan", max_width=62)
    table.add_column("jawaban", max_width=30)
    for row in rows:
        table.add_row(
            str(row["seen"]),
            row["portal"] or "-",
            row["label"][:62],
            (row["answer"] or "[dim]belum[/]")[:30],
        )
    console.print(table)
    pending = sum(1 for row in rows if not row["answer"])
    if pending:
        console.print(f"\n{pending} belum dijawab. Salin perintah ini, isi jawabannya:")
        for row in rows:
            if row["answer"]:
                continue
            label = row["label"].replace('"', "")
            console.print(f'  lamarin answer set "{label[:60]}" ""')


@answer_app.command("set")
def answer_set(
    label: str = typer.Argument(..., help="Pertanyaan atau potongannya."),
    value: str = typer.Argument(..., help="Jawabannya."),
) -> None:
    """Simpan jawaban untuk satu pertanyaan form."""
    with Store() as store:
        rows = store.questions()
        exact = [row for row in rows if normalise(row["label"]) == normalise(label)]
        near = exact or [row for row in rows if normalise(label) in normalise(row["label"])]
        target = near[0]["label"] if near else " ".join(label.split())
        store.answer_question(target, value)
    console.print(f"tersimpan: {target} = {value}")


@answer_app.command("export")
def answer_export(
    path: str = typer.Option(
        "", "--path", "-o", help="Default ~/.local/share/lamarin/jawaban.json."
    ),
) -> None:
    """Simpan bank jawaban ke satu file JSON, buat pindah mesin."""
    target = Path(path).expanduser() if path else paths.DATA_DIR / "jawaban.json"
    with Store() as store:
        data = store.answers()
    if not data:
        console.print("[yellow]bank jawaban masih kosong[/]")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    console.print(f"tersimpan: {target} ({len(data)} jawaban)")


@answer_app.command("import")
def answer_import(path: str = typer.Argument(..., help="File JSON hasil export.")) -> None:
    """Gabungkan bank jawaban dari file. Yang sudah ada tidak ditimpa."""
    source = Path(path).expanduser()
    if not source.exists():
        console.print(f"[red]file tidak ada[/]: {source}")
        raise typer.Exit(code=1)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        console.print(f"[red]file tidak bisa dibaca[/]: {exc}")
        raise typer.Exit(code=1) from exc
    if not isinstance(data, dict):
        console.print("[red]isinya bukan objek JSON[/]")
        raise typer.Exit(code=1)
    with Store() as store:
        sudah = store.answers()
        baru = {str(k): str(v) for k, v in data.items() if str(k) not in sudah}
        for label, value in baru.items():
            store.answer_question(label, value)
    console.print(f"{len(baru)} jawaban masuk, {len(data) - len(baru)} dilewati karena sudah ada")


if __name__ == "__main__":
    app()
