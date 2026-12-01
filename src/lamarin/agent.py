"""Agent pengisi form lamaran.

Bedanya dengan versi lama: tidak ada daftar selector yang ditulis tangan.
Agent memotret form apa pun, membaca label tiap kolom, mencocokkannya dengan
data profil dan bank jawaban, lalu mengisi. Kalau ada kolom wajib yang tidak
diketahui, dia berhenti dan menyebut kolom itu, bukan menebak.

Aturannya satu: jangan mengarang pengalaman. Pertanyaan esai hanya dijawab
kalau ada data pendukung di profil.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .answers import Answer, canonical, classify, display_value, pick_option, resolve
from .config import Config
from .llm import LLM, LLMError
from .models import Job

MAX_STEPS = 6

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
    """Tentukan isi tiap kolom. Fungsi murni, tanpa browser, supaya bisa diuji."""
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
                    unknown.append(item.caption)
                continue
            if any(
                word in caption for word in ("ijazah", "transkrip", "foto", "photo", "sertifikat")
            ):
                if item.required:
                    unknown.append(item.caption)
                continue
            if profile.cv_path:
                plans.append(Plan(item, Answer("", "file"), "upload"))
            elif item.required:
                unknown.append("CV (atur profile.cv_path)")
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

    # pembacaan halaman
    def snapshot(self, page) -> list[Field]:
        return parse_fields(page.evaluate(SNAPSHOT_JS) or [])

    def has_captcha(self, page) -> bool:
        try:
            return bool(page.evaluate(CAPTCHA_JS))
        except Exception:  # noqa: BLE001 - halaman bisa berpindah
            return False

    # penulisan
    def apply_plan(self, page, plans: list[Plan]) -> int:
        human = self.ctx.human
        written = 0
        for item in plans:
            locator = page.locator(item.field.selector).first
            if item.action != "upload":
                try:
                    if not locator.is_visible(timeout=600):
                        continue
                except Exception:  # noqa: BLE001 - elemen sudah hilang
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
            except Exception as exc:  # noqa: BLE001 - satu kolom gagal, lanjut
                self.ctx.note(f"kolom gagal: {item.field.caption[:40]} ({str(exc)[:60]})")
        return written

    def pick_file(self, item: Field) -> str:
        profile = self.ctx.cfg.profile
        caption = item.caption.lower()
        if any(word in caption for word in ("portfolio", "portofolio", "karya")):
            return profile.portfolio if profile.portfolio.endswith(".pdf") else ""
        if any(word in caption for word in ("ijazah", "transkrip", "diploma", "certificate")):
            return ""
        if any(word in caption for word in ("foto", "photo", "avatar")):
            return ""
        return self.pick_cv()

    def pick_cv(self) -> str:
        """CV yang paling cocok. Kunci `cv_variants` dicocokkan ke judul lowongan."""
        profile = self.ctx.cfg.profile
        heading = f"{self.job.title} {self.job.description[:400]}".lower()
        for keyword, path in profile.cv_variants.items():
            if keyword.lower() in heading and path:
                return path
        return profile.cv_path

    # navigasi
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
        "Kamu menjawab satu pertanyaan lamaran kerja dalam bahasa yang dipakai pertanyaannya. "
        "Pakai hanya fakta dari data pelamar. 60 sampai 90 kata, tanpa bullet, tanpa pembuka "
        "basa-basi, tanpa em dash. Kalau data tidak cukup untuk menjawab, jawab dengan kalimat "
        "jujur bahwa pengalaman itu belum ada. Keluarkan jawabannya saja."
    )

    def fill_essays(self, page, report: Report) -> int:
        """Pertanyaan esai dijawab model, hanya kalau ada data pendukung."""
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
                f"PERTANYAAN: {item.caption}\n\n"
                f"POSISI: {self.job.title} di {self.job.company}\n\n"
                f"DATA PELAMAR\nnama: {profile.name}\nheadline: {profile.headline}\n"
                f"skill: {', '.join(profile.skills[:8])}\n"
                f"pengalaman: {profile.years:g} tahun\n"
                + "\n".join(f"- {h}" for h in profile.highlights[:5])
            )
            try:
                text = model.complete(self.ESSAY_SYSTEM, prompt)
            except LLMError as exc:
                report.notes.append(f"esai gagal dibuat: {exc}")
                continue
            if len(text.split()) < 15:
                continue
            try:
                self.ctx.human.type_into(page.locator(item.selector).first, text[:1500])
                written += 1
                report.notes.append(f"esai dijawab model: {item.caption[:50]}")
            except Exception:  # noqa: BLE001 - kolom bisa hilang
                continue
        return written

    def looks_like_login(self, page) -> bool:
        """Jaring pengaman terakhir: jangan pernah mengetik di halaman login."""
        from .browser import is_login_wall

        try:
            title = (page.title() or "").lower()
        except Exception:  # noqa: BLE001 - judul belum ada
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
                report.stopped = "perlu login"
                return report
            fields = self.snapshot(page)
            signature = "|".join(f"{item.caption}:{item.type}" for item in fields)
            if signature and signature in seen:
                report.stopped = "form tidak berubah setelah diklik"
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
                report.stopped = "ada captcha"
                break

            nxt = self.click_word(page, NEXT_WORDS)
            if nxt:
                self.ctx.human.nudge(page)
                self.ctx.human.pause(1.2, 2.8)
                continue
            break

        # esai dijawab model kalau memang ada datanya
        if any(classify(caption) == "essay" for caption in report.unknown):
            if self.fill_essays(page, report):
                report.unknown = [u for u in report.unknown if classify(u) != "essay"]

        # putaran terakhir: submit atau berhenti
        fields = self.snapshot(page)
        if not fields:
            report.stopped = "tidak ada kolom form di halaman ini"
        elif report.captcha:
            report.stopped = "captcha, aku berhenti di sini"
        elif report.unknown and mode != "manual":
            report.stopped = "ada kolom wajib yang belum kupunya"
        elif mode == "auto":
            if self.click_word(page, SUBMIT_WORDS):
                report.stopped = "submit diklik"
            else:
                report.stopped = "tombol submit tidak ketemu"
        else:
            report.stopped = "form terisi, submit diserahkan ke kamu"
        if not fields:
            report.notes.append(
                "halaman ini tidak punya form; mungkin butuh login atau lewat aplikasi"
            )
        return report
