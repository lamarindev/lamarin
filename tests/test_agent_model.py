"""Model answers for the gaps the profile does not cover."""

from lamarin.agent import Field, FormAgent, Unknown, auto_targets
from lamarin.config import Config, Profile
from lamarin.models import Job

JOB = Job(
    portal="ats",
    external_id="9",
    title="Backend Engineer",
    company="PT Contoh",
    url="https://example.test/9",
    description="python sql docker",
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
        headline="Backend engineer",
        city="Jakarta",
        availability="1 bulan",
        highlights=["cut report time from 20 minutes to 3"],
    )
    return cfg


class FakeStore:
    def __init__(self) -> None:
        self.saved: dict[str, str] = {}

    def answers(self) -> dict[str, str]:
        return {}

    def answer_question(self, label: str, answer: str) -> None:
        self.saved[label] = answer


class FakeCtx:
    def __init__(self) -> None:
        self.cfg = make_cfg()
        self.store = FakeStore()
        self.human = None
        self.notes: list[str] = []

    def note(self, message: str) -> None:
        self.notes.append(message)


class FakeModel:
    enabled = True

    def __init__(self, reply: str) -> None:
        self.reply = reply

    def complete(self, *args: object, **kwargs: object) -> str:
        return self.reply


def test_auto_targets_skips_sensitive_and_files():
    fields = [
        field(index=0, label="NIK", required=True),
        field(index=1, label="Ijazah", type="file", required=True),
        field(index=2, label="Notice period", required=True),
        field(index=3, label="Relocation", type="radio", group="reloc", group_label="Relocation"),
        field(index=4, label="Yes", type="radio", group="reloc"),
        field(index=5, label="No", type="radio", group="reloc"),
        field(index=6, type="select", label="Education", choices=["S1", "SMA"]),
    ]
    targets = auto_targets(fields, ["NIK", "Ijazah", "Notice period", "Relocation", "Education"])
    kinds = {target.caption: target.kind for target in targets}
    assert "NIK" not in kinds
    assert "Ijazah" not in kinds
    assert kinds["Notice period"] == "text"
    assert kinds["Relocation"] == "group"
    assert kinds["Education"] == "select"


def test_auto_targets_lets_sensitive_through_when_allowed():
    targets = auto_targets([field(label="NIK", required=True)], ["NIK"], allow_sensitive=True)
    assert len(targets) == 1


def test_ask_model_returns_one_of_the_offered_options():
    agent = FormAgent(FakeCtx(), JOB, "letter")
    agent.model = FakeModel("Ya")
    target = Unknown(
        "Willing to relocate", field(label="Willing to relocate"), "select", ["Yes", "No"]
    )
    assert agent.ask_model(target) == "Yes"


def test_ask_model_keeps_a_free_text_answer():
    agent = FormAgent(FakeCtx(), JOB, "letter")
    agent.model = FakeModel("1 bulan")
    target = Unknown("Notice period", field(label="Notice period"), "text")
    assert agent.ask_model(target) == "1 bulan"


def test_ask_model_refuses_to_invent():
    agent = FormAgent(FakeCtx(), JOB, "letter")
    agent.model = FakeModel("SKIP")
    target = Unknown("Expected salary", field(label="Expected salary"), "text")
    assert agent.ask_model(target) == ""


def test_plan_for_picks_the_matching_radio():
    yes = field(index=0, label="Yes", type="radio", group="g")
    no = field(index=1, label="No", type="radio", group="g")
    ctx = FakeCtx()
    agent = FormAgent(ctx, JOB, "letter")
    target = Unknown("Relocation", yes, "group", ["Yes", "No"], [yes, no])
    plan = agent.plan_for(target, "Yes")
    assert plan is not None
    assert plan.field is yes
    assert plan.action == "choose"


def test_fill_unknown_writes_and_remembers_generic_answers(monkeypatch):
    ctx = FakeCtx()
    agent = FormAgent(ctx, JOB, "letter")
    agent.model = FakeModel("1 bulan")
    notice = field(index=0, label="Notice period", required=True)
    essay = field(index=1, type="textarea", label="Tell us about a project", required=True)

    monkeypatch.setattr(agent, "snapshot", lambda page: [notice, essay])
    plans: list = []
    monkeypatch.setattr(agent, "apply_plan", lambda page, items: plans.extend(items) or 1)

    written, still = agent.fill_unknown(None, ["Notice period", "Tell us about a project"])

    assert written == 2
    assert still == []
    assert ctx.store.saved == {"Notice period": "1 bulan"}
    assert [plan.action for plan in plans] == ["fill", "fill"]


def test_fill_unknown_is_off_without_a_model():
    ctx = FakeCtx()
    agent = FormAgent(ctx, JOB, "letter")
    written, still = agent.fill_unknown(None, ["Notice period"])
    assert written == 0
    assert still == ["Notice period"]
