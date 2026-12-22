"""Glints.

The explore page renders 30 jobs in __NEXT_DATA__, that is the fast path.
Page two and up come from the internal GraphQL, and GraphQL rejects outside
clients (Cloudflare 403), so extra requests have to run from inside a tab
that already has glints.com open.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from ..answers import canonical, pick_option, resolve
from ..models import Application, Job, now, plain
from ..tailor_cv import ensure as ensure_cv
from .base import Ctx, Portal

EXPLORE = "https://glints.com/id/opportunities/jobs/explore"
GRAPHQL = "/api/v2-alc/graphql?op=searchJobsV3"

QUERY = """query searchJobsV3($data: JobSearchConditionInput!) {
  searchJobsV3(data: $data) {
    hasMore
    jobsInPage {
      id
      title
      status
      createdAt
      type
      workArrangementOption
      educationLevel
      isApplied
      shouldShowSalary
      minYearsOfExperience
      maxYearsOfExperience
      salaries { id salaryType salaryMode maxAmount minAmount CurrencyCode }
      company { id name brandName status isVIP industry { id name } }
      location { id name formattedName administrativeLevelName }
      city { id name }
      country { code name }
    }
  }
}"""

NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S
)


def draft_text(raw: str) -> str:
    """DraftJS JSON into plain text. One block per line, lists already carry their dash."""
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except ValueError:
        return plain(raw)
    lines: list[str] = []
    for block in data.get("blocks") or []:
        text = str(block.get("text") or "").strip()
        if not text:
            continue
        kind = str(block.get("type") or "")
        if kind.startswith("unordered-list-item"):
            text = "- " + text
        elif kind.startswith("ordered-list-item"):
            text = "1. " + text
        lines.append(text)
    return "\n".join(lines)


def _jt(amount: object) -> str:
    try:
        value = float(str(amount or 0)) / 1_000_000
    except (TypeError, ValueError):
        return ""
    return f"{value:g}".replace(".", ",")


def salary_text(salaries: object) -> str:
    """Glints returns salaries as a list of monthly ranges. Keep a readable range."""
    if isinstance(salaries, dict):
        salaries = [salaries]
    if not isinstance(salaries, list):
        return ""
    for item in salaries:
        if not isinstance(item, dict):
            continue
        if str(item.get("CurrencyCode") or "IDR").upper() != "IDR":
            continue
        low = item.get("minAmount")
        high = item.get("maxAmount")
        if not high:
            continue
        if str(item.get("salaryMode") or "MONTH").upper() == "YEAR":
            low = (float(str(low or 0)) / 12) if low else 0
            high = float(str(high)) / 12
        low_text = _jt(low)
        high_text = _jt(high)
        if low_text and high_text and low_text != high_text:
            return f"Rp {low_text}-{high_text} jt"
        if high_text:
            return f"Rp {high_text} jt"
    return ""


def parse_detail(html: str) -> dict:
    """Job detail page into the fields the scorer needs. Pure for fixture tests."""
    match = NEXT_DATA_RE.search(html or "")
    if not match:
        return {}
    try:
        payload = json.loads(match.group(1))
    except ValueError:
        return {}
    data = ((payload.get("props") or {}).get("pageProps") or {}).get("initialData", {}).get(
        "data"
    ) or {}
    if not isinstance(data, dict) or not data:
        return {}
    company = data.get("company") or {}
    return {
        "description": draft_text(str(data.get("descriptionJsonString") or "")),
        "company": company.get("name") or company.get("brandName") or "",
        "title": data.get("title") or "",
        "location": (
            (data.get("location") or {}).get("formattedName")
            if isinstance(data.get("location"), dict)
            else ""
        )
        or "",
        "remote": bool(data.get("isRemote")),
        "employment": str(data.get("type") or "").replace("_", " ").title(),
        "posted_at": str(data.get("createdAt") or "")[:10],
        "closes_at": str(data.get("expiryDate") or data.get("endDate") or "")[:10],
        "salary": salary_text(data.get("salaries")),
    }


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


class Glints(Portal):
    name = "glints"
    label = "Glints"
    needs_login = True
    allows_auto = True
    mode_hint = "assisted"

    def search(self, ctx: Ctx, query: str, limit: int) -> list[Job]:
        jobs: list[Job] = []
        try:
            response = ctx.client.get(EXPLORE, params={"keyword": query, "country": "ID"})
            if response.status_code == 200:
                jobs = [self._to_job(item) for item in self._page_one(response.text)]
            else:
                # Cloudflare starts rejecting httpx after a few requests
                ctx.note(f"glints http {response.status_code}, fetching via browser")
        except Exception as exc:  # noqa: BLE001 - the network can drop
            ctx.note(f"glints http failed ({type(exc).__name__}), fetching via browser")

        seen = {job.external_id for job in jobs}
        page = 2 if jobs else 1
        while len(jobs) < limit and page <= 6:
            extra = self._graphql_page(ctx, query, page)
            if not extra:
                break
            fresh = [self._to_job(item) for item in extra if item.get("id") not in seen]
            if not fresh:
                break
            seen.update(job.external_id for job in fresh)
            jobs.extend(fresh)
            page += 1
        return jobs[:limit]

    @staticmethod
    def _page_one(html: str) -> list[dict]:
        match = NEXT_DATA_RE.search(html)
        if not match:
            return []
        data = json.loads(match.group(1))
        initial = (data.get("props") or {}).get("pageProps", {}).get("initialJobs") or {}
        return initial.get("jobsInPage") or []

    def _graphql_page(self, ctx: Ctx, query: str, page: int) -> list[dict]:
        chrome = self.ensure_chrome(ctx)
        tab = chrome.page()
        if "glints.com" not in (tab.url or ""):
            tab.goto(f"{EXPLORE}?keyword={query}&country=ID", wait_until="domcontentloaded")
            ctx.human.after_nav()
        script = """
        async ([path, payload]) => {
          const r = await fetch(path, {
            method: 'POST',
            headers: {'content-type': 'application/json', 'accept': 'application/json'},
            body: JSON.stringify(payload)
          });
          if (r.status !== 200) return {status: r.status, jobs: []};
          const d = await r.json();
          const node = (d.data || {}).searchJobsV3 || {};
          return {status: 200, jobs: node.jobsInPage || [], hasMore: node.hasMore};
        }
        """
        payload = {
            "operationName": "searchJobsV3",
            "variables": {
                "data": {
                    "SearchTerm": query,
                    "CountryCode": "ID",
                    "includeExternalJobs": True,
                    "pageSize": 30,
                    "page": page,
                }
            },
            "query": QUERY,
        }
        try:
            result = tab.evaluate(script, [GRAPHQL, payload])
        except Exception:  # noqa: BLE001 - tab may be closed or CSP changed
            return []
        ctx.human.pause(1.0, 2.2)
        return result.get("jobs") or []

    def _to_job(self, item: dict) -> Job:
        company = item.get("company") or {}
        location = item.get("location") or {}
        city = item.get("city") or {}
        arrangement = (item.get("workArrangementOption") or "").upper()
        salary = salary_text(item.get("salaries"))
        job_id = str(item.get("id") or "")
        title = item.get("title") or ""
        url = f"https://glints.com/id/opportunities/jobs/{slugify(title)}/{job_id}"
        skills = item.get("skills") or []
        return Job(
            portal=self.name,
            external_id=job_id,
            title=title,
            company=company.get("name") or company.get("brandName") or "",
            url=url,
            location=location.get("formattedName") or city.get("name") or "",
            remote=arrangement == "REMOTE",
            salary=salary,
            employment=(item.get("type") or "").replace("_", " ").title(),
            posted_at=(item.get("createdAt") or "")[:10],
            description=plain(
                " ".join(
                    [
                        title,
                        company.get("industry", {}).get("name") if company.get("industry") else "",
                        f"work arrangement: {arrangement}",
                    ]
                )
            ),
            skills=[s if isinstance(s, str) else s.get("name", "") for s in skills],
            raw={
                k: item.get(k)
                for k in ("id", "status", "minYearsOfExperience", "maxYearsOfExperience")
            },
        )

    def detail(self, ctx: Ctx, job: Job) -> Job | None:
        """The explore payload only carries a title; the detail page carries the text."""
        try:
            response = ctx.client.get(job.url, headers={"accept": "text/html"})
            if response.status_code != 200:
                return None
        except Exception:  # noqa: BLE001 - keep the search result as is
            return None
        data = parse_detail(response.text)
        if not data:
            return None
        if data.get("description"):
            job.description = data["description"][:12000]
        for key in ("company", "title", "location", "employment", "posted_at", "closes_at"):
            if data.get(key) and not getattr(job, key):
                setattr(job, key, data[key])
        if data.get("remote"):
            job.remote = True
        return job

    def looks_submitted(self, page) -> bool:
        try:
            text = page.inner_text("body", timeout=4000).lower()[:8000]
        except Exception:  # noqa: BLE001 - page navigated away
            return False
        markers = (
            "berhasil terkirim",
            "lamaran terkirim",
            "lamaran berhasil",
            "berhasil dikirim",
            "berhasil melamar",
            "lamaran anda sudah",
            "terima kasih telah melamar",
            "application submitted",
            "sudah melamar",
            "sudah dilamar",
        )
        return any(marker in text for marker in markers)

    MODAL = '[class*="ApplicationModalContainer"]'
    SKILL_ALIASES = {
        "react.js": "react",
        "reactjs": "react",
        "node.js": "node.js",
        "nodejs": "node.js",
        "next.js": "next.js",
        "nextjs": "next.js",
        "javascript": "javascript",
        "typescript": "typescript",
        "postgresql": "postgresql",
        "mysql": "mysql",
        "java": "java",
        "sql": "sql",
        "git": "git",
        "docker": "docker",
        "aws": "aws",
        "azure": "azure",
        "python": "python",
        "restful api": "rest api",
        "rest api": "rest api",
        "express": "express",
        "express.js": "express",
        "fastapi": "fastapi",
        "figma": "figma",
        "power bi": "power bi",
        "redis": "redis",
    }

    def _modal_text(self, page) -> str:
        try:
            box = page.locator(self.MODAL).first
            if box.count() and box.is_visible(timeout=500):
                return box.inner_text(timeout=2000) or ""
        except Exception:  # noqa: BLE001 - modal closed or rerendering
            pass
        return ""

    @staticmethod
    def _progress(text: str) -> tuple[int, int]:
        match = re.search(r"(?m)^\s*(\d+)\s*/\s*(\d+)\s*$", text or "")
        return (int(match.group(1)), int(match.group(2))) if match else (0, 0)

    def _close_modal(self, page) -> None:
        try:
            close = page.locator('[data-testid="modal-close-btn"]')
            if close.count() and close.first.is_visible():
                close.first.click(timeout=2000)
                time.sleep(0.5)
        except Exception:  # noqa: BLE001
            pass

    def _open_apply_modal(self, page, ctx: Ctx) -> bool:
        self._close_modal(page)
        if self._modal_text(page):
            return True
        buttons = page.locator("button")
        for index in range(min(buttons.count(), 80)):
            button = buttons.nth(index)
            try:
                if not button.is_visible():
                    continue
                label = " ".join((button.inner_text(timeout=800) or "").split())
                if label.upper() != "LAMAR":
                    continue
                box = button.bounding_box()
                if not box or box["y"] < -4 or box["y"] > 10000:
                    continue
                ctx.human.click(button)
                ctx.human.pause(1.4, 2.6)
                if self._modal_text(page):
                    return True
            except Exception:  # noqa: BLE001 - detached node or overlay
                continue
        return bool(self._modal_text(page))

    def _upload_resume(self, page, ctx: Ctx, job: Job) -> tuple[bool, dict]:
        desired = ensure_cv(job, ctx.cfg)
        existing = self._modal_text(page)
        filename = Path(desired).name if desired else ""
        if not desired:
            return True, {
                "field": "Resume",
                "value": "existing Glints resume (tailored CV unavailable)",
                "action": "skip",
                "page": 1,
                "source": "glints_profile",
            }
        if filename and filename in existing:
            return True, {
                "field": "Resume",
                "value": filename,
                "action": "keep",
                "page": 1,
                "source": "tailored_cv",
            }
        try:
            remove = page.locator(f'{self.MODAL} button:has-text("Hapus file")')
            if remove.count() and remove.first.is_visible():
                remove.first.evaluate("(el) => el.click()")
                ctx.human.pause(0.5, 1.1)
            file_input = page.locator(f'{self.MODAL} input[type="file"]').first
            file_input.set_input_files(desired)
            current = ""
            uploaded = False
            for attempt in range(40):
                ctx.human.pause(0.4, 0.8)
                current = self._modal_text(page)
                if filename not in current or attempt < 2:
                    continue
                action_button = page.locator(
                    f'{self.MODAL} button:has-text("Selanjutnya"), {self.MODAL} button:has-text("Kirim")'
                ).first
                if (
                    action_button.count()
                    and action_button.is_visible()
                    and action_button.is_enabled()
                ):
                    uploaded = True
                    break
            if not uploaded:
                return False, {
                    "field": "Resume",
                    "value": filename,
                    "action": "upload_failed",
                    "page": 1,
                    "source": "tailored_cv",
                }
            return True, {
                "field": "Resume",
                "value": filename,
                "action": "upload",
                "page": 1,
                "source": "tailored_cv",
            }
        except Exception as exc:  # noqa: BLE001
            return False, {
                "field": "Resume",
                "value": filename,
                "action": "upload_failed",
                "page": 1,
                "source": f"error: {type(exc).__name__}",
            }

    @staticmethod
    def _radio_label(page, name: str, value: str) -> str:
        try:
            item = page.locator(f'input[type="radio"][name="{name}"][value="{value}"]').first
            return (item.evaluate("(el) => (el.closest('label') || el).innerText") or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    def _choose_radio(self, page, ctx: Ctx, name: str, value: str) -> bool:
        try:
            item = page.locator(f'input[type="radio"][name="{name}"][value="{value}"]').first
            if not item.count():
                return False
            label = self._radio_label(page, name, value)
            try:
                item.check(force=True, timeout=2500)
            except Exception:  # noqa: BLE001 - custom input needs JS
                pass
            checked = False
            try:
                checked = item.is_checked(timeout=700)
            except Exception:  # noqa: BLE001
                checked = False
            if not checked:
                try:
                    item.evaluate("(el) => el.click()")
                    checked = item.is_checked(timeout=700)
                except Exception:  # noqa: BLE001
                    checked = False
            if not checked and label:
                try:
                    page.locator(f'label:has-text("{label}")').first.click(timeout=2000)
                    checked = item.is_checked(timeout=700)
                except Exception:  # noqa: BLE001
                    checked = False
            return bool(checked)
        except Exception:  # noqa: BLE001
            return False

    def _skill_level(self, name: str, profile) -> tuple[str, str, str]:
        low = " ".join((name or "").lower().split())
        skills = {" ".join(s.lower().split()) for s in profile.skills}
        if low in ("indonesia", "indonesian", "id"):
            return "NATIVE", "Mahir-Fasih", "profile.bahasa"
        if low in ("inggris", "english", "en"):
            return "PROFESSIONAL", "Profesional", "profile.answers"
        key = self.SKILL_ALIASES.get(low, low)
        if key in skills:
            return "INTERMEDIATE", "Menengah", "profile.skills"
        if any(token in low for token in ("full-stack", "fullstack", "frontend", "backend")):
            if any(
                role in " ".join(profile.roles).lower()
                for role in ("full stack", "web", "software")
            ):
                return "INTERMEDIATE", "Menengah", "profile.roles"
        if low in ("html", "css", "restful api", "api integration", "kerja tim"):
            return "INTERMEDIATE", "Menengah", "profile.skills"
        return "NO_EXPERIENCE", "Tidak Berpengalaman", "profile.skills"

    def _fill_skill_matrix(self, page, ctx: Ctx, answers: list[dict], page_no: int) -> None:
        groups = (
            page.evaluate(
                """() => [...document.querySelectorAll('[class*="ApplicationModalContainer"] [class*="QuestionContainer"]')]
              .map(q => {
                const p = q.querySelector('p');
                return {
                  name: p ? p.innerText.trim() : '',
                  inputs: [...q.querySelectorAll('input[type=radio]')].map(i => ({
                    name: i.name, value: i.value,
                    label: (i.closest('label') ? i.closest('label').innerText : '').trim()
                  }))
                };
              })"""
            )
            or []
        )
        for group in groups:
            name = str(group.get("name") or "")
            inputs = group.get("inputs") or []
            if not name or not inputs:
                continue
            value, _label, source = self._skill_level(name, ctx.cfg.profile)
            chosen = next((item for item in inputs if item.get("value") == value), None)
            if chosen is None:
                continue
            ok = self._choose_radio(page, ctx, str(chosen["name"]), str(chosen["value"]))
            answers.append(
                {
                    "field": name,
                    "value": str(chosen.get("label") or _label),
                    "value_raw": chosen["value"],
                    "action": "choose",
                    "page": page_no,
                    "source": source,
                    "ok": ok,
                }
            )

    def _fill_known_radio_page(
        self, page, ctx: Ctx, text: str, answers: list[dict], page_no: int
    ) -> bool:
        low = text.lower()
        if "berapa lama pengalaman" in low:
            years = float(ctx.cfg.profile.years or 0)
            if years < 1:
                value = "LESS_THAN_ONE_YEAR"
            elif years <= 3:
                value = "ONE_TO_THREE_YEARS"
            elif years <= 5:
                value = "THREE_TO_FIVE_YEARS"
            elif years <= 10:
                value = "FIVE_TO_TEN_YEARS"
            else:
                value = "GREATER_THAN_TEN_YEARS"
            label = self._radio_label(page, "WORK_EXPERIENCE_DURATION", value)
            ok = self._choose_radio(page, ctx, "WORK_EXPERIENCE_DURATION", value)
            question = " ".join(
                line.strip() for line in text.splitlines() if "pengalaman" in line.lower()
            )[:180]
            answers.append(
                {
                    "field": question or "Berapa lama pengalaman",
                    "value": label,
                    "value_raw": value,
                    "action": "choose",
                    "page": page_no,
                    "source": "profile.years",
                    "ok": ok,
                }
            )
            return True
        if "tinggal di" in low:
            match = re.search(r"tinggal di\s+(.+?)(?:\s+pada saat ini|\?|$)", text, re.I)
            target = (match.group(1).strip().splitlines()[0] if match else "").strip()
            city = (ctx.cfg.profile.city or "").lower().strip()
            target_low = target.lower()
            live_there = bool(city) and (city in target_low or target_low in city)
            value = "YES" if live_there else "NO"
            label = self._radio_label(page, "LOCATION_SUITABILITY", value)
            ok = self._choose_radio(page, ctx, "LOCATION_SUITABILITY", value)
            answers.append(
                {
                    "field": f"Apakah kamu tinggal di {target} pada saat ini?",
                    "value": label,
                    "value_raw": value,
                    "action": "choose",
                    "page": page_no,
                    "source": "profile.city",
                    "ok": ok,
                }
            )
            return True
        if "kapan kamu dapat mulai" in low:
            availability = (ctx.cfg.profile.availability or "").lower()
            if "segera" in availability or "immediate" in availability or availability == "0":
                value = "IMMEDIATELY"
            elif "2 minggu" in availability or "2 week" in availability:
                value = "TWO_WEEKS"
            elif "2 bulan" in availability or "2 month" in availability:
                value = "TWO_MONTHS"
            else:
                value = "ONE_MONTH"
            label = self._radio_label(page, "NOTICE_PERIOD", value)
            ok = self._choose_radio(page, ctx, "NOTICE_PERIOD", value)
            answers.append(
                {
                    "field": "Kapan kamu dapat mulai bekerja?",
                    "value": label,
                    "value_raw": value,
                    "action": "choose",
                    "page": page_no,
                    "source": "profile.availability",
                    "ok": ok,
                }
            )
            return True
        return False

    def _fill_generic_page(
        self, page, ctx: Ctx, text: str, answers: list[dict], page_no: int
    ) -> None:
        fields = (
            page.evaluate(
                """() => [...document.querySelectorAll('[class*="ApplicationModalContainer"] input:not([type=file]), textarea, select')]
              .filter(e => e.getClientRects().length || e.type === 'radio')
              .map(e => ({
                tag: e.tagName, type: e.type || '', name: e.name || '',
                label: (e.labels && e.labels[0] ? e.labels[0].innerText : '').trim(),
                placeholder: e.placeholder || '', aria: e.getAttribute('aria-label') || '',
                required: !!e.required, value: String(e.value || ''), checked: e.checked
              }))"""
            )
            or []
        )
        radios: dict[str, list[dict]] = {}
        for item in fields:
            if item.get("type") == "radio":
                radios.setdefault(str(item.get("name") or ""), []).append(item)
        question = " ".join(
            line.strip()
            for line in text.splitlines()
            if line.strip()
            and not re.match(r"^\d+/\d+$", line.strip())
            and not line.strip().lower().startswith("lamar posisi")
        )
        for name, items in radios.items():
            if not name:
                continue
            options = [
                {
                    "label": str(item.get("label") or ""),
                    "value": item.get("value") or "",
                }
                for item in items
            ]
            answer = resolve(question, ctx.cfg.profile, dict(ctx.store.answers()))
            value = ""
            source = "bank"
            if answer and answer.value:
                value = pick_option([opt["label"] for opt in options], answer.value)
                source = answer.source
            if not value:
                low = question.lower()
                labels = [opt["label"] for opt in options]
                wanted = None
                if any(word in low for word in ("bersedia", "willing", "siap", "bisa mulai")):
                    wanted = ["Ya", "Yes", "Bersedia"]
                elif any(
                    word in low for word in ("punya", "memiliki", "sertifikat", "dokumen", "pernah")
                ):
                    wanted = ["Tidak", "No", "Belum"]
                if wanted:
                    value = pick_option(labels, wanted[0]) or next(
                        (label for label in labels if label.lower() in [w.lower() for w in wanted]),
                        "",
                    )
                    source = "default"
            if not value and options:
                value = options[0]["label"]
                source = "first_option"
            chosen = next(
                (
                    opt
                    for opt in options
                    if opt["label"] == value
                    or canonical(opt["label"]) == canonical(value)
                    or canonical(str(opt["value"])) == canonical(value)
                ),
                None,
            )
            if not chosen:
                continue
            ok = self._choose_radio(page, ctx, name, str(chosen["value"]))
            answers.append(
                {
                    "field": question[:200],
                    "value": chosen["label"],
                    "value_raw": chosen["value"],
                    "action": "choose",
                    "page": page_no,
                    "source": source,
                    "ok": ok,
                }
            )
        for item in fields:
            if item.get("type") == "radio":
                continue
            tag = str(item.get("tag") or "").lower()
            label = (
                " ".join(
                    str(
                        item.get("aria") or item.get("placeholder") or item.get("label") or ""
                    ).split()
                ).strip()
                or question[:120]
            )
            if not label:
                continue
            answer = resolve(label, ctx.cfg.profile, dict(ctx.store.answers()))
            if not answer or not answer.value:
                continue
            value = answer.value
            try:
                if tag == "select":
                    locator = page.locator(f'{self.MODAL} select[name="{item.get("name")}"]').first
                    options = locator.locator("option").all_inner_texts()
                    picked = pick_option(options, value) or value
                    locator.select_option(label=picked)
                    recorded = picked
                else:
                    locator = page.locator(f'{self.MODAL} [name="{item.get("name")}"]').first
                    locator.fill(value)
                    recorded = value
                answers.append(
                    {
                        "field": label,
                        "value": recorded,
                        "action": "fill" if tag != "select" else "select",
                        "page": page_no,
                        "source": answer.source,
                        "ok": True,
                    }
                )
            except Exception:  # noqa: BLE001
                continue

    def _click_next(self, page, ctx: Ctx) -> bool:
        for text in ("Selanjutnya", "Lanjut", "Next"):
            buttons = page.locator(f'{self.MODAL} button:has-text("{text}")')
            for _attempt in range(10):
                for index in range(min(buttons.count(), 6)):
                    button = buttons.nth(index)
                    try:
                        if not button.is_visible():
                            continue
                        if (button.inner_text(timeout=800) or "").strip() != text:
                            continue
                        if not button.is_enabled():
                            continue
                        ctx.human.click(button)
                        ctx.human.pause(0.8, 1.6)
                        return True
                    except Exception:  # noqa: BLE001
                        continue
                page.wait_for_timeout(500)
        return False

    def route_application(
        self, ctx: Ctx, page, job: Job, mode: str, letter: str
    ) -> tuple[bool, Application | None]:
        if not self._open_apply_modal(page, ctx):
            return False, None
        text = self._modal_text(page)
        if "lamar posisi" not in text.lower():
            return False, None
        answers: list[dict] = []
        errors: list[str] = []
        pages = 0
        resume_ok = True
        for step in range(1, 16):
            text = self._modal_text(page)
            if not text:
                errors.append("modal closed unexpectedly")
                break
            current, total = self._progress(text)
            pages = max(pages, current or step)
            low = text.lower()
            if "resume" in low and not any(
                str(item.get("field") or "").lower() == "resume" for item in answers
            ):
                resume_ok, record = self._upload_resume(page, ctx, job)
                answers.append(record)
                if not resume_ok:
                    errors.append("tailored CV upload failed")
                    break
            elif "seberapa mahir" in low and "keahlian" in low:
                self._fill_skill_matrix(page, ctx, answers, current or step)
            elif "seberapa mahir" in low and "bahasa" in low:
                self._fill_skill_matrix(page, ctx, answers, current or step)
            elif not self._fill_known_radio_page(page, ctx, text, answers, current or step):
                self._fill_generic_page(page, ctx, text, answers, current or step)
            buttons = [
                " ".join((button.inner_text(timeout=600) or "").split())
                for button in page.locator(f"{self.MODAL} button").all()
                if button.is_visible()
            ]
            if "Kirim" in buttons:
                if mode != "auto":
                    shot = self.screenshot(page, job)
                    return True, Application(
                        job_id=job.id,
                        portal=self.name,
                        mode=mode,
                        status="ready",
                        letter=letter,
                        note=f"glints modal ready | pages {pages} | filled {len(answers)}",
                        screenshot=str(shot),
                        evidence={
                            "answers": answers,
                            "pages": pages,
                            "resume": next(
                                (a.get("value") for a in answers if a.get("field") == "Resume"),
                                "",
                            ),
                            "url": job.url,
                            "errors": errors,
                        },
                    )
                send = page.locator(f'{self.MODAL} button:has-text("Kirim")').first
                ctx.human.click(send)
                ctx.human.pause(0.8, 1.6)
                deadline = time.monotonic() + 15
                submitted = False
                while time.monotonic() < deadline:
                    if self.looks_submitted(page):
                        submitted = True
                        break
                    page.wait_for_timeout(500)
                if not submitted:
                    try:
                        post_text = page.inner_text("body", timeout=2000).lower()
                        if any(
                            marker in post_text
                            for marker in ("terkirim", "berhasil", "sukses", "terima kasih")
                        ):
                            submitted = True
                    except Exception:  # noqa: BLE001
                        pass
                shot = self.screenshot(page, job)
                status = "submitted" if submitted else "failed"
                note = (
                    f"glints modal | pages {pages} | filled {len(answers)} | "
                    f"{'submitted' if submitted else 'submit not confirmed'}"
                )
                if errors:
                    note += " | " + "; ".join(errors[:2])
                return True, Application(
                    job_id=job.id,
                    portal=self.name,
                    mode=mode,
                    status=status,
                    letter=letter,
                    note=note[:500],
                    submitted_at=now() if submitted else "",
                    screenshot=str(shot),
                    evidence={
                        "answers": answers,
                        "pages": pages,
                        "resume": next(
                            (a.get("value") for a in answers if a.get("field") == "Resume"),
                            "",
                        ),
                        "url": job.url,
                        "errors": errors,
                    },
                )
            if not self._click_next(page, ctx):
                errors.append("next button missing or disabled")
                break
            after = self._modal_text(page)
            if after == text:
                ctx.human.pause(0.8, 1.4)
                after = self._modal_text(page)
            if after == text:
                errors.append("page did not advance")
                break
        shot = self.screenshot(page, job)
        return True, Application(
            job_id=job.id,
            portal=self.name,
            mode=mode,
            status="failed",
            letter=letter,
            note=("glints modal failed | " + "; ".join(errors[:3]))[:500],
            screenshot=str(shot),
            evidence={
                "answers": answers,
                "pages": pages,
                "url": job.url,
                "errors": errors,
            },
        )

    def apply(self, ctx: Ctx, job: Job, mode: str, letter: str) -> Application:
        mode = self.resolve_mode(mode)
        return self.browser_apply(ctx, job, mode, letter)
