"""Doctor must catch leaks and stay quiet on a clean repo.

Secret values in this file are assembled at runtime on purpose, not written out
whole, so this repo does not trigger the findings it produces.
"""

from pathlib import Path

from lamarin import doctor


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_clean_repo_passes(tmp_path, monkeypatch):
    write(tmp_path / "README.md", "# sample\n\nNo secrets here.\n")
    write(tmp_path / ".gitignore", "docs/\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, problems = doctor.run(tmp_path)
    assert findings == []
    assert problems == []


def test_api_key_caught(tmp_path, monkeypatch):
    fake = "sk-" + "a" * 28
    write(tmp_path / "src.py", f'API_KEY = "{fake}"\n')
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert findings
    assert any(f.kind == "openai style key" for f in findings)


def test_personal_number_caught(tmp_path, monkeypatch):
    fake = "6281" + "234567890"
    write(tmp_path / "notes.md", f"contact: {fake}\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert any("whatsapp" in f.kind for f in findings)


def test_demo_number_allowed(tmp_path, monkeypatch):
    write(tmp_path / "notes.md", "demo contact: 6281200000001\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert findings == []


def test_private_key_caught(tmp_path, monkeypatch):
    banner = "-----BEGIN " + "OPENSSH PRIVATE KEY" + "-----"
    write(tmp_path / "id.txt", banner + "\nabc\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert any("private key" in f.kind for f in findings)


def test_env_file_caught(tmp_path, monkeypatch):
    write(tmp_path / ".env", "OPENAI_API_KEY=whatever\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", ())
    findings, _ = doctor.run(tmp_path)
    assert any("credential" in f.kind for f in findings)


def test_private_folder_inside_repo_rejected(tmp_path, monkeypatch):
    write(tmp_path / "a.py", "x = 1\n")
    monkeypatch.setattr(doctor.paths, "PRIVATE_DIRS", (tmp_path / "state",))
    _, problems = doctor.run(tmp_path)
    assert any("private folder" in p for p in problems)
