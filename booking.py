"""Demo bookings for the AISentri website: the free slots, booking one, and changing or cancelling it.

Settings come from environment variables (see README.md). Slots are SLOT_MINUTES long, within HOURS on working days
(Monday to Friday, minus closed dates) in the host's time zone, from MIN_NOTICE hours ahead up to DAYS_AHEAD working
days ahead. A slot can be booked once: the database itself refuses a second live booking for the same start time.

People get a private link (an unguessable token, stored only as a hash) to see, move or cancel their booking and to
download a calendar invite. Contact details are kept only for arranging the demo.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import smtplib
import sqlite3
import threading
import time as clock
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from email.message import EmailMessage
from typing import Iterator, Optional
from urllib.request import Request as UrlRequest
from urllib.request import urlopen
from zoneinfo import ZoneInfo

log = logging.getLogger("aisentri.website")

EMAIL_RE = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[A-Za-z]{2,}$")
TEAM_SIZES = ["1-49", "50-249", "250-999", "1000+"]
INTERESTS = {
    "visibility": "Which AI tools people use",
    "protection": "Keeping sensitive data out of AI tools",
    "compliance": "Compliance evidence (ISO/IEC 42001, EU AI Act, DPDP)",
    "agents": "AI agents and MCP servers",
    "desktop": "The personal desktop app",
}


class SlotTaken(Exception):
    """The slot was booked by someone else (or isn't offered any more)."""


def _hours(spec: str) -> list[tuple[time, time]]:
    out = []
    for part in spec.split(","):
        start, end = (time.fromisoformat(x.strip()) for x in part.split("-"))
        if end <= start:
            raise ValueError(f"SITE_HOURS: {part} ends before it starts")
        out.append((start, end))
    return out


@dataclass(frozen=True)
class Settings:
    db_path: str
    tz: ZoneInfo
    hours: tuple[tuple[time, time], ...]
    slot_minutes: int
    days_ahead: int
    min_notice: timedelta
    closed_dates: frozenset
    admin_key: str
    sales_email: str
    meeting_link: str
    base_url: str
    webhook_url: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    keep_days: int = 180

    @classmethod
    def from_env(cls, **overrides) -> "Settings":
        env = os.environ.get
        here = os.path.dirname(os.path.abspath(__file__))
        values = dict(
            db_path=env("SITE_DB", os.path.join(here, "bookings.db")),
            tz=ZoneInfo(env("SITE_TZ", "Asia/Kolkata")),
            hours=tuple(_hours(env("SITE_HOURS", "10:00-13:00,14:00-18:00"))),
            slot_minutes=int(env("SITE_SLOT_MINUTES", "30")),
            days_ahead=int(env("SITE_DAYS_AHEAD", "10")),
            min_notice=timedelta(hours=float(env("SITE_MIN_NOTICE_HOURS", "12"))),
            closed_dates=frozenset(date.fromisoformat(d.strip()) for d in env("SITE_CLOSED_DATES", "").split(",") if d.strip()),
            admin_key=env("SITE_ADMIN_KEY", ""),
            sales_email=env("SITE_SALES_EMAIL", "demo@aisentri.example"),
            meeting_link=env("SITE_MEETING_LINK", ""),
            base_url=env("SITE_BASE_URL", "").rstrip("/"),
            webhook_url=env("SITE_WEBHOOK_URL", ""),
            smtp_host=env("SITE_SMTP_HOST", ""),
            smtp_port=int(env("SITE_SMTP_PORT", "587")),
            smtp_user=env("SITE_SMTP_USER", ""),
            smtp_password=env("SITE_SMTP_PASSWORD", ""),
            smtp_from=env("SITE_SMTP_FROM", "") or env("SITE_SALES_EMAIL", "demo@aisentri.example"),
            keep_days=int(env("SITE_KEEP_DAYS", "180")),
        )
        values.update(overrides)
        return cls(**values)

    @property
    def emails_on(self) -> bool:
        return bool(self.smtp_host)


# --------------------------------------------------------------------------- slots

def slot_key(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:00Z")


def parse_slot(key: str) -> datetime:
    return datetime.strptime(key, "%Y-%m-%dT%H:%M:00Z").replace(tzinfo=timezone.utc)


def candidate_slots(s: Settings, now: datetime) -> list[datetime]:
    """Every slot in the booking window (aware UTC), booked or not, oldest first."""
    out: list[datetime] = []
    day, working = now.astimezone(s.tz).date(), 0
    while working < s.days_ahead:
        if day.weekday() < 5 and day not in s.closed_dates:
            working += 1
            for start, end in s.hours:
                t, stop = datetime.combine(day, start, s.tz), datetime.combine(day, end, s.tz)
                while t + timedelta(minutes=s.slot_minutes) <= stop:
                    if t >= now + s.min_notice:
                        out.append(t.astimezone(timezone.utc))
                    t += timedelta(minutes=s.slot_minutes)
        day += timedelta(days=1)
    return out


# --------------------------------------------------------------------------- storage

SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
  id TEXT PRIMARY KEY,
  slot TEXT NOT NULL,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  company TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT '',
  team_size TEXT NOT NULL,
  interests TEXT NOT NULL DEFAULT '[]',
  notes TEXT NOT NULL DEFAULT '',
  visitor_tz TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'booked',
  token_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_booking_per_slot ON bookings(slot) WHERE status = 'booked';
CREATE INDEX IF NOT EXISTS bookings_email ON bookings(email);
"""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        self.path = path
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        with self._db() as c:
            c.execute("PRAGMA journal_mode=WAL")  # kept in the file: readers don't wait for a booking being written
            c.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """A connection that commits (or rolls back on an error) and is closed afterwards."""
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def taken(self) -> set[str]:
        with self._db() as c:
            return {r["slot"] for r in c.execute("SELECT slot FROM bookings WHERE status = 'booked'")}

    def create(self, slot: str, fields: dict) -> tuple[dict, str]:
        token, bid = secrets.token_urlsafe(18), secrets.token_hex(6)
        row = {"id": bid, "slot": slot, "status": "booked", "token_hash": _hash(token), "created_at": _now_iso(),
               "updated_at": _now_iso(), **fields, "interests": json.dumps(fields.get("interests", []))}
        cols = ", ".join(row)
        try:
            with self._db() as c:
                c.execute(f"INSERT INTO bookings ({cols}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        except sqlite3.IntegrityError as e:
            raise SlotTaken() from e
        return self.get(bid), token

    def get(self, bid: str) -> Optional[dict]:
        with self._db() as c:
            r = c.execute("SELECT * FROM bookings WHERE id = ?", (bid,)).fetchone()
        return _row(r) if r else None

    def check(self, bid: str, token: str) -> Optional[dict]:
        b = self.get(bid)
        if b is None or not token or not hmac.compare_digest(b["token_hash"], _hash(token)):
            return None
        return b

    def upcoming_for(self, email: str, now: datetime) -> Optional[dict]:
        with self._db() as c:
            r = c.execute("SELECT * FROM bookings WHERE lower(email) = lower(?) AND status = 'booked' AND slot >= ? ORDER BY slot LIMIT 1",
                          (email, slot_key(now))).fetchone()
        return _row(r) if r else None

    def set_status(self, bid: str, status: str) -> None:
        with self._db() as c:
            c.execute("UPDATE bookings SET status = ?, updated_at = ? WHERE id = ?", (status, _now_iso(), bid))

    def move(self, bid: str, slot: str) -> None:
        try:
            with self._db() as c:
                c.execute("UPDATE bookings SET slot = ?, updated_at = ? WHERE id = ? AND status = 'booked'", (slot, _now_iso(), bid))
        except sqlite3.IntegrityError as e:
            raise SlotTaken() from e

    def all(self, limit: int = 500) -> list[dict]:
        with self._db() as c:
            return [_row(r) for r in c.execute("SELECT * FROM bookings ORDER BY slot DESC LIMIT ?", (limit,))]

    def purge(self, before: datetime) -> int:
        """Delete bookings (with their contact details) for demos that started before `before`."""
        with self._db() as c:
            return c.execute("DELETE FROM bookings WHERE slot < ?", (slot_key(before),)).rowcount


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["interests"] = json.loads(d.get("interests") or "[]")
    return d


# --------------------------------------------------------------------------- calendar invite

def _ics_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Lines of at most 75 octets, continued with a leading space (RFC 5545)."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode()
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur.decode())
            cur = b""
        cur += b
    out.append(cur.decode())
    return "\r\n ".join(out)


def _revision(b: dict) -> int:
    """Grows with every change to the booking, so calendars replace an older copy of the invite."""
    try:
        return max(0, int((datetime.fromisoformat(b["updated_at"]) - datetime.fromisoformat(b["created_at"])).total_seconds()))
    except (KeyError, TypeError, ValueError):
        return 0


def invite(b: dict, s: Settings, manage_url: str) -> str:
    start = parse_slot(b["slot"])
    end = start + timedelta(minutes=s.slot_minutes)
    fmt = "%Y%m%dT%H%M%SZ"
    live = b["status"] == "booked"
    where = s.meeting_link or "Online: the meeting link comes by email"
    if live:
        desc = (f"A {s.slot_minutes}-minute walk-through of AISentri, shaped around what you told us. "
                + (f"Join: {s.meeting_link}. " if s.meeting_link else "")
                + f"See, move or cancel this booking: {manage_url}")
    else:
        desc = f"This AISentri demo is cancelled. Book another time: {manage_url}"
    try:
        stamp = datetime.fromisoformat(b["updated_at"]).astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError):
        stamp = datetime.now(timezone.utc)
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AISentri//Demo booking//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        "BEGIN:VEVENT", f"UID:{b['id']}@demo.aisentri", f"DTSTAMP:{stamp.strftime(fmt)}",
        f"DTSTART:{start.strftime(fmt)}", f"DTEND:{end.strftime(fmt)}",
        f"SUMMARY:{'AISentri demo' if live else 'Cancelled: AISentri demo'}",
        f"DESCRIPTION:{_ics_text(desc)}", f"LOCATION:{_ics_text(where)}",
        f"ORGANIZER;CN=AISentri:mailto:{s.sales_email}",
        f"STATUS:{'CONFIRMED' if live else 'CANCELLED'}", f"SEQUENCE:{_revision(b)}",
        "END:VEVENT", "END:VCALENDAR",
    ]
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


# --------------------------------------------------------------------------- notifications (optional)

def when_text(slot: str, tz: ZoneInfo) -> str:
    t = parse_slot(slot).astimezone(tz)
    return t.strftime("%A %d %B %Y, %H:%M ") + (t.tzname() or "")


def notify(b: dict, s: Settings, manage_url: str, what: str = "booked") -> None:
    """Tell the sales team (webhook) and the person (email), when those are set up. Never raises."""
    host_when = when_text(b["slot"], s.tz)
    if s.webhook_url:
        text = (f"AISentri demo {what}: {b['name']} ({b['company']}, {b['team_size']} people) on {host_when}."
                + (f" Interested in: {', '.join(INTERESTS.get(i, i) for i in b['interests'])}." if b["interests"] else ""))
        try:
            req = UrlRequest(s.webhook_url, data=json.dumps({"text": text}).encode(), headers={"Content-Type": "application/json"})
            urlopen(req, timeout=10).close()
        except Exception as e:  # noqa: BLE001
            log.warning("booking webhook failed: %s", e)
    if not s.emails_on:
        return
    try:
        their_tz = ZoneInfo(b["visitor_tz"]) if b.get("visitor_tz") else s.tz
    except Exception:  # noqa: BLE001
        their_tz = s.tz
    msg = EmailMessage()
    msg["From"], msg["To"] = s.smtp_from, b["email"]
    msg["Bcc"] = s.sales_email
    when = when_text(b["slot"], their_tz)
    if what == "cancelled":
        msg["Subject"] = "Your AISentri demo is cancelled"
        msg.set_content(f"Hi {b['name']},\n\nYour AISentri demo on {when} is cancelled. "
                        f"You can book another time whenever suits you: {manage_url}\n\nThe AISentri team\n")
    else:
        msg["Subject"] = f"Your AISentri demo has moved to {when}" if what == "moved" else f"Your AISentri demo: {when}"
        opening = (f"Your AISentri demo is now on {when}" if what == "moved"
                   else f"Thanks for booking a demo of AISentri. We'll see you on {when}")
        msg.set_content(f"Hi {b['name']},\n\n{opening} for {s.slot_minutes} minutes.\n\n"
                        + (f"Join here: {s.meeting_link}\n\n" if s.meeting_link else "We'll send the meeting link before the call.\n\n")
                        + f"To move or cancel it: {manage_url}\n\nThe AISentri team\n")
    # The invite goes with every message, so a calendar that already has the demo updates or removes it.
    msg.add_attachment(invite(b, s, manage_url).encode(), maintype="text", subtype="calendar", filename="aisentri-demo.ics")
    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
    except Exception as e:  # noqa: BLE001
        log.warning("booking email failed: %s", e)


# --------------------------------------------------------------------------- throttling

class Throttle:
    """At most `limit` events per key within `window` seconds (in memory)."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = clock.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True
