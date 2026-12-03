"""Demo booking on the website: free slots, booking, the private link, moving, cancelling, admin and notices."""
import itertools
import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app as site
import booking
from booking import Settings, SlotTaken, Store, Throttle, candidate_slots, invite, notify, slot_key

# Monday 7 December 2026, 08:30 in Kolkata (03:00 UTC).
NOW = datetime(2026, 12, 7, 3, 0, tzinfo=timezone.utc)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    s = Settings.from_env(db_path=str(tmp_path / "b.db"), admin_key="test-admin-key", sales_email="sales@example.com",
                          closed_dates=frozenset({date(2026, 12, 25)}), smtp_host="", webhook_url="", base_url="")
    monkeypatch.setattr(site, "settings", s)
    monkeypatch.setattr(site, "store", Store(s.db_path))
    monkeypatch.setattr(site, "book_limit", Throttle(1000, 3600))
    monkeypatch.setattr(site, "admin_limit", Throttle(10, 900))
    monkeypatch.setattr(site, "_now", lambda: NOW)
    return TestClient(site.app)


def free(client) -> list[str]:
    return [k for d in client.get("/api/slots").json()["days"] for k in d["slots"]]


def book(client, slot, email="asha@example.com", **extra):
    body = {"slot": slot, "name": "Asha Rao", "email": email, "company": "Example Ltd", "role": "CISO",
            "team_size": "250-999", "interests": ["protection", "compliance"], "notes": "Mostly Windows laptops", "tz": "Europe/London"}
    body.update(extra)
    return client.post("/api/bookings", json=body)


def test_slots_follow_working_hours_and_notice(client):
    data = client.get("/api/slots").json()
    assert data["host_timezone"] == "Asia/Kolkata" and data["minutes"] == 30
    assert data["contact"] == "sales@example.com"
    days = data["days"]
    # Monday has nothing left after 12 hours' notice; 10 working days runs to Friday 18 December.
    assert [d["date"] for d in days][0] == "2026-12-08" and days[-1]["date"] == "2026-12-18"
    assert all(datetime.fromisoformat(d["date"]).weekday() < 5 for d in days)
    assert all(len(d["slots"]) == 14 for d in days)  # 10:00-13:00 and 14:00-18:00, every 30 minutes
    first = datetime.fromisoformat(days[0]["slots"][0].replace("Z", "+00:00"))
    assert first == datetime(2026, 12, 8, 4, 30, tzinfo=timezone.utc)  # 10:00 in Kolkata
    assert first - NOW >= timedelta(hours=12)


def test_closed_dates_are_skipped():
    s = Settings.from_env(db_path=":memory:", closed_dates=frozenset({date(2026, 12, 8)}))
    days = {k.astimezone(s.tz).date() for k in candidate_slots(s, NOW)}
    assert date(2026, 12, 8) not in days and date(2026, 12, 9) in days


def test_booking_takes_the_slot(client):
    slot = free(client)[0]
    r = book(client, slot)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["slot"] == slot and b["status"] == "booked" and b["minutes"] == 30
    assert b["token"] and b["manage_url"].endswith(f"/booking.html?id={b['id']}&t={b['token']}")
    assert b["emailed"] is False
    assert slot not in free(client)
    again = book(client, slot, email="ben@example.com")
    assert again.status_code == 409 and again.json()["detail"]["code"] == "slot_taken"


def test_one_upcoming_booking_per_email(client):
    slots = free(client)
    assert book(client, slots[0]).status_code == 201
    r = book(client, slots[1], email="ASHA@example.com")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "already_booked"


@pytest.mark.parametrize("change, status", [
    ({"email": "not-an-email"}, 422),
    ({"team_size": "huge"}, 422),
    ({"interests": ["mind-reading"]}, 422),
    ({"name": "A"}, 422),
    ({"company": ""}, 422),
    ({"website": "http://spam.example"}, 400),
])
def test_bad_bookings_are_refused(client, change, status):
    assert book(client, free(client)[0], **change).status_code == status


def test_only_offered_slots_can_be_booked(client):
    saturday = "2026-12-12T04:30:00Z"
    odd_minute = "2026-12-08T04:45:00Z"
    too_soon = "2026-12-07T05:00:00Z"
    for slot in (saturday, odd_minute, too_soon, "garbage"):
        r = book(client, slot)
        assert r.status_code == 409, slot


def test_private_link(client):
    b = book(client, free(client)[0]).json()
    got = client.get(f"/api/bookings/{b['id']}", params={"t": b["token"]})
    assert got.status_code == 200 and got.json()["name"] == "Asha Rao" and "token" not in got.json()
    assert client.get(f"/api/bookings/{b['id']}", params={"t": "wrong"}).status_code == 404
    assert client.get(f"/api/bookings/{b['id']}").status_code == 404
    assert client.get("/api/bookings/nope", params={"t": b["token"]}).status_code == 404
    # Only a hash of the token is stored.
    with sqlite3.connect(site.settings.db_path) as c:
        values = [str(v) for row in c.execute("SELECT * FROM bookings") for v in row]
    assert b["token"] not in " ".join(values)


