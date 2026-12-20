"""SQLite at ~/.local/share/lamarin. One table for jobs, one for applications,
plus an event log for audit."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import paths
from .models import OPEN_STATUSES, Application, Job, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    portal TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    url TEXT NOT NULL,
    location TEXT DEFAULT '',
    remote INTEGER DEFAULT 0,
    salary TEXT DEFAULT '',
    employment TEXT DEFAULT '',
    posted_at TEXT DEFAULT '',
    closes_at TEXT DEFAULT '',
    description TEXT DEFAULT '',
    skills TEXT DEFAULT '[]',
    score INTEGER DEFAULT 0,
    notes TEXT DEFAULT '[]',
    raw TEXT DEFAULT '{}',
    seen_at TEXT,
    UNIQUE(portal, external_id)
);
CREATE TABLE IF NOT EXISTS applications (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    portal TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    letter TEXT DEFAULT '',
    note TEXT DEFAULT '',
    created_at TEXT,
    submitted_at TEXT DEFAULT '',
    variant TEXT DEFAULT '',
    screenshot TEXT DEFAULT '',
    evidence TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT,
    kind TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS questions (
    label TEXT PRIMARY KEY,
    portal TEXT DEFAULT '',
    seen INTEGER DEFAULT 0,
    last_at TEXT,
    answer TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS mappings (
    domain TEXT NOT NULL,
    label TEXT NOT NULL,
    signature TEXT DEFAULT '',
    answer_key TEXT DEFAULT '',
    action TEXT DEFAULT '',
    value TEXT DEFAULT '',
    ok INTEGER DEFAULT 1,
    hits INTEGER DEFAULT 1,
    updated_at TEXT,
    PRIMARY KEY(domain, label, signature)
);
CREATE TABLE IF NOT EXISTS weights (
    name TEXT PRIMARY KEY,
    value REAL DEFAULT 0,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    signal TEXT,
    features TEXT DEFAULT '{}',
    at TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    kind TEXT DEFAULT 'apply',
    payload TEXT DEFAULT '{}',
    status TEXT DEFAULT 'pending',
    created_at TEXT,
    decided_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    state TEXT DEFAULT 'running',
    cursor INTEGER DEFAULT 0,
    payload TEXT DEFAULT '{}',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS undo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT,
    kind TEXT,
    job_id TEXT,
    before TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS companies (
    name TEXT PRIMARY KEY,
    size TEXT DEFAULT '',
    industry TEXT DEFAULT '',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS embeddings (
    job_id TEXT PRIMARY KEY,
    model TEXT DEFAULT '',
    vector TEXT DEFAULT '[]',
    at TEXT
);
CREATE TABLE IF NOT EXISTS inbox (
    id TEXT PRIMARY KEY,
    at TEXT,
    subject TEXT DEFAULT '',
    sender TEXT DEFAULT '',
    kind TEXT DEFAULT '',
    job_id TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS followups (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    sent_at TEXT DEFAULT '',
    snooze_until TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score DESC);
CREATE INDEX IF NOT EXISTS idx_apps_status ON applications(status);
"""

JOB_COLUMNS = (
    "id,portal,external_id,title,company,url,location,remote,salary,employment,"
    "posted_at,closes_at,description,skills,score,notes,raw,seen_at,"
    "salary_monthly,company_size,industry,scam,features"
)

# columns added after the first version, so old databases need no rebuild
MIGRATIONS = {
    "jobs": [
        "closes_at TEXT DEFAULT ''",
        "salary_monthly INTEGER DEFAULT 0",
        "company_size TEXT DEFAULT ''",
        "industry TEXT DEFAULT ''",
        "scam TEXT DEFAULT '[]'",
        "features TEXT DEFAULT '{}'",
    ],
    "applications": [
        "variant TEXT DEFAULT ''",
        "screenshot TEXT DEFAULT ''",
        "evidence TEXT DEFAULT '{}'",
    ],
}


