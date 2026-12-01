"""Agent: perencanaan isi form tanpa menyentuh browser."""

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


def test_isi_kolom_dasar():
    fields = [
        field(index=0, label="Name", required=True, selector='[data-lamarin="0"]'),
        field(index=1, type="email", label="Email", required=True, selector='[data-lamarin="1"]'),
        field(index=2, type="tel", label="Phone", selector='[data-lamarin="2"]'),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "surat", JOB)
    values = {item.field.label: item.value for item in plans}
    assert values["Name"] == "Nama Contoh"
    assert values["Email"] == "nama@contoh.id"
    assert values["Phone"] == "6281200000001"
    assert unknown == []


def test_kolom_wajib_tak_dikenal_jadi_lubang():
    fields = [
        field(index=0, label="Will you require visa sponsorship?", required=True),
        field(index=1, label="Name", required=True),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "surat", JOB)
    assert "Will you require visa sponsorship?" in unknown
    assert [item.field.label for item in plans] == ["Name"]


def test_kolom_opsional_dilewati():
    fields = [field(index=0, label="Veteran Status", required=False)]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "surat", JOB)
    assert unknown == []
    assert plans[0].action == "skip"


def test_bank_menjawab_kolom_wajib():
    fields = [field(index=0, label="Are you subject to any employment agreements?", required=True)]
    bank = {"employment agreements": "Tidak"}
    plans, unknown = plan_fields(fields, make_cfg(), bank, "surat", JOB)
    assert unknown == []
    assert plans[0].value == "Tidak"


def test_radio_group_dipilih_satu():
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
    plans, unknown = plan_fields(fields, make_cfg(), {}, "surat", JOB)
    assert unknown == []
    assert len(plans) == 1
    assert plans[0].action == "choose"
    assert plans[0].field.label == "Ya"


def test_select_pendidikan():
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
    plans, unknown = plan_fields(fields, cfg, {}, "surat", JOB)
    assert unknown == []
    assert plans[0].action == "select"
    assert plans[0].value == "S1"


def test_upload_cv():
    cfg = make_cfg()
    cfg.profile.cv_path = "/tmp/cv.pdf"
    fields = [field(index=0, type="file", label="Resume", required=True)]
    plans, unknown = plan_fields(fields, cfg, {}, "surat", JOB)
    assert unknown == []
    assert plans[0].action == "upload"


def test_cv_belum_diatur_jadi_lubang():
    fields = [field(index=0, type="file", label="Resume/CV", required=True)]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "surat", JOB)
    assert plans == []
    assert unknown == ["CV (atur profile.cv_path)"]


def test_cover_letter_memakai_surat():
    fields = [field(index=0, tag="textarea", type="textarea", label="Cover letter", required=True)]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "surat yang sudah jadi", JOB)
    assert unknown == []
    assert plans[0].value == "surat yang sudah jadi"


def test_esai_tanpa_data_jadi_lubang():
    fields = [
        field(
            index=0,
            tag="textarea",
            type="textarea",
            required=True,
            label="Tell us about a time you solved a hard problem",
        ),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "surat", JOB)
    assert unknown == ["Tell us about a time you solved a hard problem"]
    assert plans == []


def test_hidden_dan_disabled_dilewati():
    fields = [
        field(index=0, type="hidden", label="csrf"),
        field(index=1, label="Name", disabled=True),
    ]
    plans, unknown = plan_fields(fields, make_cfg(), {}, "surat", JOB)
    assert plans == []
    assert unknown == []