def test_move_and_cancel(client, monkeypatch):
    minutes = itertools.count()  # each change happens a minute after the one before
    monkeypatch.setattr(booking, "_now_iso", lambda: (NOW + timedelta(minutes=next(minutes))).isoformat(timespec="seconds"))
    slots = free(client)
    b = book(client, slots[0]).json()
    t = {"t": b["token"]}
    ics0 = client.get(f"/api/bookings/{b['id']}/invite.ics", params=t).text

    moved = client.post(f"/api/bookings/{b['id']}/move", params=t, json={"slot": slots[3]})
    assert moved.status_code == 200 and moved.json()["slot"] == slots[3]
    now_free = free(client)
    assert slots[0] in now_free and slots[3] not in now_free
    ics1 = client.get(f"/api/bookings/{b['id']}/invite.ics", params=t).text
    seq = lambda text: int(next(line for line in text.splitlines() if line.startswith("SEQUENCE:")).split(":")[1])
    assert seq(ics1) > seq(ics0)

    # Moving onto a taken slot is refused and changes nothing.
    other = book(client, slots[5], email="ben@example.com").json()
    clash = client.post(f"/api/bookings/{b['id']}/move", params=t, json={"slot": other["slot"]})
    assert clash.status_code == 409 and clash.json()["detail"]["code"] == "slot_taken"

    cancelled = client.post(f"/api/bookings/{b['id']}/cancel", params=t)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert slots[3] in free(client)
    assert client.post(f"/api/bookings/{b['id']}/cancel", params=t).json()["status"] == "cancelled"
    late = client.post(f"/api/bookings/{b['id']}/move", params=t, json={"slot": slots[6]})
    assert late.status_code == 409 and late.json()["detail"]["code"] == "cancelled"
    ics2 = client.get(f"/api/bookings/{b['id']}/invite.ics", params=t).text
    assert "STATUS:CANCELLED" in ics2 and seq(ics2) > seq(ics1)
    # A cancelled booking doesn't stop the same person booking again.
    assert book(client, slots[8]).status_code == 201


