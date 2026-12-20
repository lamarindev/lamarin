"""Local web panel, served from 127.0.0.1 only.

The page is one HTML file with its styles and script inline, so there is no build step and
nothing is fetched from the internet. It reads the same SQLite file the CLI writes.

Design notes, so the next person does not have to guess:
- Palette and type follow the TUI (#0d1117 ground, #111823 surface, #7dd3fc accent) because
  the panel is a second window on the same tool, used at night, and the terminal is the
  product. Dark is the product's own colour, not a trend.
- One accent, spent on the score bar and the chat button. Status colours exist only inside
  pills and the closing-date badge, where they carry meaning.
- Numbers are monospace because the source is a CLI table and columns have to line up.
- Illustrations are drawn from the product's own vocabulary: letters, forms, a cursor.
"""

from __future__ import annotations

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import load
from .llm import LLM, LLMError
from .models import Application, Job

FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
FONTS = {
    "poppins-400.woff2": "font/woff2",
    "poppins-500.woff2": "font/woff2",
    "poppins-600.woff2": "font/woff2",
    "OFL.txt": "text/plain; charset=utf-8",
}

GREETING = (
    "Tanya apa saja soal data di halaman ini: sisa kuota, kenapa skor sebuah lowongan "
    "rendah, atau apa yang belum dijawab di formulir."
)

UI = {
    "en": {
        "html_lang": "en",
        "panel": "local panel",
        "jobs": "jobs",
        "applications": "applications",
        "sent": "sent",
        "gaps": "form gaps",
        "saved_jobs": "Saved jobs",
        "sorted": "sorted by score, highest first",
        "score": "score",
        "match": "match",
        "role": "role",
        "board": "board",
        "city": "city",
        "closes": "closes",
        "status": "status",
        "job": "job",
        "note": "note",
        "when": "when",
        "empty_jobs_title": "No saved jobs yet",
        "empty_jobs_body": 'Run <code>lamarin search "backend"</code> and this page fills itself.',
        "copy_cmd": "Copy command",
        "empty_apps": "No applications yet. The TUI records one when you press <code>a</code>.",
        "ask": "Ask",
        "ask_lamarin": "Ask lamarin",
        "close_chat": "Close the ask panel",
        "greeting": "Ask anything about this page: quota left, why a job scored low, or what is still unanswered on a form.",
        "question": "Question",
        "placeholder": "e.g. how much quota is left today?",
        "send": "Send",
        "you": "you",
        "reading": "reading the database...",
        "server_down": "Local server did not answer ($ERR). Check the terminal running lamarin serve.",
        "copied": "Copied",
        "answer_model": "answered by {model} from local data",
        "answer_local": "answered from the local database",
        "quota_hint": "Add a language toggle with <code>lamarin config set ui.language id</code> or the link above.",
    },
    "id": {
        "html_lang": "id",
        "panel": "panel lokal",
        "jobs": "lowongan",
        "applications": "lamaran",
        "sent": "terkirim",
        "gaps": "lubang form",
        "saved_jobs": "Lowongan tersimpan",
        "sorted": "diurutkan dari skor tertinggi",
        "score": "skor",
        "match": "kecocokan",
        "role": "posisi",
        "board": "board",
        "city": "kota",
        "closes": "tutup",
        "status": "status",
        "job": "lowongan",
        "note": "catatan",
        "when": "waktu",
        "empty_jobs_title": "Belum ada lowongan tersimpan",
        "empty_jobs_body": 'Jalankan <code>lamarin search "backend"</code>, lalu halaman ini ikut terisi sendiri.',
        "copy_cmd": "Salin perintah",
        "empty_apps": "Belum ada lamaran yang tercatat. TUI mencatat otomatis saat kamu memakai <code>a</code>.",
        "ask": "Tanya",
        "ask_lamarin": "Tanya lamarin",
        "close_chat": "Tutup panel tanya",
        "greeting": GREETING,
        "question": "Pertanyaan",
        "placeholder": "misal: sisa kuota hari ini?",
        "send": "Kirim",
        "you": "kamu",
        "reading": "membaca database...",
        "server_down": "Server lokal tidak menjawab ($ERR). Cek terminal tempat lamarin serve berjalan.",
        "copied": "Tersalin",
        "answer_model": "dijawab {model} dari data lokal",
        "answer_local": "dijawab dari database lokal",
        "quota_hint": "",
    },
}


