"""Config is written and read back without losing types."""

from lamarin.config import LLM, Apply, Config, Pacing, Profile, load, save


def test_roundtrip(tmp_path):
    target = tmp_path / "config.toml"
    cfg = Config(path=target)
    cfg.profile = Profile(
        name="Nama Contoh",
        email="nama@contoh.id",
        skills=["python", "sql"],
        cv_variants={"data": "cv-data.pdf"},
        highlights=["memotong waktu build dari 12 menit ke 4 menit"],
        answers={"What's your expected monthly salary?": "9000000"},
    )
    cfg.apply = Apply(daily_cap=7, portals={"kalibrr": "auto"}, quiet_hours="23:00-06:00")
    cfg.pacing = Pacing(min_delay=0.4, max_delay=1.1, seed=11)
    cfg.llm = LLM(provider="ollama", model="llama3", temperature=0.3)
    save(cfg, target)

    back = load(target)
    assert back.profile.name == "Nama Contoh"
    assert back.profile.skills == ["python", "sql"]
    assert back.profile.cv_variants == {"data": "cv-data.pdf"}
    assert back.profile.answers == {"What's your expected monthly salary?": "9000000"}
    assert back.apply.daily_cap == 7
    assert back.apply.portals == {"kalibrr": "auto"}
    assert back.pacing.seed == 11
    assert back.llm.provider == "ollama"
    assert back.llm.temperature == 0.3


def test_portal_mode_merges_defaults(tmp_path):
    cfg = Config(path=tmp_path / "c.toml")
    cfg.apply.portals_enabled = ["kalibrr", "glints"]
    cfg.apply.default_mode = "assisted"
    cfg.apply.portals = {"kalibrr": "auto"}
    assert cfg.portal_mode == {"kalibrr": "auto", "glints": "assisted"}


def test_missing_config_uses_defaults(tmp_path):
    cfg = load(tmp_path / "tidak-ada.toml")
    assert cfg.apply.default_mode == "assisted"
    assert cfg.llm.provider == "none"


def test_unknown_keys_ignored(tmp_path):
    target = tmp_path / "config.toml"
    target.write_text('[profile]\nname = "A"\nkolom_aneh = 1\n', encoding="utf-8")
    assert load(target).profile.name == "A"