def test_calendar_invite(client):
    b = book(client, free(client)[0]).json()
    r = client.get(f"/api/bookings/{b['id']}/invite.ics", params={"t": b["token"]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    text = r.text
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    assert "DTSTART:20261208T043000Z" in text and "DTEND:20261208T050000Z" in text
    assert "STATUS:CONFIRMED" in text and f"UID:{b['id']}@demo.aisentri" in text
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    unfolded = text.replace("\r\n ", "")
    assert f"booking.html?id={b['id']}" in unfolded


def test_admin(client):
    b = book(client, free(client)[0]).json()
    assert client.get("/api/admin/bookings").status_code == 401
    assert client.get("/api/admin/bookings", headers={"X-Admin-Key": "nope"}).status_code == 401
    key = {"X-Admin-Key": "test-admin-key"}
    rows = client.get("/api/admin/bookings", headers=key).json()["bookings"]
    assert len(rows) == 1 and rows[0]["email"] == "asha@example.com" and "token_hash" not in rows[0]
    assert rows[0]["interests"] == ["protection", "compliance"] and rows[0]["visitor_tz"] == "Europe/London"
    csv = client.get("/api/admin/bookings.csv", headers=key)
    assert csv.status_code == 200 and "attachment" in csv.headers["content-disposition"]
    lines = csv.text.lstrip("﻿").splitlines()
    assert lines[0].startswith("start (UTC),start (Asia/Kolkata),status") and "asha@example.com" in lines[1]
    assert client.post(f"/api/admin/bookings/{b['id']}/cancel", headers=key).json() == {"ok": True}
    assert client.get(f"/api/bookings/{b['id']}", params={"t": b["token"]}).json()["status"] == "cancelled"


def test_admin_key_guessing_is_slowed(client):
    for _ in range(10):
        assert client.get("/api/admin/bookings", headers={"X-Admin-Key": "guess"}).status_code == 401
    assert client.get("/api/admin/bookings", headers={"X-Admin-Key": "guess"}).status_code == 429


def test_admin_needs_a_key_configured(client, monkeypatch):
    monkeypatch.setattr(site, "settings", Settings.from_env(db_path=site.settings.db_path, admin_key=""))
    assert client.get("/api/admin/bookings", headers={"X-Admin-Key": ""}).status_code == 503


def test_booking_rate_limit(client, monkeypatch):
    monkeypatch.setattr(site, "book_limit", Throttle(2, 3600))
    slots = free(client)
    assert book(client, slots[0], email="a@example.com").status_code == 201
    assert book(client, slots[1], email="b@example.com").status_code == 201
    assert book(client, slots[2], email="c@example.com").status_code == 429


def test_database_refuses_a_second_live_booking(tmp_path):
    store = Store(str(tmp_path / "x.db"))
    fields = {"name": "A B", "email": "a@example.com", "company": "C", "team_size": "1-49"}
    b, _ = store.create("2026-12-08T04:30:00Z", fields)
    with pytest.raises(SlotTaken):
        store.create("2026-12-08T04:30:00Z", {**fields, "email": "z@example.com"})
    store.set_status(b["id"], "cancelled")
    store.create("2026-12-08T04:30:00Z", {**fields, "email": "z@example.com"})  # free again


def test_old_bookings_are_deleted(tmp_path):
    store = Store(str(tmp_path / "x.db"))
    fields = {"name": "A B", "email": "a@example.com", "company": "C", "team_size": "1-49"}
    store.create("2026-01-05T04:30:00Z", fields)
    store.create("2026-12-08T04:30:00Z", fields)
    assert store.purge(NOW - timedelta(days=180)) == 1
    assert [b["slot"] for b in store.all()] == ["2026-12-08T04:30:00Z"]


def test_slots_endpoint_reports_retention(client):
    data = client.get("/api/slots").json()
    assert data["keep_days"] == 180 and data["emails_on"] is False


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        pass

    def login(self, user, password):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


def test_email_notices(monkeypatch, tmp_path):
    FakeSMTP.sent = []
    monkeypatch.setattr(booking.smtplib, "SMTP", FakeSMTP)
    s = Settings.from_env(db_path=str(tmp_path / "x.db"), smtp_host="smtp.example.com", sales_email="sales@example.com",
                          meeting_link="https://meet.example.com/aisentri")
    store = Store(s.db_path)
    b, token = store.create("2026-12-08T04:30:00Z", {"name": "Asha Rao", "email": "asha@example.com", "company": "Example",
                                                     "team_size": "50-249", "visitor_tz": "Europe/London"})
    notify(b, s, "https://site.example/booking.html?id=x&t=y")
    notify(b, s, "https://site.example/booking.html?id=x&t=y", "moved")
    store.set_status(b["id"], "cancelled")
    notify(store.get(b["id"]), s, "https://site.example/#demo", "cancelled")
    booked, moved, cancelled = FakeSMTP.sent
    assert booked["To"] == "asha@example.com" and booked["Bcc"] == "sales@example.com"
    assert "04:30 GMT" in booked["Subject"]  # their own time zone (London)
    body = booked.get_body(("plain",)).get_content()
    assert "https://meet.example.com/aisentri" in body and "booking.html?id=x&t=y" in body
    invite_part = next(p for p in booked.iter_attachments() if p.get_content_type() == "text/calendar")
    assert "STATUS:CONFIRMED" in invite_part.get_content()
    assert moved["Subject"].startswith("Your AISentri demo has moved to")
    assert cancelled["Subject"] == "Your AISentri demo is cancelled"
    cancel_invite = next(p for p in cancelled.iter_attachments() if p.get_content_type() == "text/calendar")
    assert "STATUS:CANCELLED" in cancel_invite.get_content()


def test_notify_never_raises(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise OSError("no network")
    monkeypatch.setattr(booking, "urlopen", boom)
    monkeypatch.setattr(booking.smtplib, "SMTP", boom)
    s = Settings.from_env(db_path=str(tmp_path / "x.db"), smtp_host="smtp.example.com", webhook_url="https://hooks.example.com/x")
    b, _ = Store(s.db_path).create("2026-12-08T04:30:00Z", {"name": "A B", "email": "a@example.com", "company": "C", "team_size": "1-49"})
    notify(b, s, "https://site.example/x")  # logs, doesn't raise


def test_invite_escapes_text():
    s = Settings.from_env(db_path=":memory:", meeting_link="https://meet.example.com/a;b,c")
    b = {"id": "abc", "slot": "2026-12-08T04:30:00Z", "status": "booked", "created_at": "2026-12-07T03:00:00+00:00",
         "updated_at": "2026-12-07T03:00:00+00:00"}
    text = invite(b, s, "https://site.example/booking.html?id=abc&t=x").replace("\r\n ", "")
    assert "LOCATION:https://meet.example.com/a\\;b\\,c" in text


def test_pages_and_headers(client):
    home = client.get("/")
    assert home.status_code == 200 and "Book a demo" in home.text
    csp = home.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert client.get("/booking.html").status_code == 200
    assert client.get("/admin.html").status_code == 200
    missing = client.get("/no-such-page")
    assert missing.status_code == 404 and "This page isn't here" in missing.text
    api = client.get("/api/slots")
    assert api.headers["cache-control"] == "no-store"
    # Pages, styles and scripts are checked for a newer copy each time; images and fonts are kept for a week.
    assert home.headers["cache-control"] == "no-cache"
    assert client.get("/styles.css").headers["cache-control"] == "no-cache"
    assert client.get("/js/home.js").headers["cache-control"] == "no-cache"
    assert "max-age=604800" in client.get("/img/logo.svg").headers["cache-control"]
    assert client.get("/robots.txt").text.count("Disallow") == 3


def test_slot_key_round_trip():
    t = datetime(2026, 12, 8, 4, 30, tzinfo=timezone.utc)
    assert slot_key(t) == "2026-12-08T04:30:00Z" and booking.parse_slot(slot_key(t)) == t
