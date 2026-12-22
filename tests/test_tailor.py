"""Cover letter templates: what they may and may not claim."""

import random

from lamarin.config import Config, Profile
from lamarin.models import Job
from lamarin.tailor import (
    capitalise,
    letter_language,
    skills_phrase,
    style_prose,
    style_rule,
    template_letter,
    write_letter,
)


def make_cfg(skills: list[str], highlights: list[str] | None = None) -> Config:
    cfg = Config()
    cfg.profile = Profile(name="Nama Contoh", skills=skills, highlights=highlights or [])
    return cfg


def make_job(description: str = "kami mencari backend engineer dengan python dan sql") -> Job:
    return Job(
        portal="kalibrr",
        external_id="1",
        title="Backend Engineer",
        company="PT Contoh",
        url="https://example.test/1",
        description=description,
    )


def test_one_skill_is_not_repeated():
    assert skills_phrase(["python"], "id") == "Python"
    assert skills_phrase(["python", "python"], "id") == "Python"
    assert skills_phrase(["python", "sql"], "id") == "Python dan SQL"
    assert skills_phrase(["python", "sql"], "en") == "Python and SQL"


def test_letter_with_one_skill_never_says_and_python():
    text = template_letter(make_job(), make_cfg(["python"]), random.Random(1))
    assert "Python dan Python" not in text
    assert "Python and Python" not in text


def test_letter_does_not_invent_a_production_story():
    text = template_letter(make_job(), make_cfg(["python", "sql"]), random.Random(1))
    assert "membereskan" not in text
    assert "produksi" not in text


def test_letter_uses_a_highlight_when_there_is_one():
    cfg = make_cfg(["python"], ["cut endpoint latency from 900ms to 180ms"])
    text = template_letter(
        make_job("python backend role, english speaking team"), cfg, random.Random(1)
    )
    assert "900ms" in text


def test_letter_capitalises_every_sentence():
    text = template_letter(
        make_job(), make_cfg(["python"], ["fixed a slow query"]), random.Random(3)
    )
    for sentence in text.replace("\n", " ").split(". "):
        if sentence.strip():
            assert sentence.strip()[0].isupper(), sentence
    assert capitalise("halo. dunia. selesai") == "Halo. Dunia. Selesai"


def test_letter_does_not_print_a_hostname_as_the_company():
    job = make_job()
    job.company = ""
    text = template_letter(job, make_cfg(["python"]), random.Random(2))
    assert "www." not in text
    assert "http" not in text


def test_english_posting_gets_an_english_letter():
    job = make_job(
        "we are hiring a backend engineer who knows python and sql. you will work with our team."
    )
    assert letter_language(job) == "en"
    text = template_letter(job, make_cfg(["python", "sql"]), random.Random(4))
    assert " dan " not in text


def test_lowercase_no_period_style_applies_to_letters_and_prompts():
    cfg = make_cfg(["python", "sql"])
    cfg.llm.letter_style = "lowercase_no_period"
    job = make_job()
    assert style_prose("Halo. Saya Python. Siap.", cfg) == "halo saya python siap"
    assert "tanpa tanda titik" in style_rule(cfg)
    text, source = write_letter(job, cfg)
    assert source == "template"
    assert text == text.lower()
    assert "." not in text
    assert "!" not in text and "?" not in text
