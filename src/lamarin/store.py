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
    submitted_at TEXT DEFAULT ''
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
CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score DESC);
CREATE INDEX IF NOT EXISTS idx_apps_status ON applications(status);
"""

JOB_COLUMNS = (
    "id,portal,external_id,title,company,url,location,remote,salary,employment,"
    "posted_at,closes_at,description,skills,score,notes,raw,seen_at"
)

# columns added after the first version, so old databases need no rebuild
MIGRATIONS = {"jobs": ["closes_at TEXT DEFAULT ''"]}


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
                " skills=? WHERE id=?",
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
                    job.id,
                ),
            )
            self.db.commit()
            return False
        self.db.execute(
            "INSERT INTO jobs (id,portal,external_id,title,company,url,location,remote,"
            "salary,employment,posted_at,closes_at,description,skills,score,notes,raw,seen_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
            "submitted_at) VALUES (?,?,?,?,?,?,?,?)"
            " ON CONFLICT(job_id) DO UPDATE SET mode=excluded.mode, status=excluded.status,"
            " letter=excluded.letter, note=excluded.note, submitted_at=excluded.submitted_at",
            (
                app.job_id,
                app.portal,
                app.mode,
                app.status,
                app.letter,
                app.note,
                app.created_at,
                app.submitted_at,
            ),
        )
        self.db.commit()

    def application(self, job_id: str) -> Application | None:
        row = self.db.execute("SELECT * FROM applications WHERE job_id = ?", (job_id,)).fetchone()
        if not row:
            return None
        return Application(**dict(row))

    def applications(self, status: str | None = None) -> list[tuple[Application, Job]]:
        sql = (
            "SELECT a.job_id, a.portal, a.mode, a.status, a.letter, a.note, a.created_at,"
            " a.submitted_at, j.* FROM applications a JOIN jobs j ON j.id = a.job_id"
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
        )

    def mark(self, job_id: str, status: str, note: str = "") -> None:
        job = self.job(job_id)
        if job is None:
            raise KeyError(f"job {job_id} is not in the database")
        app = self.application(job.id) or Application(
            job_id=job.id, portal=job.portal, mode="manual"
        )
        app.status = status
        if note:
            app.note = note
        if status == "submitted" and not app.submitted_at:
            app.submitted_at = now()
        self.save_application(app)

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
            if age is not None and age >= days:
                due.append((app, job))
        return due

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
