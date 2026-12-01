"""Doctor harus menangkap kebocoran dan tidak berisik di repo bersih.

Nilai rahasia di berkas ini sengaja dirangkai saat runtime, bukan ditulis utuh,
supaya repo ini sendiri tidak memicu temuan yang dibuatnya.
"""

from pathlib import Path

from lamarin import doctor


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_repo_bersih_lolos(tmp_path, monkeypatch):
    write(tmp_path / "README.md", "# contoh\n\nTidak ada rahasia di sini.\n")
    write(tmp_path / ".gitignore", "docs/\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, problems = doctor.run(tmp_path)
    assert findings == []
    assert problems == []


def test_api_key_tertangkap(tmp_path, monkeypatch):
    fake = "sk-" + "a" * 28
    write(tmp_path / "src.py", f'API_KEY = "{fake}"\n')
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert findings
    assert any(f.kind == "openai style key" for f in findings)


def test_nomor_pribadi_tertangkap(tmp_path, monkeypatch):
    fake = "6281" + "234567890"
    write(tmp_path / "notes.md", f"kontak: {fake}\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert any("whatsapp" in f.kind for f in findings)


def test_nomor_demo_diizinkan(tmp_path, monkeypatch):
    write(tmp_path / "notes.md", "kontak demo: 6281200000001\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert findings == []


def test_private_key_tertangkap(tmp_path, monkeypatch):
    banner = "-----BEGIN " + "OPENSSH PRIVATE KEY" + "-----"
    write(tmp_path / "id.txt", banner + "\nabc\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert any("private key" in f.kind for f in findings)


def test_file_env_tertangkap(tmp_path, monkeypatch):
    write(tmp_path / ".env", "OPENAI_API_KEY=apa-saja\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert any("kredensial" in f.kind for f in findings)


def test_folder_privat_di_dalam_repo_ditolak(tmp_path, monkeypatch):
    write(tmp_path / "a.py", "x = 1\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", (tmp_path / "state",))
    _, problems = doctor.run(tmp_path)
    assert any("folder privat" in p for p in problems)
