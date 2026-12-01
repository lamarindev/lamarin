"""Perintah CLI dijalankan lewat CliRunner, di proses yang sama supaya cakupannya terhitung.

Direktori XDG diarahkan ke tmp_path, jadi database asli tidak pernah tersentuh.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lamarin import paths
from lamarin.cli import app
from lamarin.models import Job
from lamarin.store import Store

runner = CliRunner()


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg = tmp_path / "cfg" / "lamarin"
    data = tmp_path / "data" / "lamarin"
    state = tmp_path / "state" / "lamarin"
    for key, value in {
        "CONFIG_DIR": cfg,
        "DATA_DIR": data,
        "STATE_DIR": state,
        "CONFIG_FILE": cfg / "config.toml",
        "SECRETS_FILE": cfg / "secrets.env",
        "PROFILE_DIR": cfg / "profiles",
        "DB_FILE": data / "lamarin.db",
        "LETTER_DIR": data / "lamaran",
        "LOG_FILE": state / "lamarin.log",
        "RATE_FILE": state / "rate.json",
    }.items():
        monkeypatch.setattr(paths, key, value)
    return tmp_path


def invoke(*args: str):
    return runner.invoke(app, list(args), catch_exceptions=False)


def seed() -> Job:
    job = Job(
        portal="kalibrr",
        external_id="abc123",
        title="Backend Engineer",
        company="PT Contoh",
        url="https://www.kalibrr.com/jobs/1",
        location="Jakarta",
        description="python sql postgres",
        score=74,
        notes=["judul cocok: backend"],
    )
    with Store() as store:
        store.upsert(job)
        store.score(job)
    return job


def test_help_menyebut_tui(env):
    hasil = invoke("--help")
    assert hasil.exit_code == 0
    assert "TUI" in hasil.stdout


def test_tanpa_argumen_di_pipa_mencetak_bantuan(env):
    hasil = invoke()
    assert hasil.exit_code == 0
    assert "Usage" in hasil.stdout


def test_portals_menyebut_semua_portal(env):
    hasil = invoke("portals")
    assert hasil.exit_code == 0
    for name in ("kalibrr", "glints", "dealls", "jobstreet", "linkedin", "ats"):
        assert name in hasil.stdout


def test_init_isi_cepat_menulis_config(env):
    hasil = invoke("init", "--nama", "Nama Uji", "--email", "nama@contoh.id", "--cepat")
    assert hasil.exit_code == 0, hasil.stdout
    assert "nama@contoh.id" in paths.CONFIG_FILE.read_text()


def test_config_show_dan_path(env):
    invoke("init", "--nama", "Nama Uji", "--email", "nama@contoh.id", "--cepat")
    assert invoke("config", "show").exit_code == 0
    path = invoke("config", "path")
    assert path.exit_code == 0
    assert "config.toml" in path.stdout


def test_answer_set_lalu_list(env):
    assert invoke("answer", "set", "notice period", "1 bulan").exit_code == 0
    assert "notice period" in invoke("answer", "list").stdout


def test_ats_add_list_rm(env):
    assert invoke("ats", "add", "greenhouse:gitlab").exit_code == 0
    assert "greenhouse:gitlab" in invoke("ats", "list").stdout
    assert invoke("ats", "rm", "greenhouse:gitlab").exit_code == 0
    assert "  greenhouse:gitlab" not in invoke("ats", "list").stdout


def test_list_menampilkan_lowongan_dari_database(env):
    seed()
    hasil = invoke("list")
    assert hasil.exit_code == 0
    assert "Backend" in hasil.stdout
    assert "kalibrr" in hasil.stdout


def test_list_tetap_satu_baris_di_terminal_sempit(env):
    seed()
    baris = [line for line in invoke("list").stdout.splitlines() if "Backend" in line]
    assert len(baris) == 1, "judul terlipat jadi lebih dari satu baris"


def test_track_kosong_tetap_jalan(env):
    assert invoke("track").exit_code == 0


def test_status_menampilkan_angka(env):
    seed()
    hasil = invoke("status")
    assert hasil.exit_code == 0
    assert "1" in hasil.stdout


def test_export_menulis_csv(env):
    job = seed()
    with Store() as store:
        store.mark(job.id, "submitted", "kirim manual")
    assert invoke("export").exit_code == 0
    csv_file = paths.DATA_DIR / "lamaran.csv"
    assert csv_file.exists() and "submitted" in csv_file.read_text()


def test_panel_menulis_html(env):
    seed()
    assert invoke("panel").exit_code == 0
    html = list(paths.STATE_DIR.glob("*.html"))
    assert html and "Backend Engineer" in html[0].read_text()


def test_doctor_menyatakan_bersih(env, monkeypatch):
    """Repo kecil buatan sendiri, jadi hasilnya tidak tergantung keadaan repo asli."""
    if shutil.which("git") is None:
        pytest.skip("git tidak terpasang")
    monkeypatch.setenv("LAMARIN_CHROME", str(Path(__file__).resolve()))
    root = env / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text(
        ".env\ndocs/design.md\nnotes/plan.md\nconfig.toml\nprofiles/x/Cookies\n"
    )
    (root / "baca.md").write_text("proyek contoh, tanpa rahasia\n")
    hasil = invoke("doctor", str(root))
    assert hasil.exit_code == 0, hasil.stdout
    assert "PASS" in hasil.stdout


def test_answer_export_lalu_import(env):
    invoke("answer", "set", "notice period", "1 bulan")
    assert invoke("answer", "export").exit_code == 0
    berkas = paths.DATA_DIR / "jawaban.json"
    assert berkas.exists() and "notice period" in berkas.read_text()
    hasil = invoke("answer", "import", str(berkas))
    assert hasil.exit_code == 0
    assert "dilewati" in hasil.stdout


def test_answer_import_menolak_berkas_ngawur(env):
    rusak = env / "rusak.json"
    rusak.write_text("bukan json")
    assert invoke("answer", "import", str(rusak)).exit_code == 1
    assert invoke("answer", "import", str(env / "tidak-ada.json")).exit_code == 1


def test_apply_menolak_tautan_asing(env):
    hasil = invoke("apply", "--url", "https://contoh.com/loker/1")
    assert hasil.exit_code == 1
    assert "tidak dikenali" in hasil.stdout


def test_probe_tanpa_argumen_menjelaskan(env):
    hasil = invoke("probe")
    assert hasil.exit_code == 1
    assert "--url" in hasil.stdout
