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
from dataclasses import dataclass
from dataclasses import field as dc_field

from .answers import (
    SENSITIVE,
    Answer,
    canonical,
    classify,
    display_value,
    normalise,
    pick_option,
    resolve,
    value_for,
)
from .config import Config
from .llm import LLM, LLMError
from .models import SUBMIT_STOP, Job

MAX_STEPS = 12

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
  const rootOf = (el) => el.getRootNode && el.getRootNode().querySelector ? el.getRootNode() : document;
  const labelOf = (el) => {
    const id = el.getAttribute('id');
    if (id) {
      const root = rootOf(el);
      const forLabel = root.querySelector(`label[for="${CSS.escape(id)}"]`);
      if (forLabel) {
        const text = forLabel.innerText.trim();
        if (text) return text;
      }
    }
    const wrap = el.closest('label');
    if (wrap) return wrap.innerText.trim();
    const aria = el.getAttribute('aria-label');
    if (aria) return aria.trim();
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const root = rootOf(el);
      const node = root.getElementById ? root.getElementById(by.split(' ')[0]) : document.getElementById(by.split(' ')[0]);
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
  const roots = [];
  const walk = (root) => {
    roots.push(root);
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  };
  walk(document);
  const nodes = [];
  for (const root of roots) {
    for (const el of root.querySelectorAll('input, select, textarea')) {
      const type = (el.getAttribute('type') || '').toLowerCase();
      if (type === 'hidden') continue;
      if (el.closest('[aria-hidden="true"]')) continue;
      if (type !== 'file' && el.getClientRects().length === 0) continue;
      nodes.push(el);
    }
  }
  const optionNodeOf = (el) => {
    let node = el.parentElement;
    for (let i = 0; node && i < 4; i++, node = node.parentElement) {
      const text = (node.innerText || '').trim();
      if (text && text.length <= 80) return node;
    }
    return el;
  };
  const optionOf = (el) => {
    const node = optionNodeOf(el);
    if (node && node !== el) return (node.innerText || '').trim().split('\\n')[0].trim().slice(0, 160);
    return '';
  };
  return nodes.map((el, i) => {
    el.setAttribute('data-lamarin', String(i));
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    const aria = (el.getAttribute('aria-label') || '').trim();
    let label = labelOf(el).slice(0, 160);
    let groupLabel = (type === 'radio' || type === 'checkbox') ? groupOf(el).slice(0, 160) : '';
    let clickSelector = '';
    if (type === 'radio' || type === 'checkbox') {
      const option = optionOf(el);
      if (option && (!label || label === aria)) label = option;
      if (!groupLabel && aria && aria !== label) groupLabel = aria;
      const node = optionNodeOf(el);
      if (node && node !== el && node.setAttribute) {
        node.setAttribute('data-lamarin-click', String(i));
        clickSelector = `[data-lamarin-click="${i}"]`;
      }
    }
    const choices = el.tagName === 'SELECT'
      ? [...el.options].map(o => o.text.trim()).filter(Boolean).slice(0, 250)
      : null;
    return {
      index: i,
      tag: el.tagName.toLowerCase(),
      type,
      name: el.getAttribute('name') || '',
      label: label,
      group: (type === 'radio' || type === 'checkbox')
        ? (el.getAttribute('name') || groupLabel || label || '')
        : '',
      group_label: groupLabel,
      required: el.hasAttribute('required') || el.getAttribute('aria-required') === 'true',
      value: (el.value || '').slice(0, 60),
      disabled: el.disabled === true,
      role: el.getAttribute('role')
        || (el.closest('[role="combobox"], .select__control, .select2-container, .choices') ? 'combobox' : ''),
      checked: el.checked === true,
      choices,
      selector: `[data-lamarin="${i}"]`,
      click_selector: clickSelector,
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
    "review",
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
    checked: bool = False
    click_selector: str = ""
    frame: int = 0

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
    confidence: float = 1.0


@dataclass
class Unknown:
    """A required field the profile could not answer, offered to the model."""

    caption: str
    field: Field
    kind: str
    options: list[str] = dc_field(default_factory=list)
    group_fields: list[Field] = dc_field(default_factory=list)


TEXT_TYPES = ("text", "textarea", "email", "tel", "url", "search", "number", "")


def auto_targets(
    fields: list[Field], unknown: list[str], allow_sensitive: bool = False
) -> list[Unknown]:
    """Which gaps the model is allowed to answer, and what it may choose from.

    Sensitive fields and file uploads never reach the model: one is not the
    agent's data to invent, the other is not text.
    """
    by_caption: dict[str, Field] = {}
    for item in fields:
        if not item.writable:
            continue
        for key in (item.caption, item.label, item.group_label):
            clean = " ".join((key or "").lower().split())
            if clean and clean not in by_caption:
                by_caption[clean] = item
    targets: list[Unknown] = []
    for caption in unknown:
        clean = " ".join((caption or "").lower().split())
        if not clean or (SENSITIVE.search(caption) and not allow_sensitive):
            continue
        item = by_caption.get(clean)
        if item is None or item.type == "file":
            continue
        if item.type in ("radio", "checkbox") and item.group:
            siblings = [f for f in fields if f.group == item.group and f.writable]
            options = [(f.label or f.value).strip() for f in siblings]
            targets.append(
                Unknown(
                    caption,
                    siblings[0] if siblings else item,
                    "group",
                    [option for option in options if option],
                    siblings,
                )
            )
            continue
        if item.choices:
            targets.append(Unknown(caption, item, "select", [str(c) for c in item.choices]))
            continue
        if item.type in TEXT_TYPES or item.role in ("combobox", "textbox"):
            targets.append(Unknown(caption, item, "text"))
    return targets


@dataclass
class Report:
    filled: int = 0
    skipped: int = 0
    unknown: list[str] = dc_field(default_factory=list)
    captcha: bool = False
    steps: int = 0
    stopped: str = ""
    notes: list[str] = dc_field(default_factory=list)
    min_confidence: float = 1.0
    low_confidence: list[str] = dc_field(default_factory=list)
    confident: bool = True
    screenshot: str = ""
    answers: list[dict] = dc_field(default_factory=list)
    plans: list[Plan] = dc_field(default_factory=list)


SOURCE_CONFIDENCE = {
    "profile": 0.95,
    "portal": 0.9,
    "cache": 0.9,
    "bank": 0.85,
    "letter": 0.8,
    "essay": 0.8,
    "model": 0.6,
    "": 0.7,
}


def confidence_of(answer: Answer | None, fuzzy: bool = False) -> float:
    if answer is None:
        return 0.0
    base = SOURCE_CONFIDENCE.get(answer.source, 0.7)
    if fuzzy:
        base -= 0.1
    return round(max(0.0, min(1.0, base)), 2)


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
            checked=bool(item.get("checked")),
            click_selector=str(item.get("click_selector", "")),
            frame=int(item.get("frame", 0)),
        )
        for item in raw
    ]


NUMERIC_LABEL_RE = re.compile(
    r"how many|how much|salary|gaji|notice period|days|years|months|salary expectation",
    re.I,
)


def is_numeric_field(field: Field) -> bool:
    return field.type == "number" or bool(NUMERIC_LABEL_RE.search(field.caption))


def numeric_input(value: str) -> str:
    """Keep a number input valid when an answer carries words or thousands dots."""
    text = (value or "").replace("Rp", " ").replace("IDR", " ")
    match = re.search(r"-?\d[\d.,]*", text)
    if not match:
        return ""
    raw = match.group(0).rstrip(".,")
    if "," in raw and "." in raw:
        raw = raw.replace(",", "")
    if "," in raw and "." not in raw:
        head, _, tail = raw.rpartition(",")
        raw = raw.replace(",", "") if len(tail) == 3 else f"{head}.{tail}"
    if "." in raw:
        parts = raw.split(".")
        if all(len(part) == 3 for part in parts[1:]):
            raw = "".join(parts)
    return raw


def plan_fields(
    fields: list[Field],
    cfg: Config,
    bank: dict[str, str],
    letter: str,
    job: Job,
    cache: dict[str, dict] | None = None,
) -> tuple[list[Plan], list[str]]:
    """Decide what each column gets. A pure function, no browser, so it can be tested."""
    profile = cfg.profile
    plans: list[Plan] = []
    unknown: list[str] = []
    decided_groups: set[str] = set()
    cache = cache or {}

    for item in fields:
        if not item.writable:
            continue
        if len(item.caption) < 3 and not item.name:
            continue
        if item.type == "file":
            caption = item.caption.lower()
            if any(word in caption for word in ("portfolio", "portofolio", "karya")):
                if profile.portfolio:
                    plans.append(Plan(item, Answer("", "file"), "upload", confidence=0.85))
                elif item.required:
                    unknown.append(f"{item.caption} (set profile.portfolio)")
                continue
            if document_for(caption, profile.documents):
                plans.append(Plan(item, Answer("", "file"), "upload", confidence=0.85))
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
                plans.append(Plan(item, Answer("", "file"), "upload", confidence=0.9))
            elif item.required:
                unknown.append("CV (set profile.cv_path)")
            continue

        # a mapping that worked before on this domain is tried first
        cached = None
        if not (item.type in ("radio", "checkbox") and item.group):
            cached = cache.get(normalise(item.caption))
        if cached and cached.get("action") in ("fill", "select", "choose", "check"):
            action = str(cached.get("action"))
            value = str(cached.get("value") or "")
            key = str(cached.get("answer_key") or "")
            if action == "fill" and not value and key:
                value = display_value(key, value_for(key, profile))
            if action == "fill" and is_numeric_field(item):
                value = numeric_input(value)
                if not value:
                    cached = None
            if action == "select":
                if item.choices:
                    picked = value if value in item.choices else pick_option(item.choices, value)
                    if picked:
                        plans.append(
                            Plan(item, Answer(picked, "cache", key), "select", picked, 0.9)
                        )
                        continue
            elif action == "fill" and value:
                plans.append(Plan(item, Answer(value, "cache", key), "fill", value, 0.9))
                continue
            elif action in ("choose", "check"):
                plans.append(Plan(item, Answer(value or "Ya", "cache", key), action, value, 0.9))
                continue

        if item.type in ("radio", "checkbox") and item.group:
            if item.group in decided_groups:
                continue
            decided_groups.add(item.group)
            caption = item.group_label or item.label
            answer = resolve(caption, profile, bank)
            siblings = [f for f in fields if f.group == item.group and f.writable]
            if answer is None:
                caption_lower = caption.lower()
                chosen_already = any(f.checked for f in siblings)
                looks_like_resume = any(
                    word in caption_lower for word in (".pdf", "resume", "cv ", "curriculum")
                )
                if chosen_already or looks_like_resume:
                    plans.append(Plan(item, None, "skip"))
                elif any(f.required for f in siblings) or (item.type == "radio" and caption):
                    unknown.append(caption or item.group)
                else:
                    plans.append(Plan(item, None, "skip"))
                continue
            conf = confidence_of(answer)
            if item.type == "checkbox":
                positive = answer.value.strip().lower() in (
                    "ya",
                    "yes",
                    "true",
                    "1",
                    "bersedia",
                    "setuju",
                )
                wanted = [
                    canonical(chunk.strip()) for chunk in answer.value.split("|") if chunk.strip()
                ]
                matched = []
                if not positive:
                    for sib in siblings:
                        if canonical(sib.label or sib.value) in wanted:
                            matched.append(sib)
                if matched:
                    for sib in matched:
                        plans.append(Plan(sib, answer, "check", confidence=conf))
                else:
                    plans.append(
                        Plan(item, answer, "check" if positive else "skip", confidence=conf)
                    )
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
                    fuzzy = canonical(wanted) != canonical(answer.value.split("|")[-1])
                    plans.append(
                        Plan(
                            sib,
                            answer,
                            "choose",
                            confidence=confidence_of(answer, fuzzy=fuzzy),
                        )
                    )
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
            plans.append(Plan(item, answer, "fill", value, confidence_of(answer)))
            continue

        conf = confidence_of(answer)
        if item.choices:
            wanted = pick_option(item.choices, answer.value)
            if wanted:
                fuzzy = canonical(wanted) != canonical(answer.value)
                plans.append(
                    Plan(
                        item,
                        answer,
                        "select",
                        wanted,
                        confidence=confidence_of(answer, fuzzy=fuzzy),
                    )
                )
            elif item.required:
                unknown.append(caption)
            continue

        if answer.value:
            plans.append(
                Plan(
                    item,
                    answer,
                    "fill",
                    display_value(answer.key, answer.value),
                    confidence=conf,
                )
            )

    return plans, unknown


class FormAgent:
    def __init__(self, ctx, job: Job, letter: str) -> None:
        self.ctx = ctx
        self.job = job
        self.letter = letter
        self.bank = dict(ctx.store.answers())
        self.bank.update(ctx.cfg.profile.answers)
        self.model = LLM(ctx.cfg.llm)
        self.unresolved: list[str] = []
        self.domain = ""
        self.cache: dict[str, dict] = {}
        self.tailored_cv = ""

    # page reading
    def frames(self, page) -> list:
        frames = list(page.frames or [])
        return frames or [page.main_frame]

    def snapshot(self, page) -> list[Field]:
        collected: list[dict] = []
        for position, frame in enumerate(self.frames(page)):
            try:
                raw = frame.evaluate(SNAPSHOT_JS) or []
            except Exception:  # noqa: BLE001 - cross origin or detached frame
                continue
            for item in raw:
                item["frame"] = position
                collected.append(item)
        return parse_fields(collected)

    def frame_for(self, page, index: int):
        frames = self.frames(page)
        if 0 <= index < len(frames):
            return frames[index]
        return page.main_frame

    def load_cache(self, page) -> None:
        try:
            from urllib.parse import urlparse

            self.domain = (urlparse(page.url or "").hostname or "").lower()
        except Exception:  # noqa: BLE001 - page may be blank
            self.domain = ""
        self.cache = {}
        if not self.domain:
            return
        for row in self.ctx.store.mappings_for(self.domain):
            self.cache[normalise(row["label"])] = row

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
            frame = self.frame_for(page, item.field.frame)
            locator = frame.locator(item.field.selector).first
            click_target = locator
            if item.action in ("choose", "check") and item.field.click_selector:
                click_target = frame.locator(item.field.click_selector).first
            if item.action != "upload":
                try:
                    if not click_target.is_visible(timeout=600):
                        if item.action in ("choose", "check"):
                            click_target = locator
                        else:
                            continue
                except Exception:  # noqa: BLE001 - the element is already gone
                    continue
            try:
                human.scroll_to(click_target)
                if item.action == "fill":
                    value = item.value
                    if is_numeric_field(item.field):
                        value = numeric_input(value) or value
                    if item.field.value.strip() == value.strip():
                        continue
                    if item.field.type == "date":
                        human.type_into(locator, value[:10])
                        locator.press("Escape")
                        human.pause(0.3, 0.8)
                    else:
                        human.type_into(locator, value)
                    if item.field.role == "combobox":
                        human.pause(0.6, 1.4)
                        options = frame.locator('[role="option"]')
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
                elif item.action in ("choose", "check"):
                    if item.field.checked:
                        continue
                    done = False
                    try:
                        locator.check(force=True, timeout=2500)
                        if locator.is_checked(timeout=1000):
                            done = True
                    except Exception:  # noqa: BLE001 - custom radio may need a JS click
                        pass
                    if not done:
                        try:
                            locator.evaluate("(el) => el.click()")
                            if locator.is_checked(timeout=1000):
                                done = True
                        except Exception:  # noqa: BLE001 - fall back to the visible label
                            pass
                    if not done:
                        human.click(click_target)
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
                self._remember(item)
                if human.chance(0.45):
                    human.nudge(page)
            except Exception as exc:  # noqa: BLE001 - one field failed, keep going
                self.ctx.note(f"field failed: {item.field.caption[:40]} ({str(exc)[:60]})")
                self._remember(item, ok=False)
        return written

    def _remember(self, item: Plan, ok: bool = True) -> None:
        """Store what worked on this domain, so the next visit is faster."""
        if not self.domain or item.answer is None:
            return
        if item.action not in ("fill", "select", "choose", "check"):
            return
        signature = f"{item.field.type}:{item.field.name}"
        try:
            self.ctx.store.save_mapping(
                self.domain,
                normalise(item.field.caption),
                signature,
                item.answer.key,
                item.action,
                item.value or item.answer.value,
                ok=ok,
            )
        except Exception:  # noqa: BLE001 - cache is an optimisation, not a requirement
            pass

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
        """The closest CV. A tailored PDF for this job wins, then variants, then the base."""
        profile = self.ctx.cfg.profile
        tailored = getattr(self, "tailored_cv", "")
        if tailored:
            return tailored
        heading = f"{self.job.title} {self.job.description[:400]}".lower()
        for keyword, path in profile.cv_variants.items():
            if keyword.lower() in heading and path:
                return path
        return profile.cv_path

    # gaps the model may answer
    ANSWER_SYSTEM = (
        "You fill one field on a job application form. Use only the applicant data given. "
        "Never invent employers, dates, degrees, numbers, or experience. If the data does not "
        "answer the question, reply exactly SKIP. Use the language of the question. Reply with "
        "the answer only: no preamble, no bullets, no em dash."
    )

    def profile_block(self) -> list[str]:
        p = self.ctx.cfg.profile
        lines = [
            f"name: {p.name}",
            f"headline: {p.headline}",
            f"experience: {p.years:g} years",
            f"skills: {', '.join(p.skills[:12])}",
            f"city: {p.city}",
            f"country: {p.country}",
            f"education: {p.education} {p.major}".strip(),
            f"gpa: {p.gpa}",
            f"graduation year: {p.grad_year}",
            f"expected salary: {p.expected_salary}",
            f"notice period: {p.availability}",
            f"willing to relocate: {'yes' if p.relocate else 'no'}",
            f"willing to work shifts: {'yes' if p.shift_ok else 'no'}",
            f"portfolio: {p.portfolio}",
            f"linkedin: {p.linkedin}",
            f"github: {p.github}",
        ]
        lines += [f"- {item}" for item in p.highlights[:5]]
        return [line for line in lines if line.strip() not in ("", "-")]

    def ask_model(self, target: Unknown) -> str:
        """One short answer, or empty when the profile has no fact to stand on."""
        question = f"QUESTION: {target.caption}"
        if target.options:
            question += (
                "\nALLOWED ANSWERS: "
                + " | ".join(target.options[:40])
                + "\nPick one allowed answer exactly as written, or SKIP."
            )
        prompt = (
            f"{question}\n\nROLE: {self.job.title} at {self.job.company}\n"
            f"JOB TEXT: {self.job.description[:500]}\n\nAPPLICANT\n"
            + "\n".join(self.profile_block())
        )
        try:
            from .tailor import style_rule

            text = self.model.complete(
                self.ANSWER_SYSTEM + style_rule(self.ctx.cfg), prompt, timeout=40, temperature=0.2
            )
        except LLMError:
            return ""
        clean = " ".join((text or "").split()).strip("\"'` ")
        if not clean or clean.upper().startswith("SKIP"):
            return ""
        if target.options:
            return pick_option(target.options, clean)
        if len(clean) < 2:
            return ""
        from .tailor import style_prose

        return style_prose(clean[:1200], self.ctx.cfg)[:1200]

    def plan_for(self, target: Unknown, answer: str) -> Plan | None:
        if target.kind == "group":
            for sibling in target.group_fields:
                if canonical(sibling.label or sibling.value) == canonical(answer):
                    return Plan(sibling, Answer(answer, "model"), "choose", confidence=0.6)
            return None
        action = "select" if target.kind == "select" else "fill"
        return Plan(target.field, Answer(answer, "model"), action, answer, confidence=0.6)

    def fill_unknown(self, page, unknown: list[str]) -> tuple[int, list[str]]:
        """Fill what the profile and the bank did not cover, and keep what it could not.

        Answers to generic questions go back to the bank so the next form is cheaper.
        Job-specific essays are not stored: they only fit the posting they were written for.
        """
        if not self.ctx.cfg.apply.auto_fill or not self.model.enabled:
            return 0, list(unknown)
        targets = auto_targets(self.snapshot(page), unknown, self.ctx.cfg.profile.allow_sensitive)
        covered = {target.caption for target in targets}
        still = [caption for caption in unknown if caption not in covered]
        written = 0
        for target in targets:
            answer = self.ask_model(target)
            if not answer:
                still.append(target.caption)
                continue
            plan = self.plan_for(target, answer)
            if plan is None:
                still.append(target.caption)
                continue
            before = written
            written += self.apply_plan(page, [plan])
            if written == before:
                still.append(target.caption)
                continue
            if classify(target.caption) != "essay":
                self.ctx.store.answer_question(target.caption, answer)
            self.ctx.note(f"model answered: {target.caption[:40]}")
        return written, still

    # navigation
    def click_word(self, page, words: tuple[str, ...]) -> bool:
        height = (page.viewport_size or {}).get("height", 900)

        def in_view(item) -> bool:
            try:
                if not item.is_visible():
                    return False
                box = item.bounding_box()
                return bool(box) and box["y"] >= -4 and box["y"] + box["height"] <= height + 4
            except Exception:  # noqa: BLE001 - detached node
                return False

        for frame in self.frames(page):
            for word in words:
                try:
                    buttons = frame.get_by_role("button", name=re.compile(word, re.I))
                    shown = [
                        (
                            0 if (buttons.nth(i).inner_text() or "").strip().lower() == word else 1,
                            buttons.nth(i),
                        )
                        for i in range(buttons.count())
                        if in_view(buttons.nth(i))
                    ]
                    if shown:
                        button = sorted(shown, key=lambda pair: pair[0])[0][1]
                        try:
                            button.click(timeout=4000)
                        except Exception:  # noqa: BLE001 - overlay may intercept
                            button.evaluate("(el) => el.click()")
                        self.ctx.human.pause(0.6, 1.6)
                        return True
                    links = frame.get_by_role("link", name=re.compile(word, re.I))
                    shown_links = [
                        (
                            0 if (links.nth(i).inner_text() or "").strip().lower() == word else 1,
                            links.nth(i),
                        )
                        for i in range(links.count())
                        if in_view(links.nth(i))
                    ]
                    if shown_links:
                        link = sorted(shown_links, key=lambda pair: pair[0])[0][1]
                        try:
                            link.click(timeout=4000)
                        except Exception:  # noqa: BLE001 - overlay may intercept
                            link.evaluate("(el) => el.click()")
                        self.ctx.human.pause(0.6, 1.6)
                        return True
                except Exception:  # noqa: BLE001 - detached frame
                    continue
        return False

    ESSAY_SYSTEM = (
        "You answer one job application question in the language the question uses. "
        "Use only facts from the applicant data. 40 to 70 words, no bullets, no small talk "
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
                from .tailor import style_prose, style_rule

                text = model.complete(self.ESSAY_SYSTEM + style_rule(self.ctx.cfg), prompt)
            except LLMError as exc:
                report.notes.append(f"essay generation failed: {exc}")
                continue
            text = style_prose(text, self.ctx.cfg)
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

    def capture(self, page, report: Report) -> None:
        """Evidence of what is about to be sent: the whole form, in one image."""
        from . import paths

        folder = paths.STATE_DIR / "evidence"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{self.job.id[:8]}-{int(__import__('time').time())}.png"
        try:
            page.screenshot(path=str(target), full_page=True)
            report.screenshot = str(target)
        except Exception:  # noqa: BLE001 - evidence is best effort
            pass
        report.answers.extend(
            {
                "field": item.field.caption[:120],
                "value": item.value[:300],
                "action": item.action,
                "source": item.answer.source if item.answer else "",
                "confidence": item.confidence,
            }
            for item in report.plans
        )

    def solve_captcha(self, page) -> bool:
        from .captcha import solve_page

        try:
            return solve_page(self.ctx.cfg, page, note=self.ctx.note)
        except Exception as exc:  # noqa: BLE001 - a solver failure falls back to stopping
            self.ctx.note(f"captcha solver failed: {type(exc).__name__}")
            return False

    def run(self, page, mode: str, require_confident: bool = False) -> Report:
        report = Report()
        seen: set[str] = set()
        self.load_cache(page)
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

            plans, unknown = plan_fields(
                fields, self.ctx.cfg, self.bank, self.letter, self.job, self.cache
            )
            for plan in plans:
                if plan.action == "skip":
                    continue
                report.plans.append(plan)
                if plan.field.required:
                    report.min_confidence = min(report.min_confidence, plan.confidence)
                    if plan.confidence < self.ctx.cfg.apply.confident_threshold:
                        report.low_confidence.append(
                            f"{plan.field.caption[:60]} ({plan.confidence:.2f})"
                        )
            report.filled += self.apply_plan(page, plans)
            unknown = unknown + self.unresolved
            self.unresolved = []
            report.skipped += sum(1 for item in plans if item.action == "skip")
            if unknown:
                added, unknown = self.fill_unknown(page, unknown)
                report.filled += added
                if added:
                    report.notes.append(f"model filled {added} field(s) the profile did not cover")
            for caption in unknown:
                if caption not in report.unknown:
                    report.unknown.append(caption)

            if self.has_captcha(page):
                report.captcha = True
                if self.solve_captcha(page):
                    report.notes.append("captcha solved by the configured service")
                    report.captcha = False
                    continue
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

        report.confident = not report.unknown and not report.low_confidence
        if report.low_confidence:
            report.notes.append("low confidence: " + "; ".join(report.low_confidence[:5]))

        # final round: submit or stop
        fields = self.snapshot(page)
        if not fields:
            report.stopped = "no form fields on this page"
        elif report.captcha:
            report.stopped = "captcha, stopping here"
        elif report.unknown and mode != "manual":
            report.stopped = "required fields I have no data for"
        elif mode == "auto" and require_confident and not report.confident:
            report.stopped = "not every field is confident, holding for a human"
        elif mode == "auto":
            self.capture(page, report)
            if self.click_word(page, SUBMIT_WORDS):
                report.stopped = SUBMIT_STOP
            else:
                report.stopped = "submit button not found"
        else:
            self.capture(page, report)
            report.stopped = "form filled, submit left to you"
        if report.screenshot:
            report.notes.append(f"screenshot: {report.screenshot}")
        if not fields:
            report.notes.append("this page has no form; it may need a login or an app")
        return report
