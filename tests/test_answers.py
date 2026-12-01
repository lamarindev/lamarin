"""Pertanyaan form Indonesia dan ATS asing, dipetakan ke data profil."""

from lamarin.answers import classify, normalise, pick_option, resolve
from lamarin.config import Profile

PROFILE = Profile(
    name="Nama Contoh",
    first_name="Contoh",
    email="nama@contoh.id",
    phone="6281200000001",
    city="Jakarta",
    country="Indonesia",
    birth_date="2002-05-17",
    gender="Laki-laki",
    education="S1",
    major="Informatika",
    gpa="3.51",
    grad_year="2025",
    years=2,
    expected_salary="Rp 9.000.000",
    availability="1 bulan",
    relocate=True,
    shift_ok=False,
    github="https://github.com/contoh",
    linkedin="https://linkedin.com/in/contoh",
)


def test_classify_indonesia():
    assert classify("Nama Lengkap") == "name"
    assert classify("No. HP / WhatsApp") == "phone"
    assert classify("Tanggal Lahir") == "birth_date"
    assert classify("Pendidikan Terakhir") == "education"
    assert classify("Ekspektasi Gaji") == "expected_salary"
    assert classify("Ketersediaan Bergabung") == "availability"
    assert classify("Bersedia ditempatkan di luar kota?") == "relocate"


def test_classify_ats_asing():
    assert classify("Full name") == "name"
    assert classify("Mobile number") == "phone"
    assert classify("Notice  Period") == "availability"
    assert classify("What country are you based in?") == "country"
    assert classify("LinkedIn Profile") == "linkedin"
    assert classify("Cover letter") == "letter"
    assert classify("What would you want to work on?") == "essay"


def test_resolve_dari_profil():
    answer = resolve("No. HP", PROFILE)
    assert answer is not None
    assert answer.value == "6281200000001"
    assert answer.source == "profile"


def test_usia_dihitung():
    answer = resolve("Usia", PROFILE)
    assert answer is not None
    assert answer.value == "24"


def test_boolean_jadi_ya_tidak():
    assert resolve("Bersedia kerja shift?", PROFILE).value == "Tidak"
    assert resolve("Willing to relocate?", PROFILE).value == "Ya"


def test_field_sensitif_dilewati():
    assert resolve("NIK", PROFILE) is None
    assert resolve("Nomor NPWP", PROFILE) is None
    assert resolve("Rekening bank", PROFILE) is None


def test_field_sensitif_bisa_diizinkan():
    profile = Profile(name="A", allow_sensitive=True)
    answer = resolve("NIK", profile, {"NIK": "3201000000000001"})
    assert answer is not None
    assert answer.value == "3201000000000001"


def test_bank_menang_atas_profil():
    answer = resolve("Notice Period", PROFILE, {"notice period": "2 minggu"})
    assert answer.value == "2 minggu"
    assert answer.source == "bank"


def test_bank_cocok_sebagian():
    answer = resolve("Berapa notice period Anda saat ini?", PROFILE, {"notice period": "3 minggu"})
    assert answer.value == "3 minggu"


def test_label_tidak_dikenal():
    assert resolve("Warna favorit kucingmu", PROFILE) is None
    assert classify("Warna favorit kucingmu") == ""


def test_pick_option_ya_tidak():
    assert pick_option(["Tidak", "Ya"], "Ya") == "Ya"
    assert pick_option(["Ya", "Tidak bersedia"], "Tidak") == "Tidak bersedia"


def test_pick_option_pendidikan():
    assert pick_option(["SMA", "D3", "S1", "S2"], "S1") == "S1"


def test_pick_option_tidak_ada():
    assert pick_option(["SMA", "D3"], "S3") == ""


def test_normalise():
    assert normalise("  No. HP / WhatsApp!! ") == "no hp whatsapp"