def _esc(text: object) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def envelope_svg(size: int = 96) -> str:
    """The product's own mark: a letter and a cursor. No mascot, no orb."""
    return f"""<svg width="{size}" height="{size}" viewBox="0 0 96 96" fill="none"
  role="img" aria-label="amplop dan kursor">
  <rect x="14" y="26" width="56" height="40" rx="4" stroke="#7dd3fc" stroke-width="2.5"/>
  <path d="M14 30l28 20 28-20" stroke="#7dd3fc" stroke-width="2.5" stroke-linecap="round"/>
  <path d="M62 56h14M62 64h9" stroke="#8b98a5" stroke-width="2.5" stroke-linecap="round"/>
  <rect x="74" y="60" width="3" height="12" fill="#7dd3fc"/>
</svg>"""


def stack_svg(width: int = 220) -> str:
    """Empty state: letters waiting to be sent, plus the line that starts it."""
    return f"""<svg width="{width}" height="120" viewBox="0 0 220 120" fill="none"
  role="img" aria-label="tumpukan surat menunggu dikirim">
  <rect x="30" y="38" width="72" height="48" rx="4" stroke="#26313d" stroke-width="2"/>
  <rect x="48" y="26" width="72" height="48" rx="4" stroke="#3a4a5c" stroke-width="2"/>
  <rect x="66" y="14" width="72" height="48" rx="4" stroke="#7dd3fc" stroke-width="2"/>
  <path d="M66 18l36 24 36-24" stroke="#7dd3fc" stroke-width="2" stroke-linecap="round"/>
  <path d="M152 92h48" stroke="#26313d" stroke-width="2.5" stroke-linecap="round"/>
  <rect x="198" y="86" width="3" height="12" fill="#7dd3fc"/>
</svg>"""


def _state(stats: dict[str, int], jobs: list[Job], apps: list[tuple[Application, Job]]) -> dict:
    """Everything the page needs, already shaped for the DOM."""
    return {
        "stats": {
            "jobs": stats.get("jobs", 0),
            "applications": stats.get("applications", 0),
            "submitted": stats.get("submitted", 0),
            "unanswered": stats.get("unanswered", 0),
        },
        "jobs": [
            {
                "id": job.id,
                "score": job.score,
                "title": job.title,
                "company": job.company,
                "portal": job.portal,
                "location": job.location,
                "closes": job.closes_at,
                "closed": job.closed(),
                "url": job.url,
            }
            for job in jobs
        ],
        "applications": [
            {
                "status": app.status,
                "note": app.note,
                "when": app.created_at,
                "title": job.title if job else app.job_id,
                "company": job.company if job else "",
            }
            for app, job in apps
        ],
    }


