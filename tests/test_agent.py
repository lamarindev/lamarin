"""Agent: planning form content without touching the browser."""

from lamarin.agent import Field, parse_fields, plan_fields
from lamarin.config import Config, Profile
from lamarin.models import Job

JOB = Job(
    portal="ats",
    external_id="1",
    title="Backend Engineer",
    company="PT Contoh",
    url="https://example.test/1",
    description="python sql",
)


def field(**kwargs) -> Field:
    base = {
        "index": 0,
        "tag": "input",
        "type": "text",
        "name": "",
        "label": "",
        "group": "",
        "group_label": "",
        "required": False,
        "value": "",
        "disabled": False,
        "choices": None,
        "selector": '[data-lamarin="0"]',
    }
    base.update(kwargs)
    return Field(**base)


def make_cfg() -> Config:
    cfg = Config()
    cfg.profile = Profile(
        name="Nama Contoh",
        email="nama@contoh.id",
        phone="6281200000001",
        country="Indonesia",
        availability="1 bulan",
        github="https://github.com/contoh",
        relocate=True,
        expected_salary="Rp 9.000.000",
    )
    return cfg


def test_parse_fields():
    raw = [
        {
            "index": 0,
            "tag": "input",
            "type": "text",
            "name": "_systemfield_name",
            "label": "Name",
            "group": "",
            "group_label": "",
            "required": True,
            "value": "",
            "disabled": False,
            "choices": None,
            "selector": '[data-lamarin="0"]',
        }
    ]
    fields = parse_fields(raw)
    assert fields[0].caption == "Name"
    assert fields[0].required is True


def test_fill_basic_fields():
    fields = [
        field(index=0, label="Name", required=True, selector='[data-lamarin="0"]'),
        field(index=1, type="email", label="Email", required=True, selector='[data-lamarin="1"]'),
        field(index=2, type="tel", label="Phone", selector='[data-lamarin="2"]'),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "letter", JOB)
    values = {item.field.label: item.value for item in plans}
    assert values["Name"] == "Nama Contoh"
    assert values["Email"] == "nama@contoh.id"
    assert values["Phone"] == "6281200000001"
    assert unknown == []


def test_unknown_required_field_becomes_gap():
    fields = [
        field(index=0, label="Will you require visa sponsorship?", required=True),
        field(index=1, label="Name", required=True),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "letter", JOB)
    assert "Will you require visa sponsorship?" in unknown
    assert [item.field.label for item in plans] == ["Name"]


def test_optional_field_skipped():
    fields = [field(index=0, label="Veteran Status", required=False)]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "letter", JOB)
    assert unknown == []
    assert plans[0].action == "skip"


def test_bank_answers_required_field():
    fields = [field(index=0, label="Are you subject to any employment agreements?", required=True)]
    bank = {"employment agreements": "Tidak"}
    plans, unknown = plan_fields(fields, make_cfg(), bank, "letter", JOB)
    assert unknown == []
    assert plans[0].value == "Tidak"


def test_radio_group_picks_one():
    fields = [
        field(
            index=0,
            type="radio",
            name="relocate",
            label="Ya",
            group="relocate",
            group_label="Bersedia ditempatkan di luar kota?",
            required=True,
            selector='[data-lamarin="0"]',
        ),
        field(
            index=1,
            type="radio",
            name="relocate",
            label="Tidak",
            group="relocate",
            group_label="Bersedia ditempatkan di luar kota?",
            required=True,
            selector='[data-lamarin="1"]',
        ),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "letter", JOB)
    assert unknown == []
    assert len(plans) == 1
    assert plans[0].action == "choose"
    assert plans[0].field.label == "Ya"


def test_select_education():
    fields = [
        field(
            index=0,
            tag="select",
            type="select-one",
            label="Pendidikan Terakhir",
            choices=["SMA", "D3", "S1", "S2"],
            required=True,
        ),
    ]
    cfg = make_cfg()
    cfg.profile.education = "S1"
    plans, unknown = plan_fields(fields, cfg, {}, "letter", JOB)
    assert unknown == []
    assert plans[0].action == "select"
    assert plans[0].value == "S1"


