# changelog

All notable changes to lamarin. Format follows keepachangelog.com, versions follow
semantic versioning. Indonesian boards change their DOM without warning, so patch
releases are usually parser fixes.

## [0.4.5] - 2026-12-22

### Added

- Safe mode on by default: 10 applications per day, 4 per hour, 4 per session,
  and 25 to 90 second gaps. A stop reason ends the whole run instead of continuing.
- Human clicks now follow a bezier mouse path with a short press and release,
  and Glints choices are made by clicking the visible label, not by force-checking
  hidden inputs.
- Glints detail cache and browser fallback: search stores description, salary,
  experience range, application flags, and resume/screening requirements. A fit gate
  skips jobs below the salary floor, too senior, missing core skills, or asking for a
  stack not in the CV. Profile `skill_levels` can override matrix ratings per skill.
- Safety guard stops browser runs on CAPTCHA, OTP, verification, rate limit, or
  suspicious-activity pages. It never tries to solve or bypass the challenge.

### Fixed

- Glints screening answers are paced per page and per radio, numeric text fields are
  typed through the human typer, and the resume upload removes the old file with a
  real click first. `dc7bd5fe`-style two-page modals now find resume on any page.
- Glints salary parsing and detail cache are tested against list payloads and fit
  gate cases.

## [0.4.4] - 2026-12-22

### Added

- Glints web apply: exact LAMAR modal, tailored CV upload, multi-page screening forms,
  skill and language rating matrices, experience duration, location suitability,
  notice period, auto submit, and success verification. Every submitted answer is
  stored in the application evidence.
- Glints salary parsing from the API salary list into readable monthly ranges, so
  search shows and scores the posted pay instead of an empty field.
- Optional chat-style letter output (`llm.letter_style = "lowercase_no_period"`):
  lowercase, short, dense, no periods, applied to cover letters and essay answers.

### Fixed

- Glints uses the exact LAMAR button, not the download-app button, and replaces the
  stored resume with the tailored PDF before moving to screening pages.
- Numeric and mapping keys, skill matrices, and radio groups are checked before
  continuing; validation blocks are recorded as answers, not silent failures.

## [0.4.3] - 2026-12-22

### Fixed

- Long Easy Apply flows keep going past the old six-step ceiling, and the form
  agent clicks only buttons in the viewport, preferring the exact Next/Review/Submit
  label over background carousels. Overlay-intercepted buttons fall back to a DOM click.
- Radio and checkbox groups select through the native input with a JS fallback, never
  the stale per-option mapping cache. Checkbox groups match the option text, so
  "most comfortable language" style questions check the chosen answer.
- Numeric answers are sanitized before filling salary, notice, and years fields, so
  cached prose such as "2 years" no longer fails validation inside a number box.
- After a submit click, the portal waits up to 14 seconds for LinkedIn's confirmation
  before marking the application failed. The previous race marked real submissions as
  failures.
- Config serializer quotes mapping keys, keeping answer-bank labels with spaces or
  apostrophes valid TOML.

### Added

- Skill-year and notice-day rules: years come from the profile for skills listed on
  the CV and zero for absent ones; notice days derive from availability.
- Broader expected-salary matching for monthly basic, gross, and expectation labels.

## [0.4.2] - 2026-12-22

### Added

- LinkedIn apply variants: Easy Apply modal, already applied, external company site
  (company ATS, known board, or unknown page), and email instructions. External links
  decode `linkedin.com/safety/go` targets. Email instructions write a ready-to-send
  `.eml` draft with the tailored CV attached. `apply.linkedin_auto = true` opts an
  explicit apply run into submitting Easy Apply; default stays human-sent.
- Shadow DOM fields are included in the form snapshot, so Manatal career pages and
  similar modern career sites can be filled.
- Long select lists keep up to 250 options, fixing country code choices; radio groups
  read their option text and question from `aria-label`; selected resume groups are
  left alone; the paginated LinkedIn flow clicks `Review` before submit.

### Fixed

- Application clicks prefer short top-card controls and ignore sidebar job cards whose
  title happens to contain "Apply".

## [0.4.1] - 2026-12-21

### Fixed

- Commands no longer crash after they finish when the shell exports a SOCKS proxy
  (`ALL_PROXY=socks5h://...`) and `socksio` is missing. The update notice runs after
  every TTY command; httpx tried to build a SOCKS transport and raised ImportError,
  which surfaced as a traceback after a successful command such as `lamarin login`.
  `httpx[socks]` is now a dependency, the fetchers catch ImportError, and the notice
  swallows any update-check failure so a version check can never break a command.

## [0.4.0] - 2026-12-21

### Added

- `lamarin cv-check <id>`: deterministic ATS check on the tailored CV. Weighted
  keyword coverage using the posting's skills, title and repeated terms, plus checks
  for contact block, expected sections, measured results, highlight length and one
  page fit. No model, JSON output available. `lamarin tailor-cv` prints the score and
  top missing keywords.
- `lamarin today`: one screen of what needs a human today. Onboarding gaps, expired
  or soon-expiring sessions, queued approvals, unanswered form questions, follow-ups
  due, the best unapplied postings with ready commands, waiting counts and quota.
  JSON output available.
- Follow-up cadence: `lamarin followup --mark <id>` records a sent follow-up and
  restarts the reminder window; `--snooze <id> --days N` hides it until a date. Due
  follow-ups, drafts and the daily list all respect the recorded state.

### Fixed