def page_html(
    stats: dict[str, int] | None = None,
    jobs: list[Job] | None = None,
    apps: list[tuple[Application, Job]] | None = None,
    port: int = 0,
    model: str = "",
    lang: str = "en",
) -> str:
    """The whole dashboard, self-contained."""
    state = _state(stats or {}, jobs or [], apps or [])
    payload = json.dumps(state, ensure_ascii=False)
    live = bool(port)
    lang = lang if lang in UI else "en"
    t = UI[lang]
    other = "id" if lang == "en" else "en"
    source_note = t["answer_model"].format(model=model) if model else t["answer_local"]

    jobs_rows = []
    for job in state["jobs"][:200]:
        closes = ""
        if job["closes"]:
            chip = "late" if job["closed"] else "soon"
            closes = f'<span class="chip {chip}">{_esc(job["closes"])}</span>'
        jobs_rows.append(
            f"""<tr data-id="{_esc(job["id"])}">
  <td class="num">{job["score"]}</td>
  <td class="bar-cell"><span class="bar"><i style="width:{max(2, min(100, job["score"]))}%"></i></span></td>
  <td><a class="job-title" href="{_esc(job["url"])}" target="_blank"
        rel="noopener noreferrer">{_esc(job["title"])}</a>
      <div class="sub">{_esc(job["company"])}</div></td>
  <td class="board mono dim">{_esc(job["portal"])}</td>
  <td class="city dim">{_esc(job["location"])}</td>
  <td class="closes">{closes}</td>
</tr>"""
        )

    app_rows = []
    for app in state["applications"][:40]:
        app_rows.append(
            f"""<tr>
  <td><span class="pill {_esc(app["status"])}">{_esc(app["status"])}</span></td>
  <td>{_esc(app["title"])}<div class="sub">{_esc(app["company"])}</div></td>
  <td class="dim">{_esc(app["note"])}</td>
  <td class="mono dim">{_esc(app["when"])}</td>
</tr>"""
        )

    jobs_table = (
        "".join(jobs_rows)
        if jobs_rows
        else f"""<tr class="empty-row"><td colspan="6">
  <div class="empty">{stack_svg()}
    <h2>{t["empty_jobs_title"]}</h2>
    <p>{t["empty_jobs_body"]}</p>
    <button class="btn" data-copy='lamarin search "backend"'>{t["copy_cmd"]}</button>
  </div></td></tr>"""
    )
    apps_table = (
        "".join(app_rows)
        if app_rows
        else f"""<tr class="empty-row"><td colspan="4">
  <p class="dim">{t["empty_apps"]}</p>
</td></tr>"""
    )

    return f"""<!doctype html>
<html lang="{t["html_lang"]}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>lamarin</title>
<style>
@font-face {{ font-family: "Poppins"; font-style: normal; font-weight: 400;
  font-display: swap; src: url("/fonts/poppins-400.woff2") format("woff2"); }}
@font-face {{ font-family: "Poppins"; font-style: normal; font-weight: 500;
  font-display: swap; src: url("/fonts/poppins-500.woff2") format("woff2"); }}
@font-face {{ font-family: "Poppins"; font-style: normal; font-weight: 600;
  font-display: swap; src: url("/fonts/poppins-600.woff2") format("woff2"); }}
:root {{
  --ground: #0d1117; --surface: #111823; --edge: #26313d; --line: #1b2531;
  --text: #d6dde6; --dim: #8b98a5; --accent: #7dd3fc;
  --ok: #34d399; --warn: #fbbf24; --bad: #f87171;
  --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
  --sans: "Poppins", ui-sans-serif, system-ui, "Segoe UI", Roboto, Arial, sans-serif;
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; background: var(--ground); color: var(--text); }}
body {{ font: 15px/1.55 var(--sans); padding: 28px 24px 132px; }}
a {{ color: var(--accent); }}
code, .mono, .num {{ font-family: var(--mono); }}
.wrap {{ max-width: 1040px; margin: 0 auto; }}
header.top {{ display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap;
  padding-bottom: 18px; border-bottom: 1px solid var(--line); }}
header.top .mark {{ display: flex; align-items: center; gap: 10px; }}
header.top h1 {{ font-size: 20px; margin: 0; letter-spacing: -0.01em; }}
header.top .ver {{ font-family: var(--mono); font-size: 12px; color: var(--dim); }}
header.top .counts {{ margin-left: auto; display: flex; gap: 18px; font-family: var(--mono);
  font-size: 13px; color: var(--dim); }}
header.top .counts b {{ color: var(--text); font-weight: 600; }}

h2.section {{ font-size: 13px; font-weight: 600; letter-spacing: 0.02em; text-transform: none;
  color: var(--dim); margin: 34px 0 10px; }}
h2.section .hint {{ font-weight: 400; text-transform: none; letter-spacing: 0; }}
table {{ width: 100%; border-collapse: collapse; }}
th {{ text-align: left; font-size: 12px; font-weight: 600; color: var(--dim);
  padding: 0 10px 8px; border-bottom: 1px solid var(--edge); }}
th.board, td.board {{ width: 92px; }}
th.city, td.city {{ width: 108px; }}
th.closes, td.closes {{ width: 118px; }}
td {{ padding: 11px 10px; border-bottom: 1px solid var(--line); vertical-align: middle; }}
tr:last-child td {{ border-bottom: 0; }}
.num {{ width: 44px; text-align: right; color: var(--text); }}
.bar-cell {{ width: 92px; }}
.bar {{ display: block; height: 4px; background: #1b2531; border-radius: 2px; overflow: hidden; }}
.bar i {{ display: block; height: 100%; background: var(--accent); }}
.job-title {{ color: var(--text); text-decoration: none; }}
.job-title:hover, .job-title:focus {{ color: var(--accent); text-decoration: underline; }}
.sub {{ color: var(--dim); font-size: 13px; }}
.dim {{ color: var(--dim); }}
.chip {{ font-family: var(--mono); font-size: 11px; padding: 2px 7px; border: 1px solid var(--edge);
  border-radius: 4px; color: var(--dim); }}
.chip.soon {{ color: var(--warn); border-color: #4a3c1c; }}
.chip.late {{ color: var(--bad); border-color: #4a2626; }}
.pill {{ font-family: var(--mono); font-size: 11px; padding: 2px 8px; border-radius: 4px;
  border: 1px solid var(--edge); color: var(--dim); white-space: nowrap; }}
.pill.submitted, .pill.ready {{ color: var(--ok); border-color: #1f4a3a; }}
.pill.manual {{ color: var(--accent); border-color: #1f3f4a; }}
.pill.failed, .pill.closed {{ color: var(--bad); border-color: #4a2626; }}
.pill.skipped, .pill.draft {{ color: var(--warn); border-color: #4a3c1c; }}

.empty {{ display: grid; justify-items: start; gap: 10px; padding: 26px 4px 10px; }}
.empty h2 {{ font-size: 16px; margin: 0; }}
.empty p {{ margin: 0; color: var(--dim); max-width: 46ch; }}
.btn {{ font: inherit; font-size: 13px; color: var(--text); background: var(--surface);
  border: 1px solid var(--edge); border-radius: 5px; padding: 7px 12px; cursor: pointer; }}
.btn:hover {{ border-color: var(--accent); }}
.btn:focus-visible, a:focus-visible, button:focus-visible, input:focus-visible,
textarea:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}

/* chat */
.chat-launch {{ position: fixed; right: 22px; bottom: 22px; z-index: 20;
  display: inline-flex; align-items: center; gap: 9px; padding: 10px 15px 10px 12px;
  background: var(--surface); color: var(--text); border: 1px solid var(--edge);
  border-radius: 7px; font: inherit; font-size: 14px; cursor: pointer; }}
.chat-launch:hover {{ border-color: var(--accent); }}
.chat-launch svg {{ display: block; }}
.chat {{ position: fixed; right: 22px; bottom: 22px; z-index: 21; width: 352px;
  max-height: min(72vh, 560px); display: none; flex-direction: column;
  background: var(--surface); border: 1px solid var(--edge); border-radius: 8px;
  box-shadow: 0 18px 40px rgba(0,0,0,.45); overflow: hidden; }}
.chat[data-open="true"] {{ display: flex; }}
.chat header {{ display: flex; align-items: center; gap: 9px; padding: 11px 12px;
  border-bottom: 1px solid var(--edge); }}
.chat header strong {{ font-size: 13px; font-weight: 600; }}
.chat header .note {{ font-size: 11px; color: var(--dim); }}
.chat header button {{ margin-left: auto; background: transparent; border: 1px solid transparent;
  color: var(--dim); border-radius: 4px; padding: 2px 7px; font-size: 16px; line-height: 1.2;
  cursor: pointer; }}
.chat header button:hover {{ color: var(--text); border-color: var(--edge); }}
.log {{ padding: 12px; display: flex; flex-direction: column; gap: 10px; overflow-y: auto;
  min-height: 120px; }}
.msg {{ max-width: 88%; padding: 8px 10px; border-radius: 6px; font-size: 13.5px;
  white-space: pre-wrap; word-break: break-word; }}
.msg.bot {{ background: #0d141d; border: 1px solid var(--line); align-self: flex-start; }}
.msg.me {{ background: #16222f; border: 1px solid #1f3243; align-self: flex-end; }}
.msg .who {{ display: block; font-size: 10.5px; color: var(--dim); margin-bottom: 3px;
  font-family: var(--mono); }}
.msg.typing {{ color: var(--dim); font-style: normal; }}
.msg.error {{ border-color: #4a2626; color: #fca5a5; }}
.chat form {{ display: flex; gap: 8px; padding: 10px 12px; border-top: 1px solid var(--edge); }}
.chat textarea {{ flex: 1; resize: none; min-height: 38px; max-height: 96px;
  background: #0d141d; color: var(--text); border: 1px solid var(--edge);
  border-radius: 5px; padding: 8px 9px; font: inherit; font-size: 13.5px; }}
.chat form button {{ background: var(--surface); color: var(--text); border: 1px solid var(--edge);
  border-radius: 5px; padding: 0 13px; font: inherit; font-size: 13px; cursor: pointer; }}
.chat form button:hover {{ border-color: var(--accent); }}
.sr {{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }}

@media (max-width: 900px) {{
  .chat-launch span {{ display: none; }}
  .chat-launch {{ padding: 12px; border-radius: 8px; }}
  th.city, td.city {{ display: none; }}
}}
@media (max-width: 720px) {{
  body {{ padding: 18px 14px 120px; }}
  header.top .counts {{ margin-left: 0; width: 100%; gap: 14px; }}
  thead {{ display: none; }}
  table, tbody, tr, td {{ display: block; width: 100%; }}
  tr {{ padding: 10px 0; border-bottom: 1px solid var(--line); }}
  td {{ border: 0; padding: 2px 0; }}
  td.bar-cell, td.num {{ display: inline-block; width: auto; margin-right: 8px; }}
  td.bar-cell {{ width: 70px; }}
  .chat, .chat[data-open="true"] {{ right: 0; left: 0; bottom: 0; width: 100%;
    max-height: 82vh; border-radius: 10px 10px 0 0; }}
  .chat-launch {{ right: 14px; bottom: 14px; }}
}}
@media (prefers-reduced-motion: no-preference) {{
  .chat[data-open="true"] {{ animation: rise .16s ease-out; }}
  @keyframes rise {{ from {{ transform: translateY(8px); opacity: 0; }} to {{ transform: none; opacity: 1; }} }}
}}
</style>
</head>
<body data-live="{str(live).lower()}">
<div class="wrap">
  <header class="top">
    <div class="mark">{envelope_svg(28)}</div>
    <h1>lamarin</h1>
    <span class="ver" id="ver">{t["panel"]}</span>
    <a class="ver" href="?lang={other}" aria-label="switch language">{other.upper()}</a>
    <div class="counts" aria-live="polite">
      <span>{t["jobs"]} <b id="c-jobs">{state["stats"]["jobs"]}</b></span>
      <span>{t["applications"]} <b id="c-apps">{state["stats"]["applications"]}</b></span>
      <span>{t["sent"]} <b id="c-sent">{state["stats"]["submitted"]}</b></span>
      <span>{t["gaps"]} <b id="c-gaps">{state["stats"]["unanswered"]}</b></span>
    </div>
  </header>

  <h2 class="section">{t["saved_jobs"]} <span class="hint">{t["sorted"]}</span></h2>
  <table>
    <thead><tr>
      <th scope="col">{t["score"]}</th><th scope="col">{t["match"]}</th><th scope="col">{t["role"]}</th>
      <th scope="col" class="board">{t["board"]}</th><th scope="col" class="city">{t["city"]}</th>
      <th scope="col" class="closes">{t["closes"]}</th>
    </tr></thead>
    <tbody id="jobs-body">{jobs_table}</tbody>
  </table>

  <h2 class="section">{t["applications"]}</h2>
  <table>
    <thead><tr>
      <th scope="col">{t["status"]}</th><th scope="col">{t["job"]}</th>
      <th scope="col">{t["note"]}</th><th scope="col">{t["when"]}</th>
    </tr></thead>
    <tbody id="apps-body">{apps_table}</tbody>
  </table>
</div>

<button class="chat-launch" id="chat-launch" aria-expanded="false" aria-controls="chat"
        aria-label="{t["ask_lamarin"]}" title="{t["ask_lamarin"]}">
  {envelope_svg(18)} <span>{t["ask"]}</span>
</button>

<section class="chat" id="chat" data-open="false" role="dialog" aria-modal="false"
         aria-labelledby="chat-title">
  <header>
    <strong id="chat-title">{t["ask_lamarin"]}</strong>
    <span class="note">{source_note}</span>
    <button type="button" id="chat-close" aria-label="{t["close_chat"]}">x</button>
  </header>
  <div class="log" id="chat-log" role="log" aria-live="polite">
    <div class="msg bot"><span class="who">lamarin</span>{t["greeting"]}</div>
  </div>
  <form id="chat-form" autocomplete="off">
    <label class="sr" for="chat-input">{t["question"]}</label>
    <textarea id="chat-input" rows="1" placeholder="{t["placeholder"]}"
      enterkeyhint="send"></textarea>
    <button type="submit">{t["send"]}</button>
  </form>
</section>

<script>
const STATE = {payload};
const LANG = {json.dumps(lang)};
const LABELS = {{
  you: {json.dumps(t["you"])},
  reading: {json.dumps(t["reading"])},
  serverDown: {json.dumps(t["server_down"])},
  copied: {json.dumps(t["copied"])}
}};
const chat = document.getElementById("chat");
const launch = document.getElementById("chat-launch");
const log = document.getElementById("chat-log");
const form = document.getElementById("chat-form");
const input = document.getElementById("chat-input");
const closeBtn = document.getElementById("chat-close");

function openChat() {{
  chat.dataset.open = "true";
  launch.setAttribute("aria-expanded", "true");
  input.focus();
}}
function closeChat() {{
  chat.dataset.open = "false";
  launch.setAttribute("aria-expanded", "false");
  launch.focus();
}}
launch.addEventListener("click", () => {{
  chat.dataset.open === "true" ? closeChat() : openChat();
}});
closeBtn.addEventListener("click", closeChat);
document.addEventListener("keydown", (e) => {{
  if (e.key === "Escape" && chat.dataset.open === "true") closeChat();
}});

function bubble(text, who, extra) {{
  const div = document.createElement("div");
  div.className = "msg " + who + (extra ? " " + extra : "");
  const label = document.createElement("span");
  label.className = "who";
  label.textContent = who === "me" ? LABELS.you : "lamarin";
  div.appendChild(label);
  div.appendChild(document.createTextNode(text));
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
}}

async function ask(question) {{
  bubble(question, "me");
  const thinking = bubble(LABELS.reading, "bot", "typing");
  try {{
    const res = await fetch("/api/chat", {{
      method: "POST",
      headers: {{ "content-type": "application/json" }},
      body: JSON.stringify({{ question, lang: LANG }})
    }});
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    thinking.remove();
    bubble(data.reply, "bot");
  }} catch (err) {{
    thinking.remove();
    bubble(LABELS.serverDown.replace("$ERR", err.message), "bot", "error");
  }}
}}

form.addEventListener("submit", (e) => {{
  e.preventDefault();
  const value = input.value.trim();
  if (!value) return;
  input.value = "";
  ask(value);
}});
input.addEventListener("keydown", (e) => {{
  if (e.key === "Enter" && !e.shiftKey) {{
    e.preventDefault();
    form.requestSubmit();
  }}
}});

document.querySelectorAll("[data-copy]").forEach((btn) => {{
  btn.addEventListener("click", async () => {{
    const text = btn.getAttribute("data-copy");
    try {{
      await navigator.clipboard.writeText(text);
      btn.textContent = LABELS.copied;
    }} catch (err) {{
      btn.textContent = text;
    }}
  }});
}});

async function refresh() {{
  if (!document.body.dataset.live || document.body.dataset.live !== "true") return;
  try {{
    const res = await fetch("/api/state");
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("c-jobs").textContent = data.stats.jobs;
    document.getElementById("c-apps").textContent = data.stats.applications;
    document.getElementById("c-sent").textContent = data.stats.submitted;
    document.getElementById("c-gaps").textContent = data.stats.unanswered;
  }} catch (err) {{ /* server berhenti, halaman tetap terbaca */ }}
}}
setInterval(refresh, 5000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    """Only the routes below exist. Nothing is read from disk by path."""

    server_version = "lamarin"
    state: dict = {}

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - signature
        store = getattr(self.server, "log", None)
        if isinstance(store, list):
            store.append(format % args)

    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", cache)
        self.send_header("x-content-type-options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json")

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        path, _, query = self.path.partition("?")
        lang = self.state.get("lang", "en")
        for part in query.split("&"):
            if part.startswith("lang="):
                lang = part.split("=", 1)[1] or lang
        if path in ("/", "/index.html"):
            page = page_html(
                self.state["stats"],
                self.state["jobs"],
                self.state["apps"],
                port=self.state["port"],
                model=self.state.get("model", ""),
                lang=lang,
            )
            self._send(200, page.encode(), "text/html; charset=utf-8")
            return
        if path == "/api/state":
            self._json(200, _state(self.state["stats"], self.state["jobs"], self.state["apps"]))
            return
        if path.startswith("/fonts/"):
            name = path.rsplit("/", 1)[-1]
            if name in FONTS:
                berkas = FONT_DIR / name
                if berkas.is_file():
                    self._send(
                        200,
                        berkas.read_bytes(),
                        FONTS[name],
                        cache="public, max-age=31536000, immutable",
                    )
                    return
            self._json(404, {"error": "font not found"})
            return
        if path in ("/favicon.ico", "/health"):
            self._send(204, b"", "text/plain")
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        if self.path.split("?")[0] != "/api/chat":
            self._json(404, {"error": "not found"})
            return
        length = int(self.headers.get("content-length") or 0)
        if length > 8000:
            self._json(413, {"error": "too large"})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            question = str(body.get("question") or "").strip()
            lang = str(body.get("lang") or self.state.get("lang", "en"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "bad json"})
            return
        reply = answer(
            question,
            self.state["stats"],
            self.state["jobs"],
            self.state["apps"],
            llm=self.state.get("llm"),
            lang=lang,
        )
        self._json(
            200, {"reply": reply, "source": "model" if self.state.get("llm") else "database"}
        )


PANEL_SYSTEM = (
    "You answer questions about the user's saved job data. Use only the FACTS block. "
    "Answer in {language}, one to three short sentences, direct, no bullet list, no em dash. "
    "If the facts do not contain the answer, say what is missing and which lamarin command "
    "shows it. Never invent numbers, companies, dates, or statuses."
)


def facts_block(
    stats: dict[str, int],
    jobs: list[Job],
    apps: list[tuple[Application, Job]],
) -> str:
    lines = [
        f"jobs saved: {stats.get('jobs', 0)}",
        f"applications: {stats.get('applications', 0)}",
        f"submitted: {stats.get('submitted', 0)}",
        f"form gaps: {stats.get('unanswered', 0)}",
        "",
        "JOBS",
    ]
    for job in jobs[:12]:
        lines.append(
            f"- score {job.score} | {job.title} | {job.company} | {job.portal}"
            f" | closes {job.closes_at or 'unknown'}"
        )
    lines += ["", "APPLICATIONS"]
    for app, job in apps[:8]:
        lines.append(
            f"- {app.status} | {job.title if job else app.job_id}"
            f" | {job.company if job else ''} | {app.note[:60]}"
        )
    return "\n".join(lines)


def model_answer(
    question: str,
    stats: dict[str, int],
    jobs: list[Job],
    apps: list[tuple[Application, Job]],
    llm: LLM,
    lang: str = "en",
) -> str:
    prompt = f"FACTS\n{facts_block(stats, jobs, apps)}\n\nQUESTION: {question}"
    system = PANEL_SYSTEM.format(language="English" if lang == "en" else "Indonesian")
    try:
        reply = llm.complete(system, prompt, timeout=30, temperature=0.2)
    except LLMError:
        return ""
    clean = " ".join((reply or "").split())
    return clean[:2000]


REPLIES = {
    "en": {
        "empty": 'Type the question first. Example: "quota left today".',
        "quota": "The daily cap comes from config; {sent} submitted so far. Exact numbers are in the top bar of this page.",
        "score_none": "No saved jobs yet, so there is no score to discuss.",
        "score": 'Highest {best_score} for {best_title} at {best_company}. Lowest {worst_score} for {worst_title}. Each reason is stored in the notes column; run `lamarin list -q "{word}"`.',
        "closed_none": "No saved job is past its closing date.",
        "closed": "{count} jobs are past their closing date, for example {title}.",
        "gaps_none": "No form question is left open. Everything seen so far is answered.",
        "gaps": '{gaps} form questions are still unanswered. List them: `lamarin answer list --unanswered`, then fill one with `lamarin answer set "question" "answer"`.',
        "apps_none": "No applications recorded yet.",
        "apps": "Applications on record: {summary}.",
        "commands": 'Most used: `lamarin search "backend"` to search, `lamarin list` to view, `lamarin` for the TUI, `lamarin track --set <id> --to interview` to record a stage.',
        "unknown": "I only read the local database and no language model is bound, so I cannot answer that yet. I can answer: quota, scores, closing dates, form gaps, application status, and the command list.",
    },
    "id": {
        "empty": 'Tulis pertanyaannya dulu. Contoh: "sisa kuota hari ini".',
        "quota": "Kuota harian dari config, sudah terkirim {sent}. Angka pastinya ada di bar atas halaman ini.",
        "score_none": "Belum ada lowongan tersimpan, jadi belum ada skor yang bisa dibahas.",
        "score": 'Skor tertinggi {best_score} untuk {best_title} di {best_company}. Terendah {worst_score} untuk {worst_title}. Alasan tiap angka tersimpan di kolom notes; jalankan `lamarin list -q "{word}"`.',
        "closed_none": "Tidak ada lowongan tersimpan yang tanggal tutupnya sudah lewat.",
        "closed": "{count} lowongan sudah lewat tanggal tutup, misalnya {title}.",
        "gaps_none": "Tidak ada pertanyaan form yang menganggur. Semua yang pernah ditemui sudah terjawab.",
        "gaps": 'Ada {gaps} pertanyaan form yang belum dijawab. Lihat daftarnya: `lamarin answer list --unanswered`, lalu isi satu per satu dengan `lamarin answer set "pertanyaan" "jawaban"`.',
        "apps_none": "Belum ada lamaran tercatat.",
        "apps": "Lamaran tercatat: {summary}.",
        "commands": 'Yang paling sering dipakai: `lamarin search "backend"` untuk cari, `lamarin list` untuk melihat, `lamarin` untuk TUI, `lamarin track --set <id> --to interview` untuk mencatat tahap.',
        "unknown": "Aku hanya membaca database lokal, belum tersambung ke model bahasa, jadi belum bisa menjawab itu. Yang bisa dijawab sekarang: kuota, skor, tanggal tutup, lubang form, status lamaran, dan daftar perintah.",
    },
}


def answer(
    question: str,
    stats: dict[str, int],
    jobs: list[Job],
    apps: list[tuple[Application, Job]],
    llm: LLM | None = None,
    lang: str = "en",
) -> str:
    """Answer from the local data. The model only sees the same rows the page shows."""
    text = " ".join(question.lower().split())
    msg = REPLIES.get(lang, REPLIES["en"])
    if not text:
        return msg["empty"]
    if llm is not None and llm.enabled:
        reply = model_answer(question, stats, jobs, apps, llm, lang)
        if reply:
            return reply
    if any(word in text for word in ("kuota", "quota", "sisa", "batas", "left")):
        return msg["quota"].format(sent=stats.get("submitted", 0))
    if any(word in text for word in ("skor", "score", "kenapa", "why", "rendah", "low")):
        if not jobs:
            return msg["score_none"]
        best = max(jobs, key=lambda job: job.score)
        worst = min(jobs, key=lambda job: job.score)
        return msg["score"].format(
            best_score=best.score,
            best_title=best.title,
            best_company=best.company,
            worst_score=worst.score,
            worst_title=worst.title,
            word=worst.title.split()[0] if worst.title.split() else "",
        )
    if any(word in text for word in ("tutup", "deadline", "kedaluwarsa", "expired", "closes")):
        closed = [job for job in jobs if job.closed()]
        if not closed:
            return msg["closed_none"]
        return msg["closed"].format(count=len(closed), title=closed[0].title)
    if any(word in text for word in ("form", "pertanyaan", "lubang", "jawab", "question", "gap")):
        gaps = stats.get("unanswered", 0)
        if not gaps:
            return msg["gaps_none"]
        return msg["gaps"].format(gaps=gaps)
    if any(word in text for word in ("lamaran", "terkirim", "status", "interview", "applications")):
        if not apps:
            return msg["apps_none"]
        counts: dict[str, int] = {}
        for app, _ in apps:
            counts[app.status] = counts.get(app.status, 0) + 1
        summary = ", ".join(f"{name} {count}" for name, count in sorted(counts.items()))
        return msg["apps"].format(summary=summary)
    if any(word in text for word in ("perintah", "command", "cara", "gimana", "bagaimana", "how")):
        return msg["commands"]
    return msg["unknown"]


def serve(port: int = 8788, open_browser: bool = True) -> ThreadingHTTPServer:
    """Start the panel. Binds to 127.0.0.1 only, because the database is personal."""
    from .store import Store

    with Store() as store:
        stats = store.stats()
        jobs = store.jobs(limit=200, unapplied=False)
        apps = store.applications()
        gaps = len(store.questions(unanswered=True))
    stats = {**stats, "unanswered": gaps, "port": port}
    cfg = load()
    llm = LLM(cfg.llm)
    model = llm.who() if llm.enabled else ""

    handler = type("BoundHandler", (Handler,), {})
    handler.state = {
        "stats": stats,
        "jobs": jobs,
        "apps": apps,
        "port": port,
        "model": model,
        "llm": llm if llm.enabled else None,
        "lang": (cfg.ui.language or "en").lower(),
    }
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    httpd.daemon_threads = True
    httpd.log = []  # type: ignore[attr-defined]
    actual = httpd.server_address[1]
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(f"http://127.0.0.1:{actual}/")).start()

    def refresh_loop() -> None:
        import time

        while True:
            time.sleep(5)
            try:
                reload_state(httpd)
            except Exception:  # noqa: BLE001 - panel tetap jalan walau database sibuk
                continue

    threading.Thread(target=refresh_loop, daemon=True).start()
    return httpd


def reload_state(httpd: ThreadingHTTPServer) -> None:
    """Refresh the data without restarting, so the page sees new jobs."""
    from .store import Store

    with Store() as store:
        stats = store.stats()
        jobs = store.jobs(limit=200, unapplied=False)
        apps = store.applications()
        gaps = len(store.questions(unanswered=True))
    handler = httpd.RequestHandlerClass
    cfg = load()
    llm = LLM(cfg.llm)
    handler.state = {  # type: ignore[attr-defined]
        "stats": {**stats, "unanswered": gaps},
        "jobs": jobs,
        "apps": apps,
        "port": httpd.server_address[1],
        "model": llm.who() if llm.enabled else "",
        "llm": llm if llm.enabled else None,
    }
