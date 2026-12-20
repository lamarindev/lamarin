"""Read the inbox and turn answers into status changes.

IMAP only, with an app password from the environment variable named in
[inbox]. A rejection moves the application to rejected, an interview invitation
moves it to interview and writes an .ics file next to the rest. Messages are
matched to an application by company name, sender domain, or role in the subject.
Nothing is deleted and nothing is marked read on the server.
"""

from __future__ import annotations

import email
import imaplib
import re
import uuid
from datetime import UTC, datetime, timedelta
from email.header import decode_header
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from .config import Config, secret
from .store import Store

REJECT = re.compile(
    r"tidak dapat melanjutkan|belum dapat melanjutkan|belum bisa melanjutkan|"
    r"belum dapat memproses|unfortunately|not moving forward|"
    r"not selected|tidak lolos|rejected|regret to inform|keputusan untuk tidak",
    re.I,
)
INTERVIEW = re.compile(
    r"interview|wawancara|mengundang anda|invitation to|jadwal (interview|wawancara)|"
    r"technical interview|hr interview|user interview",
    re.I,
)
OFFER = re.compile(
    r"job offer|penawaran kerja|offer letter|surat penawaran|selamat.*bergabung", re.I
)
DATE_HINT = re.compile(
    r"(\d{1,2})\s*(januari|februari|maret|april|mei|juni|juli|agustus|september|oktober|november|desember|"
    r"january|february|march|may|june|july|august|october|december)\s*(\d{4})?|"
    r"(\d{4}-\d{2}-\d{2})|(\d{1,2}/\d{1,2}/\d{2,4})",
    re.I,
)
MONTHS = {
    "januari": 1, "january": 1, "februari": 2, "february": 2, "maret": 3, "march": 3,
    "april": 4, "mei": 5, "may": 5, "juni": 6, "june": 6, "juli": 7, "july": 7,
    "agustus": 8, "august": 8, "september": 9, "oktober": 10, "october": 10,
    "november": 11, "desember": 12, "december": 12,
}  # fmt: skip


def classify(subject: str, body: str) -> str:
    text = f"{subject or ''}\n{body or ''}"
    if OFFER.search(text):
        return "offer"
    if REJECT.search(text):
        return "rejected"
    if INTERVIEW.search(text):
        return "interview"
    return "other"


def decode(value: str | None) -> str:
    if not value:
        return ""
    parts = []
    for chunk, encoding in decode_header(value):
        if isinstance(chunk, bytes):
            try:
                parts.append(chunk.decode(encoding or "utf-8", errors="ignore"))
            except LookupError:
                parts.append(chunk.decode("utf-8", errors="ignore"))
        else:
            parts.append(chunk)
    return " ".join(" ".join(parts).split())


def body_text(message: Any) -> str:
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain" and not part.get_filename():
                payload = part.get_payload(decode=True) or b""
                charset = part.get_content_charset() or "utf-8"
                return payload.decode(charset, errors="ignore")[:8000]
        return ""
    payload = message.get_payload(decode=True) or b""
    charset = message.get_content_charset() or "utf-8"
    return payload.decode(charset, errors="ignore")[:8000]


def match_application(store: Store, subject: str, sender: str, body: str):
    """Find the application this message is about. None when nothing matches."""
    rows = store.applications()
    haystack = f"{subject} {body}".lower()
    address = parseaddr(sender)[1].lower()
    domain = address.rsplit("@", 1)[-1] if "@" in address else ""
    free = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com"}
    best = None
    for app, job in rows:
        if app.status not in ("submitted", "screening", "interview", "offer"):
            continue
        company = " ".join((job.company or "").lower().split())
        if not company:
            continue
        if company in haystack:
            return app, job
        if domain and domain not in free:
            slug = re.sub(r"[^a-z0-9]", "", company)[:10]
            if slug and slug in domain.replace("-", ""):
                return app, job
        title = " ".join((job.title or "").lower().split())
        if title and len(title) > 6 and title in haystack:
            best = best or (app, job)
    return best


def event_date(body: str) -> datetime:
    match = DATE_HINT.search(body or "")
    if not match:
        return (datetime.now(UTC) + timedelta(days=1)).replace(
            hour=2, minute=0, second=0, microsecond=0
        )
    try:
        if match.group(4):
            return datetime.fromisoformat(match.group(4)).replace(tzinfo=UTC)
        if match.group(5):
            day, month, year = match.group(5).split("/")
            y = int(year) + (2000 if len(year) == 2 else 0)
            return datetime(y, int(month), int(day), 2, tzinfo=UTC)
        day = int(match.group(1))
        month = MONTHS[match.group(2).lower()]
        year = int(match.group(3) or datetime.now(UTC).year)
        return datetime(year, month, day, 2, tzinfo=UTC)
    except (ValueError, KeyError):
        return (datetime.now(UTC) + timedelta(days=1)).replace(
            hour=2, minute=0, second=0, microsecond=0
        )


