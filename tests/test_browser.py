"""Browser engine choice and where its profile lives."""

from lamarin import paths
from lamarin.browser import CamoufoxSession, Chrome, backend, open_browser


def test_backend_default_chrome(monkeypatch):
    monkeypatch.delenv("LAMARIN_BROWSER", raising=False)
    monkeypatch.setattr("lamarin.config.secrets", lambda: {})
    assert backend() == "chrome"


def test_backend_camoufox(monkeypatch):
    monkeypatch.setenv("LAMARIN_BROWSER", "camoufox")
    assert backend() == "camoufox"


def test_unknown_backend_falls_back_to_chrome(monkeypatch):
    monkeypatch.setenv("LAMARIN_BROWSER", "internet-explorer")
    assert backend() == "chrome"


def test_backend_read_from_secrets_env(monkeypatch):
    monkeypatch.delenv("LAMARIN_BROWSER", raising=False)
    monkeypatch.setattr("lamarin.config.secrets", lambda: {"LAMARIN_BROWSER": "camoufox"})
    assert backend() == "camoufox"


def test_open_browser_chrome(monkeypatch):
    monkeypatch.delenv("LAMARIN_BROWSER", raising=False)
    browser = open_browser("kalibrr")
    assert isinstance(browser, Chrome)


def test_open_browser_camoufox(monkeypatch):
    monkeypatch.setenv("LAMARIN_BROWSER", "camoufox")
    browser = open_browser("glints")
    assert isinstance(browser, CamoufoxSession)


def test_profile_separate_per_portal():
    chrome = Chrome("jobstreet")
    camoufox = CamoufoxSession("jobstreet")
    assert chrome.profile.name == "jobstreet"
    assert camoufox.profile.parent == chrome.profile
    assert str(chrome.profile).startswith(str(paths.PROFILE_DIR))


def test_profile_lives_outside_the_repo():
    repo = paths.Path(__file__).resolve().parent.parent
    profile = Chrome("linkedin").profile.resolve()
    assert repo not in profile.parents
