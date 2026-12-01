"""Batas tempo, kuota, dan jam tenang."""

from datetime import datetime

from lamarin.human import Human, Rate, in_quiet_hours


def test_jam_tenang_sederhana():
    assert in_quiet_hours("22:00-07:00", datetime(2026, 12, 1, 23, 30)) is True
    assert in_quiet_hours("22:00-07:00", datetime(2026, 12, 1, 12, 0)) is False
    assert in_quiet_hours("22:00-07:00", datetime(2026, 12, 1, 6, 59)) is True


def test_jam_tenang_siang():
    assert in_quiet_hours("12:00-13:00", datetime(2026, 12, 1, 12, 30)) is True
    assert in_quiet_hours("12:00-13:00", datetime(2026, 12, 1, 14, 0)) is False


def test_spec_rusak_tidak_menahan():
    assert in_quiet_hours("ngawur", datetime(2026, 12, 1, 12, 0)) is False


def test_rate_batas_harian(tmp_path):
    rate = Rate(tmp_path / "rate.json", hourly=3, daily=2)
    assert rate.allow("kalibrr")[0] is True
    rate.hit("kalibrr")
    rate.hit("kalibrr")
    ok, reason = rate.allow("kalibrr")
    assert ok is False
    assert "harian" in reason


def test_rate_batas_per_jam(tmp_path):
    rate = Rate(tmp_path / "rate.json", hourly=1, daily=10)
    rate.hit("glints")
    ok, reason = rate.allow("glints")
    assert ok is False
    assert "jam" in reason


def test_rate_portal_terpisah(tmp_path):
    rate = Rate(tmp_path / "rate.json", hourly=1, daily=10)
    rate.hit("glints")
    assert rate.allow("kalibrr")[0] is True


def test_human_typing_delay_wajar():
    human = Human(seed=3)
    delays = [human.char_delay("a") for _ in range(50)]
    assert min(delays) >= 0.0
    assert max(delays) < 0.4


def test_human_seed_reproducible():
    a = Human(seed=7)
    b = Human(seed=7)
    assert [a.rng.random() for _ in range(3)] == [b.rng.random() for _ in range(3)]
