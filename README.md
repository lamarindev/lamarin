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

The portal is recognised from the host, the posting is stored like any other, and it goes
through the same agent. Links it cannot recognise are refused instead of guessed at.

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
| kalibrr | JSON job board API | browser, agent fills |
| glints | page data, GraphQL from inside the tab | browser, agent fills |
| dealls | `api.sejutacita.id` | web posting is gone, opens the app |
| jobstreet | browser cards, its API answers 403 | browser, needs login |
| linkedin | guest endpoint, no account | opens the page, you finish |
| ats | public APIs for Greenhouse, Lever, Ashby, Workday | browser, agent fills |

Every board except the ATS forms wants an account before it accepts an application.

When a board answers 429 or a 5xx, the request is repeated up to three times with growing
delay, and `Retry-After` is obeyed when present. A 403 is never repeated: that is a refusal,
and hammering it only adds to the trail.

## What it will not do

- Press submit. `never_submit` is on by default, and `--submit` turns it off for one run.
- Keep portal passwords. You log in by hand in a Chrome profile that only lamarin touches.
- Solve captchas.
- Write experience you do not have. Essay answers need `profile.highlights`, or the field
  stays empty and shows up in `lamarin answer list`.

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
pytest --cov   # 177 tests, 60% coverage
ruff check src tests
ruff format --check src tests
pyright        # src, mode basic
```

## Status

Early. Verified gaps are in [issues](https://github.com/lamarindev/lamarin/issues): unused
config fields, duplicate postings across boards, and boards whose closing date is still
dropped by the parser.

## License

MIT.