def write_ics(target: Path, title: str, description: str, start: datetime) -> Path:
    stamp = start.strftime("%Y%m%dT%H%M%SZ")
    end = (start + timedelta(hours=1)).strftime("%Y%m%dT%H%M%SZ")
    created = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//lamarin//interview//EN\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{uuid.uuid4()}@lamarin\r\nDTSTAMP:{created}\r\n"
        f"DTSTART:{stamp}\r\nDTEND:{end}\r\n"
        f"SUMMARY:{title}\r\nDESCRIPTION:{description[:500]}\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n",
        encoding="utf-8",
    )
    return target


def sync(store: Store, cfg: Config, limit: int = 60) -> list[dict]:
    """Pull unseen mail, update statuses, return what changed."""
    inbox_cfg = cfg.inbox
    password = secret(inbox_cfg.password_env)
    if not inbox_cfg.user or not password:
        fix = "lamarin config set inbox.user you@example.com && lamarin config set inbox.password_env IMAP_PASSWORD"
        raise RuntimeError(f"inbox is not configured. Run: {fix}")
    changed: list[dict] = []
    connection = imaplib.IMAP4_SSL(inbox_cfg.imap_host, int(inbox_cfg.imap_port))
    try:
        connection.login(inbox_cfg.user, password)
        connection.select("INBOX", readonly=True)
        status, data = connection.search(None, "UNSEEN")
        ids = (data[0] or b"").split()[-limit:] if status == "OK" else []
        calendar_dir = Path(inbox_cfg.calendar_dir).expanduser() if inbox_cfg.calendar_dir else None
        for message_id in ids:
            status, raw = connection.fetch(
                message_id.decode() if isinstance(message_id, bytes) else message_id, "(RFC822)"
            )
            if status != "OK" or not raw or not isinstance(raw[0], tuple):
                continue
            message = email.message_from_bytes(raw[0][1])
            subject = decode(message.get("Subject"))
            sender = decode(message.get("From"))
            key = message.get("Message-ID") or f"{sender}:{subject}"
            if store.inbox_seen(key):
                continue
            body = body_text(message)
            kind = classify(subject, body)
            matched = match_application(store, subject, sender, body)
            record = {
                "subject": subject,
                "sender": sender,
                "kind": kind,
                "matched": False,
                "status": "",
            }
            if matched is not None:
                app, job = matched
                record["matched"] = True
                record["job"] = job.id[:8]
                record["title"] = job.title
                record["company"] = job.company
                if kind in ("rejected", "interview", "offer") and app.status != kind:
                    store.mark(job.id, kind, f"mail: {subject[:120]}")
                    record["status"] = kind
                if kind == "interview":
                    target_dir = calendar_dir or (Path.home() / ".local/share/lamarin/calendar")
                    write_ics(
                        target_dir / f"{job.id[:8]}-interview.ics",
                        f"Interview: {job.title} at {job.company}",
                        f"{subject}\n{body[:300]}",
                        event_date(body),
                    )
            store.record_inbox(key, subject, sender, kind, matched[1].id if matched else "")
            changed.append(record)
    finally:
        try:
            connection.logout()
        except Exception:  # noqa: BLE001 - server already closed
            pass
    return changed


FOLLOWUP_ID = (
    "Halo {contact},\n\n"
    "Saya {name}, melamar posisi {role} di {company} pada {date}. Saya ingin memastikan "
    "lamaran dan CV saya sudah diterima dengan baik. Kalau ada informasi tambahan yang "
    "dibutuhkan, saya siap mengirimkannya.\n\n"
    "Terima kasih,\n{name}\n{phone}\n"
)
FOLLOWUP_EN = (
    "Hello {contact},\n\n"
    "I applied for the {role} role at {company} on {date}. I wanted to make sure my "
    "application and CV arrived in good order. If you need anything else from me, I can "
    "send it right away.\n\n"
    "Thank you,\n{name}\n{phone}\n"
)


def draft_followups(store: Store, cfg: Config, days: int | None = None) -> list[Path]:
    """Write .eml files that are ready to send from any mail client."""
    after = days or cfg.apply.follow_up_days
    folder = Path.home() / ".local/share/lamarin/drafts"
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    profile = cfg.profile
    for app, job in store.due_followups(after):
        from .tailor import letter_language

        lang = letter_language(job)
        contact = "Tim Rekrutmen" if lang == "id" else "Hiring Team"
        template = FOLLOWUP_ID if lang == "id" else FOLLOWUP_EN
        body = template.format(
            contact=contact,
            name=profile.name or "",
            role=job.title,
            company=job.company,
            date=(app.submitted_at or app.created_at)[:10],
            phone=profile.phone,
        )
        subject = (
            f"Tindak lanjut lamaran {job.title} - {profile.name}"
            if lang == "id"
            else f"Follow up: {job.title} application - {profile.name}"
        )
        target = folder / f"followup-{job.id[:8]}.eml"
        target.write_text(f"To: \nSubject: {subject}\nX-Unsent: 1\n\n{body}", encoding="utf-8")
        written.append(target)
    return written
