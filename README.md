# lamarin

[![python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![playwright](https://img.shields.io/badge/playwright-1.45%2B-2EAD33?logo=playwright&logoColor=white)](https://playwright.dev/python/)
[![license](https://img.shields.io/badge/license-MIT-black)](LICENSE)

Job applications from a terminal. Five Indonesian boards plus the career pages companies
host on Greenhouse, Lever, Ashby and Workday. It reads the form in front of it, fills it,
and does not press send unless you say so.

Python 3.11, Typer, Playwright, SQLite. No server, no account, no hosted service.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/lamarindev/lamarin/main/install.sh | sh
lamarin init
```

The script picks whichever it finds first: `uv`, `pipx`, then `pip --user`. It prints the
path it installed to and adds a PATH hint when needed.

From source, if you would rather read it first:

```bash
git clone https://github.com/lamarindev/lamarin && cd lamarin
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
```

Google Chrome has to be installed. Set `LAMARIN_CHROME` if it lives somewhere unusual, or
`LAMARIN_BROWSER=camoufox` to run the patched Firefox instead.

## First run

```bash
lamarin init                  # finds a CV, reads it, fills the profile
lamarin init --cv ~/cv.pdf    # or point at the file yourself
lamarin cv                    # read the same CV again later
```

It looks for something that looks like a CV in the working directory, Downloads,
Documents and Desktop. From one PDF it pulls name, email, WhatsApp number, city, headline,
years of experience, education, major, GPA, graduation year, skills, roles and links, then
prints the result:

```
┏━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ field          ┃ value                                                   ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ name           │ Rani Puspita                                            │
│ phone          │ 6281200000001                                           │
│ skills         │ python, sql, postgresql, docker, git, fastapi           │
│ education      │ S1                                                      │
└────────────────┴─────────────────────────────────────────────────────────┘
17 fields filled from the CV.
```

Nothing is typed twice, and nothing is guessed. Fields it could not read are listed, with
the one command that fixes them:

```bash
lamarin config set profile.phone 6281200000001
```

`lamarin init --manual` keeps the question-by-question flow for people who prefer it.
Plain text files work too, which helps while testing.

## Run it

```bash
lamarin
```

That opens the TUI: job table on the left, the selected posting on the right, agent output
underneath, quota and dry-run state on the status line.

![the lamarin TUI](assets/tui.png)

```
/  search    ^s search now    a apply    t letter    m mark    r reload    esc list    q quit
```

`/` jumps to the search box, enter runs it. `t` writes the letter and shows it. `a` opens
the posting and lets the agent fill the form. `m` records a job you applied to elsewhere.
None of those keys can submit anything. The bar at the top reads `lamarin v<version>` and
the live counters, so you can see what is loaded before touching a key.

The same work as plain commands:

```bash
lamarin --version          # lamarin v0.1.0
lamarin login kalibrr      # once per board, by hand, session stays
lamarin go "backend" -j 5  # search, score, confirm, then fill five forms
lamarin track              # what went where
lamarin track --set 3f2a --to interview --note "HR call Tuesday"
lamarin followup           # sent a week ago, no answer yet
```

```
┏━━━━━━━━━━┳━━━━━━━┳━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━┓
┃ id       ┃ score ┃ title            ┃ company    ┃ board     ┃ closes ┃
┡━━━━━━━━━━╇━━━━━━━╇━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━┩
│ af6a5838 │ ████░ │ Backend Engineer │ PT Contoh  │ kalibrr   │ 9d     │
│ 62022695 │ ███░░ │ Backend (INA)    │ VLink      │ glints    │ today  │
└──────────┴───────┴──────────────────┴────────────┴───────────┴────────┘
```

`lamarin probe <id>` opens one posting, runs the agent, and prints what the form asked for.
Nothing is sent. Useful when a board redesigns itself.

Found a posting in a group chat instead? Bring the link:

```bash
lamarin probe --url https://www.kalibrr.com/c/acme/jobs/123/backend
lamarin apply --url https://jobs.lever.co/acme/abc-123
```

The portal is recognised from the host, the title, company and description are read from the
page, the posting is stored like any other, and it goes through the same agent. A link you
bring yourself is not held back by the score, because you already chose it. Links it cannot
recognise are refused instead of guessed at. On Greenhouse the board API is asked as well, so
the company name and the full description are real instead of missing.

The filled form is left open. `apply` and `go` keep the browser on screen when something is
waiting for you, and close it after you press Enter. `--close` closes it straight away.
`--again` repeats a posting that was already sent, which is otherwise refused.

## The agent

There is no list of selectors. It snapshots every field on the page, takes the label from
the nearest `label`, `aria-label` or `placeholder`, and matches it against your profile and
a bank of answers. Text inputs, selects, radio groups, checkboxes, file uploads and long
answers all travel the same path, multi-step forms included.

It stops on three things: a captcha, a required field with no answer, or a click that
changes nothing.

Missing answers get recorded instead of invented:

```bash
lamarin answer list                        # gaps, each with a command to copy
lamarin answer set "notice period" "1 month"
lamarin answer export                      # one JSON file, for the next machine
lamarin answer import answers.json
```

On GitLab's Greenhouse form it filled 10 fields, caught the reCAPTCHA, and left the submit
button alone. Sensitive fields (NIK, NPWP, bank account, current salary) are skipped unless
`allow_sensitive` is on.

Files beyond the CV are configured once, and then uploaded when a form asks for them:

```bash
lamarin config set profile.documents "ijazah=/path/ijazah.pdf, transkrip=/path/transkrip.pdf"
```

Without that path the field is reported as a gap and named in `lamarin answer list`, which is
better than uploading the CV into a box that says "Ijazah".

## Movement

No screen-sized jumps. Each field is scrolled into view in 90 to 200 px steps, the cursor
lands on a random point inside the box, then typing runs at 45 to 170 ms per character with
the occasional wrong key and backspace.

One pass over that GitLab form made 42 scrolls: median 115 px, largest 197 px, none above
300. Applications sit 18 to 65 seconds apart, with a 4 minute break every 25 minutes and an
8 percent chance of skipping a job that already scored well.

## Boards

| board | how it reads postings | how it applies |
|---|---|---|
| kalibrr | JSON job board API | browser, agent fills, needs a session |
| glints | page data, GraphQL from inside the tab | the posting has no form, it lives in the app |
| dealls | `api.sejutacita.id` | the web posting is gone, it opens the app |
| jobstreet | browser cards, its API answers 403 | browser, quick apply wants a SEEK account |
| linkedin | guest endpoint, no account | opens the page, you finish |
| ats | public APIs for Greenhouse, Lever, Ashby, Workday | browser, agent fills, Workday needs an account |

Search runs kalibrr, glints, dealls and the ATS boards by default. Jobstreet and LinkedIn are
opt in, because both are rate limited and both need a session before they accept anything.
Every board except the ATS forms wants an account before it accepts an application.

When a board answers 429 or a 5xx, the request is repeated up to three times with growing
delay, and `Retry-After` is obeyed when present. A 403 is never repeated: that is a refusal,
and hammering it only adds to the trail.

## After send

The status does not stop at submitted. `screening`, `interview`, `offer`, `rejected` and
`ghosted` are recorded on the same line, with the note that says what happens next:

```bash
lamarin track --set 3f2a --to interview --note "HR call Tuesday"
lamarin followup --days 10      # sent ten days ago, still nothing
```

`followup` uses `apply.follow_up_days` (7 by default) when `--days` is not given. Both
commands take `--json`, one object per line, for a script or a cron job.

## What it will not do

- Press submit by accident. `never_submit` is on by default. Sending needs `--submit` on the
  run and `apply.auto_ack` in the config, and `init` asks for the second one:
  `lamarin config set apply.auto_ack true`. Without both, the agent stops with the form filled.
- Keep portal passwords. You log in by hand in a Chrome profile that only lamarin touches.
- Solve captchas.
- Apply twice to the same posting. The guard also catches the same job carried by another
  board. `--again` overrides it.
- Write experience you do not have. Essay answers need `profile.highlights`, or the field
  stays empty and shows up in `lamarin answer list`. Sentence templates do not invent a
  production story when there is no highlight to point at.
- Say where you found a job when nobody told it. The "how did you hear about us" field is
  answered with the board the posting came from, and only when that is known.

## Where things live

Nothing personal sits in this repo.

```
~/.config/lamarin/config.toml       profile, scoring, pacing      (600)
~/.config/lamarin/secrets.env       variable names, no secrets    (600)
~/.config/lamarin/profiles/<board>  one Chrome profile per board
~/.local/share/lamarin/lamarin.db   postings, applications, answers
```

`lamarin doctor` scans the working tree for API keys, phone numbers, private keys and
`.env` files, then checks the browser and file permissions. CI runs the same scan.

## Tests

```bash
pytest --cov   # 243 tests, 64% coverage
ruff check src tests
ruff format --check src tests
pyright --pythonpath .venv/bin/python   # src, mode basic
```

## Status

0.1.0. The link path, the caps, the duplicate guard, the kept-open browser and the sentence
template were the last five things to be corrected; each one now has a test that fails if it
comes back. Still honest about the gaps:

- Glints and Dealls send a title and almost no description, so scoring and letters on those
  two boards work with very little text. A detail request per posting is the next step.
- LinkedIn stops at "open the page". Easy Apply automation is a good way to lose an account.
- `agent.py` and `portals/base.py` are only tested through a real browser, which CI does not
  have, so their coverage stays near the floor.

## License

MIT.
