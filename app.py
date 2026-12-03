"""The AISentri website: the marketing pages in site/, and demo booking (see booking.py).

Run it from this folder:  uvicorn app:app --host 0.0.0.0 --port 8100   (settings: README.md)
"""
from __future__ import annotations

import csv
import hmac
import io
import os
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from booking import INTERESTS, TEAM_SIZES, EMAIL_RE, Settings, SlotTaken, Store, Throttle, candidate_slots, invite, notify, parse_slot

SITE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site")
settings = Settings.from_env()
store = Store(settings.db_path)
book_limit = Throttle(8, 3600)  # bookings per address per hour
admin_limit = Throttle(10, 900)  # wrong admin keys per address per 15 minutes

app = FastAPI(title="AISentri website", docs_url=None, redoc_url=None, openapi_url=None)

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    path = request.url.path
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    elif path.endswith((".jpg", ".png", ".svg", ".woff2", ".ico")):
        response.headers.setdefault("Cache-Control", "public, max-age=604800")
    else:
        # Pages, styles and scripts keep their names between versions, so browsers check for a newer copy each time.
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _address(request: Request) -> str:
    return request.client.host if request.client else ""


def _manage_url(request: Request, b: dict, token: str) -> str:
    base = settings.base_url or str(request.base_url).rstrip("/")
    return f"{base}/booking.html?id={b['id']}&t={token}"


_last_purge = [0.0]


def _tidy(now: datetime) -> None:
    """At most once an hour, delete bookings older than SITE_KEEP_DAYS (0 keeps them)."""
    if settings.keep_days > 0 and monotonic() - _last_purge[0] > 3600:
        _last_purge[0] = monotonic()
        store.purge(now - timedelta(days=settings.keep_days))


def _free(now: datetime) -> list[datetime]:
    _tidy(now)
    taken = store.taken()
    return [s for s in candidate_slots(settings, now) if s.strftime("%Y-%m-%dT%H:%M:00Z") not in taken]


def _public(b: dict) -> dict:
    start = parse_slot(b["slot"])
    return {"id": b["id"], "slot": b["slot"], "ends": (start + timedelta(minutes=settings.slot_minutes)).strftime("%Y-%m-%dT%H:%M:00Z"),
            "status": b["status"], "name": b["name"], "company": b["company"], "email": b["email"],
            "minutes": settings.slot_minutes, "meeting_link": settings.meeting_link or None, "past": start <= _now()}


@app.get("/api/slots")
def slots():
    """Free slots, grouped by day in the host's time zone (times are UTC)."""
    days: dict[str, list[str]] = {}
    for s in _free(_now()):
        days.setdefault(s.astimezone(settings.tz).date().isoformat(), []).append(s.strftime("%Y-%m-%dT%H:%M:00Z"))
    return {"host_timezone": str(settings.tz), "minutes": settings.slot_minutes,
            "days": [{"date": d, "slots": v} for d, v in days.items()],
            "team_sizes": TEAM_SIZES, "interests": INTERESTS, "contact": settings.sales_email,
            "keep_days": settings.keep_days, "emails_on": settings.emails_on}


class BookingIn(BaseModel):
    slot: str = Field(max_length=24)
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(max_length=200)
    company: str = Field(min_length=1, max_length=120)
    role: str = Field(default="", max_length=80)
    team_size: str = Field(max_length=12)
    interests: list[str] = Field(default=[], max_length=len(INTERESTS))
    notes: str = Field(default="", max_length=1000)
    tz: str = Field(default="", max_length=64)
    website: str = Field(default="", max_length=200)  # left empty by people; bots fill it in


def _valid_tz(name: str) -> str:
    try:
        ZoneInfo(name)
        return name
    except Exception:  # noqa: BLE001
        return ""


@app.post("/api/bookings", status_code=201)
def book(body: BookingIn, request: Request, background: BackgroundTasks):
    if body.website.strip():
        raise HTTPException(400, "Something went wrong. Please try again.")
    if not book_limit.allow(_address(request)):
        raise HTTPException(429, "Too many bookings from this network. Try again in an hour, or email us.")
    email = body.email.strip()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "That email address doesn't look right.")
    if body.team_size not in TEAM_SIZES:
        raise HTTPException(422, "Choose the size of your organization.")
    if any(i not in INTERESTS for i in body.interests):
        raise HTTPException(422, "Unknown topic.")
    offered = {s.strftime("%Y-%m-%dT%H:%M:00Z") for s in _free(_now())}
    if body.slot not in offered:
        raise HTTPException(409, {"code": "slot_taken", "message": "Sorry, that time was just taken or is no longer available. Please pick another."})
    if store.upcoming_for(email, _now()):
        raise HTTPException(409, {"code": "already_booked", "message": "This email already has a demo booked. Use the link in your confirmation to move it."})
    fields = {"name": body.name.strip(), "email": email, "company": body.company.strip(), "role": body.role.strip(),
              "team_size": body.team_size, "interests": list(dict.fromkeys(body.interests)), "notes": body.notes.strip(),
              "visitor_tz": _valid_tz(body.tz)}
    try:
        b, token = store.create(body.slot, fields)
    except SlotTaken:
        raise HTTPException(409, {"code": "slot_taken", "message": "Sorry, that time was just taken. Please pick another."})
    manage = _manage_url(request, b, token)
    background.add_task(notify, b, settings, manage)
    return {**_public(b), "token": token, "manage_url": manage, "emailed": settings.emails_on}


