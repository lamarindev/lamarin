"""Agent that fills job application forms.

The difference from the old version: no hand-written selector list. The agent
snapshots any form, reads the label of every column, matches it against the
profile and the answer bank, then fills it. If a required column is unknown, it
stops and names that column instead of guessing.

One rule: never invent experience. Essay questions are only answered when the
profile has supporting data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .answers import Answer, canonical, classify, display_value, pick_option, resolve
from .config import Config
from .llm import LLM, LLMError
from .models import SUBMIT_STOP, Job

MAX_STEPS = 6

# a form asks "how did you hear about us"; the honest answer is the board it came from
PORTAL_LABELS = {
    "kalibrr": "Kalibrr",
    "glints": "Glints",
    "dealls": "Dealls",
    "jobstreet": "JobStreet",
    "linkedin": "LinkedIn",
    "ats": "the company career page",
}


def document_for(caption: str, documents: dict[str, str]) -> str:
    """Path for a file field, matched by the word the label uses."""
    lowered = (caption or "").lower()
    for keyword, path in documents.items():
        if keyword and path and keyword.lower() in lowered:
            return path
    return ""


SNAPSHOT_JS = """
() => {
  const labelOf = (el) => {
    const id = el.getAttribute('id');
    if (id) {
      const forLabel = document.querySelector(`label[for="${CSS.escape(id)}"]`);
      if (forLabel) return forLabel.innerText.trim();
    }
    const wrap = el.closest('label');
    if (wrap) return wrap.innerText.trim();
    const aria = el.getAttribute('aria-label');
    if (aria) return aria.trim();
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const node = document.getElementById(by.split(' ')[0]);
      if (node) return node.innerText.trim();
    }
    return el.getAttribute('placeholder') || '';
  };
  const groupOf = (el) => {
    const box = el.closest('fieldset');
    if (box) {
      const legend = box.querySelector('legend');
      if (legend) return legend.innerText.trim();
    }
    const holder = el.closest('div, li, section');
    if (holder) {
      const first = holder.querySelector('label, legend, .label, strong, h3, p');
      if (first && first.innerText.trim().length > 2) return first.innerText.trim();
      const parent = holder.parentElement;
      if (parent) {
        const prev = parent.previousElementSibling;
        if (prev && prev.innerText.trim().length > 2) return prev.innerText.trim();
      }
    }
    return '';
  };
  const nodes = [...document.querySelectorAll('input, select, textarea')]
    .filter(el => (el.getAttribute('type') || '').toLowerCase() !== 'hidden')
    .filter(el => !el.closest('[aria-hidden="true"]'))
    .filter(el => el.getClientRects().length > 0);
  return nodes.map((el, i) => {
    el.setAttribute('data-lamarin', String(i));
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    const choices = el.tagName === 'SELECT'
      ? [...el.options].map(o => o.text.trim()).filter(Boolean).slice(0, 40)
      : null;
    return {
      index: i,
      tag: el.tagName.toLowerCase(),
      type,
      name: el.getAttribute('name') || '',
      label: labelOf(el).slice(0, 160),
      group: (type === 'radio' || type === 'checkbox') ? (el.getAttribute('name') || '') : '',
      group_label: (type === 'radio' || type === 'checkbox') ? groupOf(el).slice(0, 160) : '',
      required: el.hasAttribute('required') || el.getAttribute('aria-required') === 'true',
      value: (el.value || '').slice(0, 60),
      disabled: el.disabled === true,
      role: el.getAttribute('role')
        || (el.closest('[role="combobox"], .select__control, .select2-container, .choices') ? 'combobox' : ''),
      choices,
      selector: `[data-lamarin="${i}"]`,
    };
  });
}
"""

CAPTCHA_JS = """
() => {
  const html = document.documentElement.innerHTML;
  return /g-recaptcha|hcaptcha|cf-turnstile|recaptcha\\/api/i.test(html);
}
"""

NEXT_WORDS = (
    "next",
    "lanjut",
    "lanjutkan",
    "selanjutnya",
    "berikutnya",
    "continue",
    "save and continue",
)
SUBMIT_WORDS = (
    "submit",
    "kirim",
    "lamar",
    "apply",
    "send application",
    "kirim lamaran",
    "submit application",
)


@dataclass
class Field:
    index: int
    tag: str
    type: str
    name: str
    label: str
    group: str
    group_label: str
    required: bool
    value: str
    disabled: bool
    choices: list[str] | None
    selector: str
    role: str = ""

    @property
    def caption(self) -> str:
        return (self.label or self.group_label or self.name or "").strip()

    @property
    def writable(self) -> bool:
        return not self.disabled and self.type not in (
            "submit",
            "button",
            "image",
            "reset",
            "hidden",
        )


@dataclass
class Plan:
    field: Field
    answer: Answer | None
    action: str
    value: str = ""


@dataclass
class Report:
    filled: int = 0
    skipped: int = 0
    unknown: list[str] = field(default_factory=list)
    captcha: bool = False
    steps: int = 0
    stopped: str = ""
    notes: list[str] = field(default_factory=list)


def parse_fields(raw: list[dict]) -> list[Field]:
    return [
        Field(
            index=int(item.get("index", 0)),
            tag=str(item.get("tag", "")),
            type=str(item.get("type", "")),
            name=str(item.get("name", "")),
            label=str(item.get("label", "")),
            group=str(item.get("group", "")),
            group_label=str(item.get("group_label", "")),
            required=bool(item.get("required")),
            value=str(item.get("value", "")),
            disabled=bool(item.get("disabled")),
            choices=item.get("choices"),
            selector=str(item.get("selector", "")),
            role=str(item.get("role", "")),
        )
        for item in raw
    ]


def plan_fields(
    fields: list[Field],
    cfg: Config,
    bank: dict[str, str],
    letter: str,
    job: Job,
) -> tuple[list[Plan], list[str]]:
    """Decide what each column gets. A pure function, no browser, so it can be tested."""
    profile = cfg.profile
    plans: list[Plan] = []
    unknown: list[str] = []
    decided_groups: set[str] = set()

    for item in fields:
        if not item.writable:
            continue
        if len(item.caption) < 3 and not item.name:
            continue
        if item.type == "file":
            caption = item.caption.lower()
            profile = cfg.profile
            if any(word in caption for word in ("portfolio", "portofolio", "karya")):
                if profile.portfolio:
                    plans.append(Plan(item, Answer("", "file"), "upload"))
                elif item.required:
                    unknown.append(f"{item.caption} (set profile.portfolio)")
                continue
            if document_for(caption, profile.documents):
                plans.append(Plan(item, Answer("", "file"), "upload"))
                continue
            if any(
                word in caption
                for word in (
                    "ijazah",
                    "transkrip",
                    "diploma",
                    "sertifikat",
                    "certificate",
                    "foto",
                    "photo",
                    "avatar",
                    "ktp",
                    "npwp",
                )
            ):
                if item.required:
                    unknown.append(f"{item.caption} (set profile.documents)")
                continue
            if profile.cv_path:
                plans.append(Plan(item, Answer("", "file"), "upload"))
            elif item.required:
                unknown.append("CV (set profile.cv_path)")
            continue
        if item.type in ("radio", "checkbox") and item.group:
            if item.group in decided_groups:
                continue
            decided_groups.add(item.group)
            caption = item.group_label or item.label
            answer = resolve(caption, profile, bank)
            siblings = [f for f in fields if f.group == item.group and f.writable]
            if answer is None:
                if any(f.required for f in siblings):
                    unknown.append(caption or item.group)
                else:
                    plans.append(Plan(item, None, "skip"))
                continue
            if item.type == "checkbox":
                positive = answer.value.strip().lower() in (
                    "ya",
                    "yes",
                    "true",
                    "1",
                    "bersedia",
                    "setuju",
                )
                plans.append(Plan(item, answer, "check" if positive else "skip"))
                continue
            chunks = answer.value.split("|")
            wanted = (
                pick_option([f.label or f.value for f in siblings], chunks[-1]) if chunks else ""
            )
            if not wanted:
                unknown.append(caption or item.group)
                continue
            for sib in siblings:
                if (sib.label or sib.value).strip() == wanted:
                    plans.append(Plan(sib, answer, "choose"))
                    break
            continue

        caption = item.caption
        answer = resolve(caption, profile, bank)
        if answer is None and classify(caption) == "source":
            label = PORTAL_LABELS.get(job.portal, "")
            if label:
                answer = Answer(label, "portal", "source")
        if answer is None:
            if item.required:
                unknown.append(caption or item.name)
            else:
                plans.append(Plan(item, None, "skip"))
            continue

        if answer.source in ("letter", "essay"):
            value = letter if answer.key == "letter" else ""
            if not value:
                if item.required:
                    unknown.append(caption)
                continue
            plans.append(Plan(item, answer, "fill", value))
            continue

        if item.choices:
            wanted = pick_option(item.choices, answer.value)
            if wanted:
                plans.append(Plan(item, answer, "select", wanted))
            elif item.required:
                unknown.append(caption)
            continue

        if answer.value:
            plans.append(Plan(item, answer, "fill", display_value(answer.key, answer.value)))

    return plans, unknown


class FormAgent:
    def __init__(self, ctx, job: Job, letter: str) -> None:
        self.ctx = ctx
        self.job = job
        self.letter = letter
        self.bank = dict(ctx.store.answers())
        self.bank.update(ctx.cfg.profile.answers)
        self.unresolved: list[str] = []

    # page reading
    def snapshot(self, page) -> list[Field]:
        return parse_fields(page.evaluate(SNAPSHOT_JS) or [])

    def has_captcha(self, page) -> bool:
        try:
            return bool(page.evaluate(CAPTCHA_JS))
        except Exception:  # noqa: BLE001 - the page may change
            return False

    # writing
    def apply_plan(self, page, plans: list[Plan]) -> int:
        human = self.ctx.human
        written = 0
        for item in plans:
            locator = page.locator(item.field.selector).first
            if item.action != "upload":
                try:
                    if not locator.is_visible(timeout=600):
                        continue
                except Exception:  # noqa: BLE001 - the element is already gone
                    continue
            try:
                human.scroll_to(locator)
                if item.action == "fill":
                    if item.field.value.strip() == item.value.strip():
                        continue
                    human.type_into(locator, item.value)
                    if item.field.role == "combobox":
                        human.pause(0.6, 1.4)
                        options = page.locator('[role="option"]')
                        wanted = canonical(item.value)
                        picked = False
                        for position in range(min(options.count(), 30)):
                            option = options.nth(position)
                            if canonical(option.inner_text() or "") == wanted:
                                human.click(option)
                                picked = True
                                break
                        if not picked:
                            locator.fill("")
                            self.unresolved.append(item.field.caption)
                elif item.action == "select":
                    locator.select_option(label=item.value)
                    human.pause(0.3, 0.9)
                elif item.action == "choose":
                    locator.check()
                    human.pause(0.3, 0.9)
                elif item.action == "check":
                    locator.check()
                    human.pause(0.3, 0.9)
                elif item.action == "upload":
                    path = self.pick_file(item.field)
                    if not path:
                        continue
                    locator.set_input_files(path)
                    human.pause(0.6, 1.4)
                else:
                    continue
                written += 1
                if human.chance(0.45):
                    human.nudge(page)
            except Exception as exc:  # noqa: BLE001 - one field failed, keep going
                self.ctx.note(f"field failed: {item.field.caption[:40]} ({str(exc)[:60]})")
        return written

    def pick_file(self, item: Field) -> str:
        profile = self.ctx.cfg.profile
        caption = item.caption.lower()
        if any(word in caption for word in ("portfolio", "portofolio", "karya")):
            return profile.portfolio if profile.portfolio.lower().endswith(".pdf") else ""
        document = document_for(caption, profile.documents)
        if document:
            return document
        return self.pick_cv()

    def pick_cv(self) -> str:
        """The closest CV. `cv_variants` keys are matched against the job title."""
        profile = self.ctx.cfg.profile
        heading = f"{self.job.title} {self.job.description[:400]}".lower()
        for keyword, path in profile.cv_variants.items():
            if keyword.lower() in heading and path:
                return path
        return profile.cv_path

    # navigation
    def click_word(self, page, words: tuple[str, ...]) -> bool:
        for word in words:
            button = page.get_by_role("button", name=re.compile(word, re.I))
            if button.count():
                self.ctx.human.click(button.first)
                return True
            link = page.get_by_role("link", name=re.compile(word, re.I))
            if link.count():
                self.ctx.human.click(link.first)
                return True
        return False

    ESSAY_SYSTEM = (
        "You answer one job application question in the language the question uses. "
        "Use only facts from the applicant data. 60 to 90 words, no bullets, no small talk "
        "opening, no em dash. If the data is not enough to answer, say honestly that the "
        "experience is not there yet. Output the answer only."
    )

    def fill_essays(self, page, report: Report) -> int:
        """Essay questions are answered by the model, only when supporting data exists."""
        model = LLM(self.ctx.cfg.llm)
        profile = self.ctx.cfg.profile
        if not model.enabled or not (profile.highlights or profile.headline):
            return 0
        targets = [
            item
            for item in self.snapshot(page)
            if item.writable
            and item.type in ("textarea", "text")
            and classify(item.caption) == "essay"
        ]
        written = 0
        for item in targets[:3]:
            prompt = (
                f"QUESTION: {item.caption}\n\n"
                f"ROLE: {self.job.title} at {self.job.company}\n\n"
                f"APPLICANT DATA\nname: {profile.name}\nheadline: {profile.headline}\n"
                f"skills: {', '.join(profile.skills[:8])}\n"
                f"experience: {profile.years:g} years\n"
                + "\n".join(f"- {h}" for h in profile.highlights[:5])
            )
            try:
                text = model.complete(self.ESSAY_SYSTEM, prompt)
            except LLMError as exc:
                report.notes.append(f"essay generation failed: {exc}")
                continue
            if len(text.split()) < 15:
                continue
            try:
                self.ctx.human.type_into(page.locator(item.selector).first, text[:1500])
                written += 1
                report.notes.append(f"essay answered by the model: {item.caption[:50]}")
            except Exception:  # noqa: BLE001 - the field may disappear
                continue
        return written

    def looks_like_login(self, page) -> bool:
        """Last safety net: never type on a login page."""
        from .browser import is_login_wall

        try:
            title = (page.title() or "").lower()
        except Exception:  # noqa: BLE001 - no title yet
            title = ""
        if any(word in title for word in ("sign in", "signin", "log in", "login", "masuk")):
            return True
        return is_login_wall(page)

    def run(self, page, mode: str) -> Report:
        report = Report()
        seen: set[str] = set()
        for step in range(MAX_STEPS):
            report.steps = step + 1
            if self.looks_like_login(page):
                report.stopped = "login required"
                return report
            fields = self.snapshot(page)
            signature = "|".join(f"{item.caption}:{item.type}" for item in fields)
            if signature and signature in seen:
                report.stopped = "form did not change after the click"
                break
            seen.add(signature)

            plans, unknown = plan_fields(fields, self.ctx.cfg, self.bank, self.letter, self.job)
            report.filled += self.apply_plan(page, plans)
            unknown = unknown + self.unresolved
            self.unresolved = []
            report.skipped += sum(1 for item in plans if item.action == "skip")
            for caption in unknown:
                if caption not in report.unknown:
                    report.unknown.append(caption)

            if self.has_captcha(page):
                report.captcha = True
                report.stopped = "captcha present"
                break

            nxt = self.click_word(page, NEXT_WORDS)
            if nxt:
                self.ctx.human.nudge(page)
                self.ctx.human.pause(1.2, 2.8)
                continue
            break

        # essays are answered by the model only when the data exists
        if any(classify(caption) == "essay" for caption in report.unknown):
            if self.fill_essays(page, report):
                report.unknown = [u for u in report.unknown if classify(u) != "essay"]

        # final round: submit or stop
        fields = self.snapshot(page)
        if not fields:
            report.stopped = "no form fields on this page"
        elif report.captcha:
            report.stopped = "captcha, stopping here"
        elif report.unknown and mode != "manual":
            report.stopped = "required fields I have no data for"
        elif mode == "auto":
            if self.click_word(page, SUBMIT_WORDS):
                report.stopped = SUBMIT_STOP
            else:
                report.stopped = "submit button not found"
        else:
            report.stopped = "form filled, submit left to you"
        if not fields:
            report.notes.append("this page has no form; it may need a login or an app")
        return report