- `lamarin apply` and `lamarin go` now pass `auto` to the runner when
  `apply.submit_on_apply` is true, matching the TUI and the docs. `--assist` and
  `submit_on_apply = false` still hold the send. `lamarin run` follows the same rule.

## [0.3.0] - 2026-12-21

### Added

- Onboarding reads DOCX, LinkedIn export zips and scanned PDFs (OCR through pdftoppm
  and tesseract). Every parsed field carries a confidence score; unsure fields are asked
  once during init.
- `lamarin login` with no argument runs one guided flow through every board and reports
  session expiry per board from the cookie file. `lamarin sessions` shows the same table.
  `doctor` now checks Chrome, sessions, model wiring, quota and OCR tools.
- New boards: Karir.com, KitaLulus, Loker.id, Tech in Asia and Indeed Indonesia. ATS
  search also reads a watched company list (`ats.watch`).
- Detail requests per posting for Glints (DraftJS blocks) and Dealls (open session page)
  before scoring.
- Scam detector (transfer fees, OTP/bank details, WhatsApp-only, free email domains,
  absurd salary, pyramid recruiting) with a score cap and runner skip.
- Salary normalisation to monthly rupiah, company enrichment (size, industry, applied
  before), hash or API embeddings as a semantic score, and learned feature weights from
  skipped, rejected, interview and offer outcomes.
- Letter quality checker (length, company name, generic phrases, language, em dash) with
  one rewrite before template fallback. Three template variants (A/B/C) recorded per
  application and compared in the funnel.
- Tailored ATS friendly CV per posting rendered to PDF with Chrome headless; only order
  and emphasis change.
- Agent confidence per field, autopilot confidence gate, per-domain mapping cache,
  iframe snapshots, date inputs, hidden drop-zone file inputs, pre-submit screenshot and
  answer evidence on every application.
- 12 board form fixtures and tests that run through the offline parser and the live
  snapshot JavaScript.
- Autopilot: systemd user timer or cron, quiet hours, daily budget, approval queue with
  Telegram or desktop notification, kill switch file, resumable runs.
- Inbox sync over IMAP: rejection, interview and offer classification, status updates,
  interview `.ics` files; follow-up `.eml` drafts; interview prep packs; offer comparison.
- Insights funnel per board, role and template with concrete suggestions.
- UI language toggle (`ui.language`, default English, Indonesian optional in the panel);
  undo for mark and track changes; directional empty states; error fix hints.
- Optional captcha solver (2captcha or capsolver), proxy rotation with sticky per-portal
  addresses, LinkedIn logged-in search and assisted Easy Apply filling.
- `lamarin smoke -n 300` runs the pipeline on simulated postings and writes a PDF report.

### Changed

- An explicit `apply <id>` or TUI `a` sends by default (`apply.submit_on_apply = true`);
  `--assist` holds the send. Autopilot still needs confidence on every required field.
- Panel defaults to English and follows `ui.language`; README no longer claims "no server"
  and documents `lamarin serve`.
- Model requests use `max_completion_tokens` and low reasoning effort for gpt-5/6 and
  o-series models, with retries when a provider rejects a parameter.

### Fixed

- Indonesian labels `Nomor WhatsApp` and bare `Pendidikan` now match the profile.
- Foreign currency and daily salary strings normalise correctly.

## [0.2.0] - 2026-12-03

### Added

- `lamarin model set` binds a model at setup: presets for OpenRouter, DeepSeek,
  OpenAI, Groq, Ollama and any OpenAI compatible URL. The key is pasted with a
  hidden prompt, written to `~/.config/lamarin/secrets.env` (mode 600), and the
  connection is tested before anyone relies on it.
- `lamarin model show`, `model test`, `model off`. `init` offers the same wizard
  after the CV is read.
- The agent asks the bound model about required fields the profile and answer bank
  could not fill. Option fields only accept one of the offered labels, sensitive
  fields and uploads never reach the model, and generic answers are saved to the
  answer bank. Essays are not saved because they only fit one posting.
- `lamarin serve` now answers the panel chat with the bound model, using the same
  rows the page shows. Without a model, or when the call fails, it falls back to
  the database answers.
- `lamarin update` detects whether uv, pipx, pip or a source checkout owns the
  install, upgrades through the same tool, and refuses while another run is active.
- `lamarin changelog` reads release notes from GitHub. `--local` shows the upgrade
  history this machine has recorded.
- One dim line at the end of a command when a newer release exists. Cached for a
  day, silent on a pipe and in `--json` mode, off with `LAMARIN_NO_UPDATE=1` or
  `apply.check_updates = false`.
- `install.sh` installs the latest tag instead of the tip of main.

### Changed

- 314 tests, 66 percent coverage.

### Fixed

- The version is one number again: pyproject and `__init__.py` are checked against
  each other by a test.

## [0.1.0] - 2026-12-01

### Added

- Search across Kalibrr, Glints, Dealls, Jobstreet, LinkedIn and company ATS boards
  (Greenhouse, Lever, Ashby, Workday).
- Rule based scoring with the reasons stored per job.
- Cover letters from rotated templates, or from a model when one is configured.
- Form agent that snapshots any form, matches labels to the profile, and stops on
  captcha, missing required data, or a click that changes nothing.
- Answer bank, document uploads, per-portal Chrome profiles, daily and hourly caps,
  quiet hours, duplicate guards, and the `never_submit` switch.
- TUI, static panel, `doctor` leak scan, and the installer.
