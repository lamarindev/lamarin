"""Indonesian form questions and foreign ATS questions, mapped to profile data."""

from datetime import datetime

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
    skills=["react", "python"],
    roles=["full stack developer"],
    expected_salary="Rp 9.000.000",
    availability="1 bulan",
    relocate=True,
    shift_ok=False,
    github="https://github.com/contoh",
    linkedin="https://linkedin.com/in/contoh",
)


def test_classify_indonesian_labels():
    assert classify("Nama Lengkap") == "name"
    assert classify("No. HP / WhatsApp") == "phone"
    assert classify("Tanggal Lahir") == "birth_date"
    assert classify("Pendidikan Terakhir") == "education"
    assert classify("Ekspektasi Gaji") == "expected_salary"
    assert classify("Ketersediaan Bergabung") == "availability"
    assert classify("Bersedia ditempatkan di luar kota?") == "relocate"


def test_classify_foreign_ats():
    assert classify("Full name") == "name"
    assert classify("Mobile number") == "phone"
    assert classify("Notice  Period") == "availability"
    assert classify("Phone country code*") == "country"
    assert classify("What's your expected monthly basic salary?") == "expected_salary"
    assert (
        classify("If you are accepted, how much salary do you expect? (in Gross)")
        == "expected_salary"
    )
    assert classify("What country are you based in?") == "country"
    assert classify("LinkedIn Profile") == "linkedin"
    assert classify("Cover letter") == "letter"
    assert classify("What would you want to work on?") == "essay"


def test_resolve_from_profile():
    answer = resolve("No. HP", PROFILE)
    assert answer is not None
    assert answer.value == "6281200000001"
    assert answer.source == "profile"


def test_skill_years_and_notice_days():
    skills = resolve("How many years of work experience do you have with React.js?", PROFILE)
    assert skills is not None and skills.value == "2"
    unknown = resolve("How many years of work experience do you have with Ruby on Rails?", PROFILE)
    assert unknown is not None and unknown.value == "0"
    role = resolve(
        "How many years of Full Stack Developer experience do you currently have?", PROFILE
    )
    assert role is not None and role.value == "2"
    notice = resolve("How many days notice are you required to give?", PROFILE)
    assert notice is not None and notice.value == "30"


def test_age_is_computed():
    answer = resolve("Usia", PROFILE)
    assert answer is not None
    assert answer.value == str(datetime.now().year - 2002)


def test_age_reads_the_indonesian_word_umur():
    answer = resolve("Umur", PROFILE)
    assert answer is not None
    assert answer.value == str(datetime.now().year - 2002)


def test_source_is_not_invented():
    assert resolve("How did you hear about this job?", PROFILE) is None


def test_boolean_becomes_ya_tidak():
    assert resolve("Bersedia kerja shift?", PROFILE).value == "Tidak"
    assert resolve("Willing to relocate?", PROFILE).value == "Ya"


def test_sensitive_field_skipped():
    assert resolve("NIK", PROFILE) is None
    assert resolve("Nomor NPWP", PROFILE) is None
    assert resolve("Rekening bank", PROFILE) is None


def test_sensitive_field_can_be_allowed():
    profile = Profile(name="A", allow_sensitive=True)
    answer = resolve("NIK", profile, {"NIK": "3201000000000001"})
    assert answer is not None
    assert answer.value == "3201000000000001"


def test_bank_wins_over_profile():
    answer = resolve("Notice Period", PROFILE, {"notice period": "2 minggu"})
    assert answer.value == "2 minggu"
    assert answer.source == "bank"


def test_bank_partial_match():
    answer = resolve("Berapa notice period Anda saat ini?", PROFILE, {"notice period": "3 minggu"})
    assert answer.value == "3 minggu"


def test_unknown_label():
    assert resolve("Warna favorit kucingmu", PROFILE) is None
    assert classify("Warna favorit kucingmu") == ""


def test_pick_option_ya_tidak():
    assert pick_option(["Tidak", "Ya"], "Ya") == "Ya"
    assert pick_option(["Ya", "Tidak bersedia"], "Tidak") == "Tidak bersedia"


def test_pick_option_education():
    assert pick_option(["SMA", "D3", "S1", "S2"], "S1") == "S1"


def test_pick_option_absent():
    assert pick_option(["SMA", "D3"], "S3") == ""


def test_normalise():
    assert normalise("  No. HP / WhatsApp!! ") == "no hp whatsapp"