class Store:
    def __init__(self, path: Path | None = None) -> None:
        paths.ensure()
        self.path = path or paths.DB_FILE
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.commit()

    def _migrate(self) -> None:
        for table, columns in MIGRATIONS.items():
            have = {row["name"] for row in self.db.execute(f"PRAGMA table_info({table})")}
            for column in columns:
                name = column.split()[0]
                if name not in have:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # jobs
    def upsert(self, job: Job) -> bool:
        """True if this job is new."""
        existing = self.db.execute(
            "SELECT id FROM jobs WHERE portal = ? AND external_id = ?",
            (job.portal, job.external_id),
        ).fetchone()
        if existing:
            self.db.execute(
                "UPDATE jobs SET title=?, company=?, url=?, location=?, salary=?,"
                " remote=?, employment=?, posted_at=?, closes_at=?, description=?,"
                " skills=?, salary_monthly=?, company_size=?, industry=?, scam=?,"
                " features=? WHERE id=?",
                (
                    job.title,
                    job.company,
                    job.url,
                    job.location,
                    job.salary,
                    int(job.remote),
                    job.employment,
                    job.posted_at,
                    job.closes_at,
                    job.description,
                    json.dumps(job.skills),
                    job.salary_monthly,
                    job.company_size,
                    job.industry,
                    json.dumps(job.scam_flags),
                    json.dumps(job.features, default=str),
                    job.id,
                ),
            )
            self.db.commit()
            return False
        self.db.execute(
            "INSERT INTO jobs (id,portal,external_id,title,company,url,location,remote,"
            "salary,employment,posted_at,closes_at,description,skills,score,notes,raw,seen_at,"
            "salary_monthly,company_size,industry,scam,features)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job.id,
                job.portal,
                job.external_id,
                job.title,
                job.company,
                job.url,
                job.location,
                int(job.remote),
                job.salary,
                job.employment,
                job.posted_at,
                job.closes_at,
                job.description,
                json.dumps(job.skills),
                job.score,
                json.dumps(job.notes),
                json.dumps(job.raw, default=str)[:20000],
                now(),
                job.salary_monthly,
                job.company_size,
                job.industry,
                json.dumps(job.scam_flags),
                json.dumps(job.features, default=str),
            ),
        )
        self.db.commit()
        return True

    def score(self, job: Job) -> None:
        self.db.execute(
            "UPDATE jobs SET score=?, notes=? WHERE id=?",
            (job.score, json.dumps(job.notes), job.id),
        )
        self.db.commit()

    def _row_to_job(self, row: sqlite3.Row) -> Job:
        return Job(
            id=row["id"],
            portal=row["portal"],
            external_id=row["external_id"],
            title=row["title"],
            company=row["company"],
            url=row["url"],
            location=row["location"] or "",
            remote=bool(row["remote"]),
            salary=row["salary"] or "",
            employment=row["employment"] or "",
            posted_at=row["posted_at"] or "",
            closes_at=row["closes_at"] or "",
            description=row["description"] or "",
            skills=json.loads(row["skills"] or "[]"),
            score=row["score"] or 0,
            notes=json.loads(row["notes"] or "[]"),
            raw=json.loads(row["raw"] or "{}"),
            salary_monthly=row["salary_monthly"] or 0,
            company_size=row["company_size"] or "",
            industry=row["industry"] or "",
            scam_flags=json.loads(row["scam"] or "[]"),
            features=json.loads(row["features"] or "{}"),
        )

    def job(self, job_id: str) -> Job | None:
        row = self.db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            prefix = self.db.execute(
                "SELECT * FROM jobs WHERE id LIKE ? LIMIT 2", (job_id + "%",)
            ).fetchall()
            if len(prefix) == 1:
                row = prefix[0]
        return self._row_to_job(row) if row else None

    def jobs(
        self,
        min_score: int = 0,
        portal: str | None = None,
        limit: int = 40,
        unapplied: bool = True,
        query: str | None = None,
    ) -> list[Job]:
        sql = ["SELECT j.* FROM jobs j"]
        where = ["j.score >= ?"]
        args: list[object] = [min_score]
        if unapplied:
            sql.append("LEFT JOIN applications a ON a.job_id = j.id")
            where.append("a.job_id IS NULL")
        if portal:
            where.append("j.portal = ?")
            args.append(portal)
        if query:
            where.append("(lower(j.title) LIKE ? OR lower(j.company) LIKE ?)")
            args += [f"%{query.lower()}%", f"%{query.lower()}%"]
        sql.append("WHERE " + " AND ".join(where))
        sql.append("ORDER BY j.score DESC, j.seen_at DESC LIMIT ?")
        args.append(limit)
        rows = self.db.execute(" ".join(sql), args).fetchall()
        return self._dedupe([self._row_to_job(r) for r in rows])

    @staticmethod
    def _dedupe(jobs: list[Job]) -> list[Job]:
        """One row per posting, even when two boards carry it.

        The rows stay in the database, because each one remembers where it came from.
        What the user sees is the best scoring copy.
        """
        seen: dict[tuple[str, str, str], Job] = {}
        for job in jobs:
            key = (
                " ".join((job.title or "").lower().split()),
                " ".join((job.company or "").lower().split()),
                " ".join((job.location or "").lower().split()),
            )
            if key not in seen:
                seen[key] = job
        return list(seen.values())

    # applications
    def save_application(self, app: Application) -> None:
        self.db.execute(
            "INSERT INTO applications (job_id,portal,mode,status,letter,note,created_at,"
            "submitted_at,variant,screenshot,evidence) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(job_id) DO UPDATE SET mode=excluded.mode, status=excluded.status,"
            " letter=excluded.letter, note=excluded.note, submitted_at=excluded.submitted_at,"
            " variant=excluded.variant, screenshot=excluded.screenshot,"
            " evidence=excluded.evidence",
            (
                app.job_id,
                app.portal,
                app.mode,
                app.status,
                app.letter,
                app.note,
                app.created_at,
                app.submitted_at,
                app.variant,
                app.screenshot,
                json.dumps(app.evidence, default=str),
            ),
        )
        self.db.commit()

    def application(self, job_id: str) -> Application | None:
        row = self.db.execute("SELECT * FROM applications WHERE job_id = ?", (job_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["evidence"] = json.loads(data.get("evidence") or "{}")
        return Application(**data)

    def applications(self, status: str | None = None) -> list[tuple[Application, Job]]:
        sql = (
            "SELECT a.job_id, a.portal, a.mode, a.status, a.letter, a.note, a.created_at,"
            " a.submitted_at, a.variant, a.screenshot, a.evidence, j.*"
            " FROM applications a JOIN jobs j ON j.id = a.job_id"
        )
        args: tuple = ()
        if status:
            sql += " WHERE a.status = ?"
            args = (status,)
        sql += " ORDER BY a.created_at DESC"
        out = []
        for row in self.db.execute(sql, args).fetchall():
            data = dict(row)
            job = self._row_to_job_row(data)
            app = Application(
                job_id=data["job_id"],
                portal=data["portal"],
                mode=data["mode"],
                status=data["status"],
                letter=data["letter"] or "",
                note=data["note"] or "",
                created_at=data["created_at"] or "",
                submitted_at=data["submitted_at"] or "",
                variant=data.get("variant") or "",
                screenshot=data.get("screenshot") or "",
                evidence=json.loads(data.get("evidence") or "{}"),
            )
            out.append((app, job))
        return out

    def _row_to_job_row(self, data: dict) -> Job:
        return Job(
            id=data["id"],
            portal=data["portal"],
            external_id=data["external_id"],
            title=data["title"],
            company=data["company"],
            url=data["url"],
            location=data.get("location") or "",
            remote=bool(data.get("remote")),
            salary=data.get("salary") or "",
            employment=data.get("employment") or "",
            posted_at=data.get("posted_at") or "",
            closes_at=data.get("closes_at") or "",
            description=data.get("description") or "",
            skills=json.loads(data.get("skills") or "[]"),
            score=data.get("score") or 0,
            notes=json.loads(data.get("notes") or "[]"),
            salary_monthly=data.get("salary_monthly") or 0,
            company_size=data.get("company_size") or "",
            industry=data.get("industry") or "",
            scam_flags=json.loads(data.get("scam") or "[]"),
            features=json.loads(data.get("features") or "{}"),
        )

    def mark(self, job_id: str, status: str, note: str = "") -> None:
        job = self.job(job_id)
        if job is None:
            raise KeyError(f"job {job_id} is not in the database")
        app = self.application(job.id) or Application(
            job_id=job.id, portal=job.portal, mode="manual"
        )
        before = {
            "status": app.status,
            "note": app.note,
            "submitted_at": app.submitted_at,
        }
        self.db.execute(
            "INSERT INTO undo (at, kind, job_id, before) VALUES (?,?,?,?)",
            (now(), "mark", job.id, json.dumps(before)),
        )
        changed = before["status"] != status
        app.status = status
        if note:
            app.note = note
        if status == "submitted" and not app.submitted_at:
            app.submitted_at = now()
        self.save_application(app)
        if changed and status in ("interview", "offer"):
            self.record_feedback(job.id, status)
        elif changed and status in ("skipped", "rejected"):
            self.record_feedback(job.id, status)

    def undo_last(self) -> dict | None:
        row = self.db.execute("SELECT * FROM undo ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return None
        data = dict(row)
        before = json.loads(data.get("before") or "{}")
        app = self.application(data["job_id"])
        if app is not None and data["kind"] == "mark":
            app.status = before.get("status", app.status)
            app.note = before.get("note", app.note)
            app.submitted_at = before.get("submitted_at", app.submitted_at)
            self.save_application(app)
        self.db.execute("DELETE FROM undo WHERE id = ?", (row["id"],))
        self.db.commit()
        return data

    # scoring feedback and learned weights
    def record_feedback(self, job_id: str, signal: str) -> None:
        job = self.job(job_id)
        if job is None:
            return
        self.db.execute(
            "INSERT INTO feedback (job_id, signal, features, at) VALUES (?,?,?,?)",
            (job_id, signal, json.dumps(job.features, default=str), now()),
        )
        self.db.commit()

    def feedback_rows(self) -> list[dict]:
        rows = self.db.execute("SELECT job_id, signal, features, at FROM feedback").fetchall()
        return [dict(row) for row in rows]

    def get_weights(self) -> dict[str, float]:
        rows = self.db.execute("SELECT name, value FROM weights").fetchall()
        return {row["name"]: float(row["value"]) for row in rows}

    def set_weights(self, weights: dict[str, float]) -> None:
        for name, value in weights.items():
            self.db.execute(
                "INSERT INTO weights (name, value, updated_at) VALUES (?,?,?)"
                " ON CONFLICT(name) DO UPDATE SET value=excluded.value,"
                " updated_at=excluded.updated_at",
                (name, float(value), now()),
            )
        self.db.commit()

    # per-domain form mapping cache
    def mapping(self, domain: str, label: str, signature: str = "") -> dict | None:
        row = self.db.execute(
            "SELECT * FROM mappings WHERE domain = ? AND label = ? AND signature = ?",
            (domain, label, signature),
        ).fetchone()
        return dict(row) if row else None

    def mappings_for(self, domain: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM mappings WHERE domain = ? AND ok = 1", (domain,)
        ).fetchall()
        return [dict(row) for row in rows]

    def save_mapping(
        self,
        domain: str,
        label: str,
        signature: str,
        answer_key: str,
        action: str,
        value: str = "",
        ok: bool = True,
    ) -> None:
        if ok:
            self.db.execute(
                "INSERT INTO mappings (domain,label,signature,answer_key,action,value,ok,hits,"
                "updated_at) VALUES (?,?,?,?,?,?,1,1,?)"
                " ON CONFLICT(domain,label,signature) DO UPDATE SET"
                " answer_key=excluded.answer_key, action=excluded.action,"
                " value=excluded.value, ok=1, hits=hits+1, updated_at=excluded.updated_at",
                (domain, label, signature, answer_key, action, value, now()),
            )
        else:
            self.db.execute(
                "UPDATE mappings SET ok = 0, updated_at = ?"
                " WHERE domain = ? AND label = ? AND signature = ?",
                (now(), domain, label, signature),
            )
        self.db.commit()

    # approvals and resumable runs
    def add_approval(self, job_id: str, payload: dict, kind: str = "apply") -> int:
        cursor = self.db.execute(
            "INSERT INTO approvals (job_id, kind, payload, status, created_at)"
            " VALUES (?,?,?,'pending',?)",
            (job_id, kind, json.dumps(payload, default=str), now()),
        )
        self.db.commit()
        return int(cursor.lastrowid or 0)

    def pending_approvals(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM approvals WHERE status = 'pending' ORDER BY id"
        ).fetchall()
        out = []
        for row in rows:
            data = dict(row)
            data["payload"] = json.loads(data.get("payload") or "{}")
            out.append(data)
        return out

    def approval(self, approval_id: int) -> dict | None:
        row = self.db.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["payload"] = json.loads(data.get("payload") or "{}")
        return data

    def decide_approval(self, approval_id: int, status: str) -> None:
        self.db.execute(
            "UPDATE approvals SET status = ?, decided_at = ? WHERE id = ?",
            (status, now(), approval_id),
        )
        self.db.commit()

    def start_run(self, payload: dict) -> int:
        cursor = self.db.execute(
            "INSERT INTO runs (state, cursor, payload, updated_at) VALUES ('running',0,?,?)",
            (json.dumps(payload, default=str), now()),
        )
        self.db.commit()
        return int(cursor.lastrowid or 0)

    def active_run(self) -> dict | None:
        row = self.db.execute(
            "SELECT * FROM runs WHERE state = 'running' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["payload"] = json.loads(data.get("payload") or "{}")
        return data

    def update_run(self, run_id: int, cursor: int, state: str = "running") -> None:
        self.db.execute(
            "UPDATE runs SET cursor = ?, state = ?, updated_at = ? WHERE id = ?",
            (cursor, state, now(), run_id),
        )
        self.db.commit()

    # company enrichment
    def company_info(self, name: str) -> dict:
        key = " ".join((name or "").lower().split())
        row = self.db.execute("SELECT * FROM companies WHERE name = ?", (key,)).fetchone()
        data: dict = dict(row) if row else {"name": key, "size": "", "industry": ""}
        applied = self.db.execute(
            "SELECT COUNT(*) FROM applications a JOIN jobs j ON j.id = a.job_id"
            " WHERE lower(j.company) = ? AND a.status NOT IN ('skipped','closed','failed')",
            (key,),
        ).fetchone()[0]
        data["applied_before"] = int(applied)
        return data

    def save_company(self, name: str, size: str = "", industry: str = "") -> None:
        key = " ".join((name or "").lower().split())
        if not key:
            return
        self.db.execute(
            "INSERT INTO companies (name, size, industry, updated_at) VALUES (?,?,?,?)"
            " ON CONFLICT(name) DO UPDATE SET size=COALESCE(NULLIF(excluded.size,''),size),"
            " industry=COALESCE(NULLIF(excluded.industry,''),industry),"
            " updated_at=excluded.updated_at",
            (key, size, industry, now()),
        )
        self.db.commit()

    # embeddings cache
    def get_embedding(self, job_id: str, model: str) -> list[float] | None:
        row = self.db.execute(
            "SELECT vector FROM embeddings WHERE job_id = ? AND model = ?", (job_id, model)
        ).fetchone()
        return json.loads(row["vector"]) if row else None

    def save_embedding(self, job_id: str, model: str, vector: list[float]) -> None:
        self.db.execute(
            "INSERT INTO embeddings (job_id, model, vector, at) VALUES (?,?,?,?)"
            " ON CONFLICT(job_id) DO UPDATE SET model=excluded.model,"
            " vector=excluded.vector, at=excluded.at",
            (job_id, model, json.dumps([round(float(v), 5) for v in vector]), now()),
        )
        self.db.commit()

    # inbox dedupe
    def inbox_seen(self, message_id: str) -> bool:
        row = self.db.execute("SELECT 1 FROM inbox WHERE id = ?", (message_id,)).fetchone()
        return row is not None

    def record_inbox(
        self, message_id: str, subject: str, sender: str, kind: str, job_id: str = ""
    ) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO inbox (id, at, subject, sender, kind, job_id)"
            " VALUES (?,?,?,?,?,?)",
            (message_id[:200], now(), subject[:300], sender[:200], kind, job_id),
        )
        self.db.commit()

    def counts_today(self, portal: str | None = None) -> int:
        """Attempts today, not only the ones that reached a submit button.

        The cap exists so the tool does not hammer a board. A filled form counts,
        whether the last click was the agent's or the user's.
        """
        today = now()[:10]
        marks = ",".join("?" for _ in OPEN_STATUSES)
        sql = f"SELECT COUNT(*) FROM applications WHERE status IN ({marks}) AND created_at LIKE ?"
        args: list[object] = list(OPEN_STATUSES)
        args.append(today + "%")
        if portal:
            sql += " AND portal = ?"
            args.append(portal)
        return int(self.db.execute(sql, args).fetchone()[0])

    def applied_elsewhere(self, job: Job) -> tuple[Application, Job] | None:
        """An application for the same posting, even when it arrived through another board."""
        title = " ".join((job.title or "").lower().split())
        company = " ".join((job.company or "").lower().split())
        if not title or not company:
            return None
        rows = self.db.execute(
            "SELECT a.job_id, a.portal, a.mode, a.status, a.letter, a.note, a.created_at,"
            " a.submitted_at, j.* FROM applications a JOIN jobs j ON j.id = a.job_id"
            " WHERE lower(j.title) = ? AND lower(j.company) = ? AND a.job_id != ?"
            " AND a.status NOT IN ('skipped','closed','failed')",
            (title, company, job.id),
        ).fetchall()
        for row in rows:
            data = dict(row)
            app = Application(
                job_id=data["job_id"],
                portal=data["portal"],
                mode=data["mode"],
                status=data["status"],
                letter=data["letter"] or "",
                note=data["note"] or "",
                created_at=data["created_at"] or "",
                submitted_at=data["submitted_at"] or "",
            )
            return app, self._row_to_job_row(data)
        return None

    def due_followups(self, days: int = 7) -> list[tuple[Application, Job]]:
        """Sent a while ago and never heard back. The part worth chasing."""
        rows = self.applications()
        due: list[tuple[Application, Job]] = []
        for app, job in rows:
            if app.status != "submitted":
                continue
            stamp = app.submitted_at or app.created_at
            if not stamp:
                continue
            age = self.db.execute(
                "SELECT CAST(julianday('now') - julianday(?) AS INTEGER)", (stamp,)
            ).fetchone()[0]
            if age is None or age < days:
                continue
            state = self.followup_state(job.id)
            if state:
                if state.get("snooze_until") and state["snooze_until"] >= self._today():
                    continue
                if state.get("sent_at"):
                    since = self.db.execute(
                        "SELECT CAST(julianday('now') - julianday(?) AS INTEGER)",
                        (state["sent_at"],),
                    ).fetchone()[0]
                    if since is not None and since < days:
                        continue
            due.append((app, job))
        return due

    def _today(self) -> str:
        row = self.db.execute("SELECT date('now', 'localtime')").fetchone()
        return str(row[0]) if row and row[0] else ""

    def followup_state(self, job_id: str) -> dict | None:
        row = self.db.execute(
            "SELECT job_id, sent_at, snooze_until FROM followups WHERE job_id = ?", (job_id,)
        ).fetchone()
        return dict(row) if row else None

    def mark_followup(self, job_id: str, when: str = "") -> None:
        stamp = when or now()
        self.db.execute(
            "INSERT INTO followups (job_id, sent_at, snooze_until) VALUES (?,?, '')"
            " ON CONFLICT(job_id) DO UPDATE SET sent_at = excluded.sent_at, snooze_until = ''",
            (job_id, stamp),
        )
        self.db.commit()

    def snooze_followup(self, job_id: str, until: str) -> None:
        self.db.execute(
            "INSERT INTO followups (job_id, sent_at, snooze_until) VALUES (?, '', ?)"
            " ON CONFLICT(job_id) DO UPDATE SET snooze_until = excluded.snooze_until",
            (job_id, until),
        )
        self.db.commit()

    def stats(self) -> dict[str, int]:
        total = self.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        scored = self.db.execute("SELECT COUNT(*) FROM jobs WHERE score > 0").fetchone()[0]
        by_status = {
            row["status"]: row["n"]
            for row in self.db.execute(
                "SELECT status, COUNT(*) n FROM applications GROUP BY status"
            ).fetchall()
        }
        return {
            "jobs": int(total),
            "scored": int(scored),
            "applications": sum(by_status.values()),
            **by_status,
        }

    def event(self, kind: str, detail: str = "") -> None:
        self.db.execute(
            "INSERT INTO events (at, kind, detail) VALUES (?,?,?)", (now(), kind, detail[:2000])
        )
        self.db.commit()

    # unanswered form questions
    def remember_question(self, label: str, portal: str = "") -> None:
        clean = " ".join((label or "").split())[:300]
        if not clean:
            return
        self.db.execute(
            "INSERT INTO questions (label, portal, seen, last_at) VALUES (?,?,1,?)"
            " ON CONFLICT(label) DO UPDATE SET seen = seen + 1, last_at = excluded.last_at,"
            " portal = excluded.portal",
            (clean, portal, now()),
        )
        self.db.commit()

    def answer_question(self, label: str, answer: str) -> None:
        clean = " ".join((label or "").split())[:300]
        self.db.execute(
            "INSERT INTO questions (label, answer, seen, last_at) VALUES (?,?,1,?)"
            " ON CONFLICT(label) DO UPDATE SET answer = excluded.answer,"
            " last_at = excluded.last_at",
            (clean, answer, now()),
        )
        self.db.commit()

    def answers(self) -> dict[str, str]:
        rows = self.db.execute("SELECT label, answer FROM questions WHERE answer != ''").fetchall()
        return {row["label"]: row["answer"] for row in rows}

    def questions(self, unanswered: bool = False) -> list[dict]:
        sql = "SELECT label, portal, seen, last_at, answer FROM questions"
        if unanswered:
            sql += " WHERE answer = ''"
        sql += " ORDER BY seen DESC, last_at DESC LIMIT 60"
        return [dict(row) for row in self.db.execute(sql).fetchall()]

    def events(self, limit: int = 30) -> list[dict]:
        rows = self.db.execute(
            "SELECT at, kind, detail FROM events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