def _mine(bid: str, t: str) -> dict:
    b = store.check(bid, t)
    if b is None:
        raise HTTPException(404, "This booking link isn't valid. Check the link in your confirmation.")
    return b


@app.get("/api/bookings/{bid}")
def booking(bid: str, t: str = ""):
    return _public(_mine(bid, t))


@app.post("/api/bookings/{bid}/cancel")
def cancel(bid: str, request: Request, background: BackgroundTasks, t: str = ""):
    b = _mine(bid, t)
    if b["status"] == "booked":
        store.set_status(bid, "cancelled")
        b = store.get(bid)
        background.add_task(notify, b, settings, _manage_url(request, b, t), "cancelled")
    return _public(b)


class MoveIn(BaseModel):
    slot: str = Field(max_length=24)


@app.post("/api/bookings/{bid}/move")
def move(bid: str, body: MoveIn, request: Request, background: BackgroundTasks, t: str = ""):
    b = _mine(bid, t)
    if b["status"] != "booked":
        raise HTTPException(409, {"code": "cancelled", "message": "This booking was cancelled. Book a new time instead."})
    if body.slot not in {s.strftime("%Y-%m-%dT%H:%M:00Z") for s in _free(_now())}:
        raise HTTPException(409, {"code": "slot_taken", "message": "Sorry, that time was just taken or is no longer available. Please pick another."})
    try:
        store.move(bid, body.slot)
    except SlotTaken:
        raise HTTPException(409, {"code": "slot_taken", "message": "Sorry, that time was just taken. Please pick another."})
    b = store.get(bid)
    background.add_task(notify, b, settings, _manage_url(request, b, t), "moved")
    return _public(b)


@app.get("/api/bookings/{bid}/invite.ics")
def calendar(bid: str, request: Request, t: str = ""):
    b = _mine(bid, t)
    return Response(invite(b, settings, _manage_url(request, b, t)), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="aisentri-demo.ics"'})


def _admin(request: Request, key: Optional[str]) -> None:
    if not settings.admin_key:
        raise HTTPException(503, "Set SITE_ADMIN_KEY on the server to see bookings here.")
    address = _address(request)
    if not key or not hmac.compare_digest(key.encode(), settings.admin_key.encode()):
        if not admin_limit.allow(address):
            raise HTTPException(429, "Too many wrong keys. Wait 15 minutes.")
        raise HTTPException(401, "Wrong key.")


@app.get("/api/admin/bookings")
def admin_list(request: Request, x_admin_key: Optional[str] = Header(default=None)):
    _admin(request, x_admin_key)
    now = _now()
    rows = [{**b, "past": parse_slot(b["slot"]) <= now} for b in store.all()]
    for r in rows:
        r.pop("token_hash", None)
    return {"host_timezone": str(settings.tz), "bookings": rows}


@app.post("/api/admin/bookings/{bid}/cancel")
def admin_cancel(bid: str, request: Request, background: BackgroundTasks, x_admin_key: Optional[str] = Header(default=None)):
    _admin(request, x_admin_key)
    b = store.get(bid)
    if b is None:
        raise HTTPException(404, "Booking not found")
    if b["status"] == "booked":
        store.set_status(bid, "cancelled")
        # Their private link isn't known here (only its hash is kept), so the notice points to booking a new time.
        base = settings.base_url or str(request.base_url).rstrip("/")
        background.add_task(notify, store.get(bid), settings, f"{base}/#demo", "cancelled")
    return {"ok": True}


@app.get("/api/admin/bookings.csv")
def admin_csv(request: Request, x_admin_key: Optional[str] = Header(default=None)):
    _admin(request, x_admin_key)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["start (UTC)", f"start ({settings.tz})", "status", "name", "email", "company", "role", "team size", "interests", "notes", "booked at"])
    for b in store.all(5000):
        start = parse_slot(b["slot"])
        w.writerow([b["slot"], start.astimezone(settings.tz).strftime("%Y-%m-%d %H:%M"), b["status"], b["name"], b["email"], b["company"],
                    b["role"], b["team_size"], "; ".join(INTERESTS.get(i, i) for i in b["interests"]), b["notes"], b["created_at"]])
    return PlainTextResponse("﻿" + buf.getvalue(), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="aisentri-demo-bookings.csv"'})


@app.get("/api/health")
def health():
    return {"ok": True}


app.mount("/", StaticFiles(directory=SITE, html=True), name="site")