def test_upload_cv():
    cfg = make_cfg()
    cfg.profile.cv_path = "/tmp/cv.pdf"
    fields = [field(index=0, type="file", label="Resume", required=True)]
    plans, unknown = plan_fields(fields, cfg, {}, "letter", JOB)
    assert unknown == []
    assert plans[0].action == "upload"


def test_cv_not_configured_becomes_gap():
    fields = [field(index=0, type="file", label="Resume/CV", required=True)]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "letter", JOB)
    assert plans == []
    assert unknown == ["CV (set profile.cv_path)"]


def test_cover_letter_uses_letter():
    fields = [field(index=0, tag="textarea", type="textarea", label="Cover letter", required=True)]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "ready-made letter", JOB)
    assert unknown == []
    assert plans[0].value == "ready-made letter"


def test_essay_without_data_becomes_gap():
    fields = [
        field(
            index=0,
            tag="textarea",
            type="textarea",
            required=True,
            label="Tell us about a time you solved a hard problem",
        ),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "letter", JOB)
    assert unknown == ["Tell us about a time you solved a hard problem"]
    assert plans == []


def test_hidden_and_disabled_skipped():
    fields = [
        field(index=0, type="hidden", label="csrf"),
        field(index=1, label="Name", disabled=True),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "letter", JOB)
    assert plans == []
    assert unknown == []


def test_document_upload_uses_the_configured_file():
    cfg = make_cfg()
    cfg.profile.documents = {"ijazah": "/tmp/ijazah.pdf"}
    fields = [field(index=0, type="file", label="Ijazah terakhir", required=True)]
    plans, unknown = plan_fields(fields, cfg, {}, "letter", JOB)
    assert [plan.action for plan in plans] == ["upload"]
    assert unknown == []


def test_missing_document_names_the_config_key():
    fields = [field(index=0, type="file", label="Transkrip nilai", required=True)]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "letter", JOB)
    assert plans == []
    assert unknown and "profile.documents" in unknown[0]


def test_source_question_uses_the_board_not_a_guess():
    cfg = make_cfg()
    assert cfg.profile.source == ""
    fields = [field(index=0, label="How did you hear about this job?", required=True)]
    plans, unknown = plan_fields(fields, cfg, {}, "letter", JOB)
    assert unknown == []
    assert plans[0].value == "the company career page"


def test_source_question_respects_a_configured_answer():
    cfg = make_cfg()
    cfg.profile.source = "Referral"
    fields = [field(index=0, label="How did you hear about us?", required=True)]
    plans, _ = plan_fields(fields, cfg, {}, "letter", JOB)
    assert plans[0].value == "Referral"


def test_numeric_input_keeps_words_out_of_number_fields():
    from lamarin.agent import numeric_input

    assert numeric_input("2 years") == "2"
    assert numeric_input("Rp 9.000.000") == "9000000"
    assert numeric_input("IDR 9,000,000 gross per month") == "9000000"
    assert numeric_input("no salary") == ""


def test_checkbox_group_matches_the_option_text():
    fields = [
        field(
            index=0,
            type="checkbox",
            label="C#",
            group="lang",
            group_label="Language",
            required=True,
            click_selector='[data-lamarin-click="0"]',
        ),
        field(
            index=1,
            type="checkbox",
            label="Java",
            group="lang",
            group_label="Language",
            required=True,
            click_selector='[data-lamarin-click="1"]',
        ),
        field(
            index=2,
            type="checkbox",
            label="Ruby",
            group="lang",
            group_label="Language",
            required=True,
            click_selector='[data-lamarin-click="2"]',
        ),
    ]
    cfg = make_cfg()
    plans, unknown = plan_fields(fields, cfg, {"Language": "Java"}, "letter", JOB)
    assert unknown == []
    assert [(plan.action, plan.field.label) for plan in plans if plan.action == "check"] == [
        ("check", "Java")
    ]
