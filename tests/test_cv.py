"""CV reader: what it can pull out of a plain CV, and what it refuses to guess."""

from pathlib import Path

import pytest

from lamarin.config import Profile
from lamarin.cv import (
    CvError,
    apply_profile,
    extract_text,
    find_city,
    find_cv,
    find_education,
    find_name,
    find_phone,
    find_roles,
    find_skills,
    find_years,
    parse,
)

SAMPLE = """CURRICULUM VITAE

Rani Puspita
Domisili: Bandung
rani.puspita@contoh.id | 0812-0000-0001
linkedin.com/in/ranipuspita | github.com/ranipuspita

RINGKASAN
Backend developer dengan 3 tahun pengalaman membangun layanan Python.

PENGALAMAN
Backend Developer, PT Contoh Digital (2021 - 2024)
- membangun REST API dengan FastAPI, PostgreSQL, Docker

PENDIDIKAN
S1 Informatika, Universitas Contoh
IPK 3.51, lulus 2021
"""


def test_nama_diambil_bukan_judul_dokumen():
    lines = [line for line in SAMPLE.splitlines() if line.strip()]
    assert find_name(lines) == "Rani Puspita"


def test_telepon_dinormalkan_ke_62():
    assert find_phone(SAMPLE) == "6281200000001"


def test_kota_dari_baris_domisili():
    assert find_city(SAMPLE) == "Bandung"


def test_skill_yang_benar_benar_ada():
    found = find_skills(SAMPLE)
    for wajib in ("python", "fastapi", "postgresql", "docker", "rest api"):
        assert wajib in found
    assert "kotlin" not in found


def test_role_terbaca():
    assert "backend developer" in find_roles(SAMPLE)


def test_tahun_pengalaman_dari_angka_eksplisit():
    assert find_years(SAMPLE) == 3.0


def test_tahun_pengalaman_dari_rentang_tanggal():
    assert find_years("Backend Engineer 2021 - 2024") == 5.0


def test_pendidikan_lengkap():
    level, major, gpa, grad = find_education(SAMPLE)
    assert level == "S1"
    assert major.lower().startswith("informatika")
    assert gpa == "3.51"
    assert grad == "2021"


def test_parse_mengisi_profil():
    hasil = parse(SAMPLE)
    assert hasil.fields["name"] == "Rani Puspita"
    assert hasil.fields["first_name"] == "Rani"
    assert hasil.fields["last_name"] == "Puspita"
    assert hasil.fields["email"] == "rani.puspita@contoh.id"
    assert hasil.fields["city"] == "Bandung"
    assert hasil.fields["education"] == "S1"
    assert hasil.missing == []


def test_parse_melaporkan_yang_tidak_ketemu():
    hasil = parse("Nama Tanpa Kontak\nTanpa apa-apa")
    assert "email" in hasil.missing
    assert "phone" in hasil.missing


def test_apply_tidak_menimpa_yang_sudah_ada():
    profile = Profile(phone="628111111111")
    hasil = parse(SAMPLE)
    terisi = apply_profile(profile, hasil)
    assert profile.phone == "628111111111"
    assert "phone" not in terisi
    assert profile.name == "Rani Puspita"


def test_apply_dengan_overwrite_menimpa():
    profile = Profile(phone="628111111111")
    apply_profile(profile, parse(SAMPLE), overwrite=True)
    assert profile.phone == "6281200000001"


def test_seniority_mengikuti_tahun_pengalaman():
    profile = Profile()
    apply_profile(profile, parse(SAMPLE))
    assert profile.years == 3.0
    assert profile.seniority == "mid"


def test_extract_text_membaca_txt(tmp_path: Path):
    berkas = tmp_path / "cv.txt"
    berkas.write_text(SAMPLE, encoding="utf-8")
    assert "Rani Puspita" in extract_text(berkas)


def test_extract_text_menolak_yang_tidak_ada(tmp_path: Path):
    with pytest.raises(CvError):
        extract_text(tmp_path / "hilang.pdf")


def test_extract_text_menolak_format_asing(tmp_path: Path):
    berkas = tmp_path / "cv.odt"
    berkas.write_bytes(b"bukan cv")
    with pytest.raises(CvError, match="not supported"):
        extract_text(berkas)


def test_extract_text_docx_runtime_error_is_readable(tmp_path: Path):
    berkas = tmp_path / "cv.docx"
    berkas.write_bytes(b"bukan zip")
    with pytest.raises(CvError, match="docx"):
        extract_text(berkas)


def test_find_cv_memilih_berkas_yang_mirip_cv(tmp_path: Path):
    (tmp_path / "foto-liburan.pdf").write_text("x")
    (tmp_path / "cv-rani.pdf").write_text("x")
    assert find_cv([tmp_path]) == tmp_path / "cv-rani.pdf"


def test_find_cv_kosong(tmp_path: Path):
    assert find_cv([tmp_path]) is None
