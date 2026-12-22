# lamarin

[![python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![playwright](https://img.shields.io/badge/playwright-1.45%2B-2EAD33?logo=playwright&logoColor=white)](https://playwright.dev/python/)
[![license](https://img.shields.io/badge/license-MIT-black)](LICENSE)

Job applications from a terminal. Ten Indonesian boards plus the career pages companies
host on Greenhouse, Lever, Ashby and Workday. It reads the form in front of it, fills it
with a confidence score per field, and sends once you tell it to.

Python 3.11, Typer, Playwright, SQLite. No server outside 127.0.0.1, no account, no
hosted service. `lamarin serve` is an optional local panel that reads the same SQLite
file and answers questions about it; it binds to 127.0.0.1 only.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/lamarindev/lamarin/main/install.sh | sh
lamarin init
```

The script picks whichever it finds first: `uv`, `pipx`, then `pip --user`. It
installs the latest release tag, not the tip of main, so a fresh install is a
version someone tagged. `LAMARIN_REF=main` installs the branch if you want that.
It prints the path it installed to and adds a PATH hint when needed.

From source, if you would rather read it first:

```bash
git clone https://github.com/lamarindev/lamarin && cd lamarin
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
```

Google Chrome has to be installed. Set `LAMARIN_CHROME` if it lives somewhere unusual, or
`LAMARIN_BROWSER=camoufox` (or `browser.engine = "camoufox"`) to run the patched Firefox
with its identity matched to this Linux machine.

## Onboarding

```bash
lamarin init                  # finds a CV, reads it, fills the profile
lamarin init --cv ~/cv.docx   # PDF, DOCX, LinkedIn export zip or plain text
lamarin cv                    # read the same CV again later
lamarin login --all           # one guided flow through every board
lamarin sessions              # per board session state and expiry
lamarin doctor                # secrets scan, Chrome, sessions, model, quota
```

It looks for something that looks like a CV in the working directory, Downloads,
Documents and Desktop. Scanned PDFs and images go through OCR (`pdftoppm` plus
`tesseract`) when `pdftotext` finds no text. DOCX is read straight from the archive, and
a LinkedIn data export zip is read from its Profile/Skills/Positions CSVs.

Every extracted field carries a confidence number. The table shows it, and fields the
parser is unsure about (below 0.75, such as years of experience inferred from a date
range) are asked once during `init` instead of silently trusted. Interactive runs show:

```
┏━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━┓
┃ field          ┃ value                                     ┃ sure ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━┩
│ email          │ rani.puspita@contoh.id                    │ 0.99 │
│ phone          │ 6281200000001                             │ 0.95 │
│ years          │ 2.0                                       │ 0.55 │
└────────────────┴───────────────────────────────────────────┴──────┘
```

Missing fields are listed with the one command that fixes them:

```bash
lamarin config set profile.phone 6281200000001
```

`lamarin init --manual` keeps the question-by-question flow. The end of `init` offers the
model wizard: pick a preset, paste the key with hidden input, one probe prompt proves it.
`lamarin model set` does the same later.

`lamarin login` with no board opens the guided tour: each board's Chrome profile, log in
by hand, press Enter, move on. At the end it prints each session state, for example
`kalibrr: expires in 3 days`. That expiry is read from the cookie file, not guessed.
`doctor` reports the same table, plus Chrome, the bound model and today's quota.

## Run it

```bash
lamarin
```

That opens the TUI: job table on the left, the selected posting on the right, agent output
underneath, quota state on the status line. Empty tables say what to do next instead of
only "no jobs".

![the lamarin TUI](assets/tui.png)

```
/  search    ^s search now    a apply    t letter    m mark    r reload    esc list    q quit
```

`/` jumps to the search box, enter runs it. `t` writes the letter and shows it. `a` opens
the posting, the agent fills the form and, with `apply.submit_on_apply = true`, presses
send; the explicit key press is the consent. `m` records a job you applied to elsewhere.
The bar at the top reads `lamarin v<version>` and the live counters.

The same work as plain commands:

```bash
lamarin --version          # lamarin v0.4.4
lamarin today              # what needs you: gaps, follow-ups, approvals, ready jobs
lamarin search "backend"   # every default board, scored and saved
lamarin list               # saved jobs, best score first
lamarin cv-check 3f2a      # ATS check on the tailored CV for one posting
lamarin apply 3f2a         # fill and send one posting (use --assist to hold the send)
lamarin go "backend" -j 5  # search, score, confirm, then run five applications
lamarin tailor 3f2a        # letter, quality checks, tailored CV path
lamarin track              # what went where
lamarin track --set 3f2a --to interview --note "HR call Tuesday"
lamarin undo               # revert the last mark or track --set
```

`lamarin today` is the one command to open first. It lists only what blocks progress,
each with the command that clears it: an incomplete profile or CV, a dead board session,
approvals waiting, form questions with no answer, follow-ups that are due, and the top three
unapplied postings at or above your score floor. `--json` prints the same snapshot for
scripts.

```bash
lamarin today
Needs you
1. 1 application waiting for a yes
   lamarin approvals list
2. 1 form question without an answer, most asked: What is your expected salary? (x1)
   lamarin answer set "What is your expected salary?" "<answer>"

Ready to send
  47190e4d   79  Backend Engineer at PT Contoh Data  -> lamarin apply 47190e4d
```

```
┏━━━━━━━━━━┳━━━━━━━┳━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━┓
┃ id       ┃ score ┃ title            ┃ company    ┃ board     ┃ closes ┃
┡━━━━━━━━━━╇━━━━━━━╇━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━┩
│ af6a5838 │ ████░ │ Backend Engineer │ PT Contoh  │ kalibrr   │ 9d     │
│ 62022695 │ ███░░ │ Backend (INA)    │ VLink      │ glints    │ today  │
└──────────┴───────┴──────────────────┴────────────┴───────────┴────────┘
```

`lamarin probe <id>` opens one posting, runs the agent, reports filled fields, minimum
confidence, unanswered labels and where it stopped. Nothing is sent. `--save-fixture`
stores the page HTML under `tests/fixtures/forms/<board>.html` so the same form can be
tested offline after a redesign.

Found a posting in a group chat instead? Bring the link:

```bash
lamarin probe --url https://www.kalibrr.com/c/acme/jobs/123/backend
lamarin apply --url https://jobs.lever.co/acme/abc-123
```

The portal is recognised from the host, title, company and description are read from the
page, the posting is stored and goes through the same agent. A link you bring is not held
back by the score. `--close` closes the browser after the run, `--again` repeats a posting
that was already sent.

## Boards and search

| board | how it reads postings | details | apply |
|---|---|---|---|
| kalibrr | JSON job board API | in the list payload | browser agent, needs session |
| glints | page data, GraphQL from inside the tab | detail page, DraftJS blocks parsed | posting lives in the app |
| dealls | `api.sejutacita.id` | rendered page through the open session | web posting is app-first |
| karir | `gateway2-beta.karir.com` search API | opportunity detail endpoint | browser agent |
| kitalulus | server rendered cards | GraphQL persisted query by slug | browser agent |
| lokerid | server rendered cards | JSON-LD JobPosting on the job page | browser agent |
| techinasia | Algolia index the site itself queries | full description in the hit | browser agent |
| indeed | rendered cards in a real profile | job page text | browser agent |
| jobstreet | browser cards, API answers 403 | rendered page | quick apply wants a SEEK account |
| linkedin | guest endpoint; logged-in search cards when a session exists | page text | agent fills Easy Apply, you press send; external sites and email drafts handled |
| ats | public APIs for Greenhouse, Lever, Ashby, Workday | full description in the feed | browser agent, Workday needs an account |

Search runs kalibrr, glints, dealls, karir, kitalulus, lokerid, techinasia and the ATS
LinkedIn postings carry more than one application path. lamarin detects the variant before
clicking: Easy Apply opens the modal and the agent fills it, leaving submit to the user
unless `apply.linkedin_auto = true`; `Apply on company website` is decoded from the
LinkedIn redirect and routed to company ATS, a known board, or opened as an assisted
form; a description that asks for a CV by email gets a ready-to-send `.eml` draft in
the data directory. It never sends email.

boards by default. Jobstreet, LinkedIn and Indeed are opt in. Boards whose list results
only carry a title get one detail request before scoring, so letters and scores stop
working from a single line of text. ATS boards come from `ats.boards` plus the watched
list (`lamarin ats add greenhouse:gitlab`,
`lamarin config set ats.watch "lever:acme, ashby:linear"`).

Scoring stays readable: every point has a reason in `job.notes`. On top of the rules it
adds a semantic similarity from embeddings (`scoring.semantic`, a hash embedder by
default or the bound provider's `/embeddings` with `scoring.embed_provider = "api"`),
normalises salary text to monthly rupiah, enriches companies with size, industry and
whether you applied there before, and moves feature weights from your outcomes: skipped
and rejected lower a feature, interview and offer raise it (bounded 0.45 to 1.8).
`lamarin insights` shows the weights and the funnel.

A scam detector runs on every posting: transfer or training fees, OTP or bank details up
front, WhatsApp-only contact, free email domains, absurd salary for the title, pyramid
recruiting. Strong flags cap the score at 10 and the runner skips the posting
(`apply.scam_block`).

When a board answers 429 or a 5xx, the request is repeated up to three times with growing
delay, and `Retry-After` is obeyed when present. A 403 is never repeated: that is a
refusal, and hammering it only adds to the trail.

## The agent

There is no selector list. It snapshots every field on the page and inside iframes, takes
the label from `label[for]`, wrapping label, `aria-label`, `aria-labelledby`, fieldset
legend or `placeholder`, and matches it against the profile and answer bank. Text inputs,
selects, radio groups, checkboxes, file uploads, react-select comboboxes, date inputs and
hidden drop-zone file inputs all travel the same path, multi-step forms included.

Each planned field carries a confidence: profile 0.95, answer bank 0.85, remembered
domain mapping 0.90, model answer 0.60, fuzzy option match minus 0.10. The report keeps
the minimum. Autopilot only presses send when every required field is at least
`apply.confident_threshold` (0.75); an explicit `apply` sends with the form's own gaps
reported.

Mappings that worked are cached per domain (`mappings` table): the next form on the same
site starts from them and is faster and less likely to ask the model again. Failed
mappings are marked and not reused.

It stops on a captcha, a required field with no answer, a low-confidence field when
autopilot is driving, or a click that changes nothing.

Missing answers get recorded instead of invented:

```bash
lamarin answer list                        # gaps, each with a command to copy
lamarin answer set "notice period" "1 month"
lamarin answer export                      # one JSON file, for the next machine
lamarin answer import answers.json
```

Sensitive fields (NIK, NPWP, bank account, current salary) are skipped unless
`allow_sensitive` is on. Files beyond the CV are configured once:
`lamarin config set profile.documents "ijazah=/path/ijazah.pdf, transkrip=/path/transkrip.pdf"`.

Before a send, the agent takes a full-page screenshot and records every field it filled
(label, value, source, confidence) as `evidence` on the application row. `lamarin panel`
and the database carry both, so "what did I actually send" has an answer.

Board forms are frozen as HTML in `tests/fixtures/forms/` and tested twice: through an
offline parser (no browser needed) and through the live snapshot JavaScript when Chrome
is present. Refresh a fixture after a board redesign and the test turns red before a real
application does.

## Materials

Letters come from the bound model when there is one, otherwise from a shuffled template.
After writing, a quality check looks at length, whether the company name is in the text,
banned generic phrases, em dashes, and whether the language matches the posting; a failing
model draft gets one rewrite with the problems, then falls back to the template. Three
template variants (A direct, B evidence first, C short) are assigned deterministically per
posting, stored on the application and compared by reply rate in `lamarin insights`.

`lamarin tailor-cv <id>` renders a one-page ATS friendly CV for that posting: single
column, real text, Arial, no tables or icons. Only ordering and emphasis change; skills
and highlights are reordered by match, the set of facts is identical, and a test proves
it. The PDF is generated with Chrome headless and is used for CV upload fields.

`lamarin cv-check <id>` scores that CV against the posting without a model. It reads the
posting's explicit skills, title words and repeated terms, checks which ones appear in the
skills and highlights, and audits the contact block, expected sections, measured results,
highlight length and one page fit. Every point shows its reason. The check is a guide:
it cannot see an employer's parser, and it never adds a skill you did not list.

```bash
lamarin cv-check 3f2a            # 0-100, checks table, missing keywords, one fix command
lamarin cv-check 3f2a --json     # same result for scripts
lamarin tailor-cv 3f2a           # prints the path, the ATS score and top missing words
```

## Autopilot

```bash
lamarin autopilot install          # systemd user timer, or crontab when systemd is absent
lamarin autopilot tick --search    # one pass now: search, queue or send
lamarin autopilot status
lamarin autopilot stop             # kill switch, also checked between applications
lamarin autopilot resume           # clears the switch
```

The timer follows `autopilot.schedule` (cron fields), `apply.quiet_hours` and
`autopilot.daily_budget` (also bounded by `apply.daily_cap`). With
`autopilot.approvals = true`, tick queues candidates into the approvals table and
notifies through Telegram (`autopilot.approval_channel = "telegram"`,
`autopilot.telegram_chat`, token from `autopilot.telegram_token_env`) or the desktop
(`notify-send`):

```bash
lamarin approvals list
lamarin approvals approve 4
lamarin approvals reject 4
lamarin autopilot tick
```

Interrupted runs resume: each run stores its job list and cursor in SQLite, and the next
tick continues from where it stopped. Autopilot sends only when the form agent reports
every required field as confident.

## After send

`lamarin inbox sync` reads unseen mail over IMAP (host, port, user and the environment
variable holding the app password under `[inbox]`), classifies replies, matches them to an
application by company, sender domain or role, and updates the status: rejection to
rejected, invitation to interview, offer to offer. Interview invitations also get an
`.ics` file under `~/.local/share/lamarin/calendar` or `inbox.calendar_dir`.

```bash
lamarin followup --draft                 # ready to send .eml files for silent applications
lamarin followup --mark 3f2a             # you sent it; next reminder after follow_up_days
lamarin followup --snooze 3f2a --days 5  # hide until a date
lamarin prep 3f2a                        # posting summary, likely questions, form answers, the letter
lamarin offers                           # compare offers on record, monthly salary first
lamarin insights                         # funnel per board, role and template plus concrete advice
```

Manual status changes still work and are undoable:

```bash
lamarin track --set 3f2a --to interview --note "HR call Tuesday"
lamarin undo
```

## Movement

No screen-sized jumps. Each field is scrolled into view in 90 to 200 px steps, the cursor
lands on a random point inside the box, then typing runs at 45 to 170 ms per character with
the occasional wrong key and backspace. One pass over that GitLab form made 42 scrolls:
median 115 px, largest 197 px, none above 300. Applications sit 18 to 65 seconds apart,
with a 4 minute break every 25 minutes and an 8 percent chance of skipping a job that
already scored well.

Optional, and off unless configured:

- **Captcha**: `captcha.solver = "2captcha"` or `"capsolver"` plus the key variable
  (`captcha.api_key_env`). reCAPTCHA and hCaptcha tokens are injected into the response
  field; a login image captcha can go through the same service or local tesseract.
  Without a key the agent still stops at the captcha instead of guessing.
- **Proxy rotation**: `browser.proxies = ["http://...", "socks5://..."]` or
  `LAMARIN_PROXIES`. A portal keeps a sticky proxy for its session so logins do not bounce
  between addresses.
- **Browser identity**: run Camoufox as the engine with `os=["linux"]` and this machine's
  locale, one profile per portal. No JavaScript is injected to patch `navigator` or the
  user agent; `navigator.webdriver` is false by connecting over CDP without automation
  flags.

## The panel

```bash
lamarin serve --port 8788      # http://127.0.0.1:8788
lamarin panel --open           # static HTML snapshot of the same data
```

The panel binds to 127.0.0.1 only, reads the SQLite file the CLI writes, and includes a
small chat that answers from the same rows (or from the bound model with those rows as
facts). There is a language link in the header and a config switch:
`lamarin config set ui.language id` (default `en`, matching CLI and TUI). Keyboard: all
controls are buttons, links or inputs with visible focus rings; Escape closes the chat.
Refresh happens every 5 seconds only when served live.

## Model

```bash
lamarin model set                        # provider, base_url, model, key
lamarin model set -p openai --model gpt-6-luna --key-stdin < key.txt
lamarin model test
lamarin model show
lamarin model off
```

Presets are `openrouter`, `deepseek`, `openai`, `groq`, `ollama` and `custom`. The key is
written to `~/.config/lamarin/secrets.env` with mode 600, hidden input, never to
`config.toml`. Environment variables win. Reasoning models such as `gpt-5.x`, `gpt-6.x`
and the o-series get `max_completion_tokens` and a low reasoning effort; older models keep
`max_tokens`.

When a required field has no answer, the agent asks the model. Option fields only accept
an offered label, sensitive fields and uploads never reach it, generic answers go back to
the answer bank, essays do not. `apply.auto_fill = false` turns this off.

## Smoke test

```bash
lamarin smoke -n 300 --model-sample 8 --report ~/lamarin-smoke-report.pdf
```

Generates 300 postings across every board and runs them through the real scoring, letter,
quality check, tailored CV, fixture form plan, store, learned weights, funnel and inbox
classification code on a temporary database. With a model bound, a sample of real letters
is written and checked. It writes a compact PDF report. It does not send a real
application; live sending needs your logged-in sessions.

## Updating

```bash
lamarin update --check     # exit 1 when a newer release exists
lamarin update             # detect the installer, upgrade the same way
lamarin changelog          # release notes from github
lamarin changelog --local  # every upgrade this machine has done
```

`update` works out whether uv, pipx, pip or a source checkout owns the install and uses
that tool. A source checkout is told to `git pull`. It refuses while another lamarin is
running. Every attempt lands in `~/.local/state/lamarin/update.log`.

Once a day at most, a command ends with one dim line when something newer exists. It
stays silent on a pipe, in `--json` mode and in the TUI. Turn it off with
`LAMARIN_NO_UPDATE=1` or `lamarin config set apply.check_updates false`.

## What it will not do

- Send a form that was not asked for. `apply <id>` and the TUI `a` key are explicit
  consent, and apply sends when `apply.submit_on_apply = true`; `--assist` holds the send.
  Autopilot queues approvals by default and only sends when every required field is
  confident.
- Keep portal passwords. You log in by hand in a Chrome profile that only lamarin touches.
- Solve a captcha without a configured paid solver and key.
- Apply twice to the same posting. The guard also catches the same job carried by another
  board. `--again` overrides it.
- Write experience you do not have. Essay answers need `profile.highlights`, or the field
  stays empty and shows up in `lamarin answer list`.
- Send a form answer the facts do not support. The model is told to reply SKIP.
- Phone home. The only outside request besides the job boards is one GET to
  api.github.com per day for the release check, and that switch can be turned off.
- Say where you found a job when nobody told it.

## Where things live

Nothing personal sits in this repo.

```
~/.config/lamarin/config.toml       profile, scoring, pacing, ui      (600)
~/.config/lamarin/secrets.env       key=value, never committed        (600)
~/.config/lamarin/profiles/<board>  one browser profile per board
~/.local/share/lamarin/lamarin.db   postings, applications, mappings, weights, runs
~/.local/share/lamarin/letters/     saved letters
~/.local/share/lamarin/cvs/         tailored ATS CVs per job
~/.local/share/lamarin/drafts/      follow-up .eml files
~/.local/share/lamarin/prep/        interview packs
~/.local/state/lamarin/evidence/    pre-submit screenshots
~/.local/state/lamarin/STOP         kill switch file
~/.local/state/lamarin/update.log   upgrade attempts
```

`lamarin doctor` scans tracked files for API keys, phone numbers, private keys and
`.env` files, checks browser and file permissions, session expiry per board, the model
wiring and today's quota. CI runs the same scan.

## Tests

```bash
pytest --cov   # test count is printed at collection
ruff check src tests
ruff format --check src tests
pyright --pythonpath .venv/bin/python   # src, mode basic
```

## Status

0.4.4. Onboarding reads OCR scans, DOCX and LinkedIn exports with per-field confidence,
sessions are visible with expiry, ten boards plus watched ATS lists land, Glints and
Dealls postings get a detail request, scoring learns and embeds, letters are checked and
A/B/C tested, CVs are tailored and audited with `cv-check`, the form agent caches mappings
and handles more widgets, autopilot has approvals, kill switch and resume, replies and
interviews flow back in, `today` turns the state into a short action list, follow-up
cadence remembers what you sent, and the smoke report is reproducible.

Known limits: Indeed and Dealls detail still depend on a logged-in browser profile (they
block datacentre addresses); captcha solving is opt in; live board smoke tests are not
part of CI because they need real sessions.

## License

MIT.
