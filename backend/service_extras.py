"""AutoIntel AI - extra service-booking features.

Everything here is plain functions that the API (backend/main.py) calls; the dashboard only talks to the API.

    nearest_centers      distance from a point / a city to every service centre, nearest first
    slot_availability    how many places are left in each time slot of a centre on a day
    estimate_cost        a price range for the chosen services before the customer books
    center_ratings       average star rating of each centre (from the customers' service feedback)
    reminders_for        bookings that are coming up soon (or overdue)
    send_due_reminders   e-mail + in-app reminder for bookings due today / tomorrow (once per booking)
    send_booking_confirmation   e-mail after a booking is made
    vehicle_history      one vehicle's visits, spending, risk readings and feedback
    bookings_csv         the admin's bookings export
    import_centers_csv   bulk-add service centres from a CSV text
    service_suggestions  vehicles that should be booked in now (from their sensor readings and AI risk level)

Nothing here ever raises into the booking flow: e-mail problems are reported, not thrown.
"""
from __future__ import annotations

import csv
import io
import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from backend.access import _phone_key
from backend.database import SessionLocal
from backend.models import Booking, Feedback, ServiceCenter, Telemetry, _utcnow

BOOKING_SLOTS = ["09:00 AM", "10:00 AM", "11:00 AM", "12:00 PM", "02:00 PM", "03:00 PM", "04:00 PM", "05:00 PM"]
DEFAULT_CAPACITY = 3
GST_PERCENT = 18.0


# ==========================================================
# Nearest centre
# ==========================================================
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def city_point(centers: Iterable[Dict[str, Any]], city: str) -> Optional[Tuple[float, float]]:
    """The middle of a city, taken from its centres' own coordinates (None when the city has no mapped centre)."""
    want = str(city or "").strip().lower()
    pts = [(c["latitude"], c["longitude"]) for c in centers
           if str(c.get("city", "")).lower() == want and c.get("latitude") is not None and c.get("longitude") is not None]
    if not pts:
        return None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def nearest_centers(centers: List[Dict[str, Any]], lat: float, lon: float, limit: int = 5) -> List[Dict[str, Any]]:
    """Copies of the centres with `distance_km`, nearest first. Centres without coordinates are left out."""
    out = []
    for c in centers:
        if c.get("latitude") is None or c.get("longitude") is None:
            continue
        row = dict(c)
        row["distance_km"] = round(haversine_km(lat, lon, float(c["latitude"]), float(c["longitude"])), 1)
        out.append(row)
    out.sort(key=lambda r: (r["distance_km"], str(r.get("name", ""))))
    return out[: max(1, min(int(limit or 5), 50))]


# ==========================================================
# Slots and capacity
# ==========================================================
def _valid_day(value: str) -> str:
    try:
        return datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ValueError("The date must look like 2026-12-31.")


def slot_availability(center_id: int, day: str) -> Optional[List[Dict[str, Any]]]:
    """[{time, booked, capacity, left}] for every slot of the day, or None when the centre does not exist."""
    day = _valid_day(day)
    db = SessionLocal()
    try:
        centre = db.query(ServiceCenter).filter(ServiceCenter.id == center_id).first()
        if centre is None:
            return None
        cap = int(centre.capacity or DEFAULT_CAPACITY)
        rows = (db.query(Booking.booking_time)
                .filter(Booking.center_id == center_id, Booking.booking_date == day, Booking.status != "Serviced").all())
        used: Dict[str, int] = {}
        for (t,) in rows:
            used[str(t or "")] = used.get(str(t or ""), 0) + 1
        return [{"time": t, "booked": used.get(t, 0), "capacity": cap, "left": max(0, cap - used.get(t, 0))}
                for t in BOOKING_SLOTS]
    finally:
        db.close()


# ==========================================================
# Cost estimate (a guide, not a quote - the real bill is made by the workshop)
# ==========================================================
# service: (labour, typical parts). Labour matches the starting values of the bill form (frontend/invoice.py).
SERVICE_PRICES: Dict[str, Tuple[int, int]] = {
    "General service": (1500, 1200),
    "Oil & filter change": (800, 1500),
    "Brake inspection / repair": (1200, 2500),
    "Battery check / replacement": (300, 4500),
    "Tire service & alignment": (900, 1800),
    "Engine / cooling system check": (1000, 1500),
    "AC service": (1200, 800),
    "Full vehicle inspection": (1000, 0),
    "Other": (0, 0),
}
_RISK_PARTS_FACTOR = {"low": 1.0, "medium": 1.2, "high": 1.5}


def estimate_cost(service_type: str, risk_level: str = "Low") -> Dict[str, Any]:
    """Price range for the chosen services ("A + B"). The low end is labour + 60% of typical parts; the high end is
    labour + typical parts raised for a medium / high risk vehicle. GST is added on top."""
    names = [p.strip() for p in str(service_type or "").split("+") if p.strip()]
    if not names:
        raise ValueError("Choose at least one service.")
    items, labour, parts = [], 0, 0
    for name in names:
        lab, prt = SERVICE_PRICES.get(name, (0, 0))
        items.append({"service": name, "labour": lab, "parts": prt, "known": name in SERVICE_PRICES})
        labour += lab
        parts += prt
    factor = _RISK_PARTS_FACTOR.get(str(risk_level or "low").strip().lower(), 1.0)
    low = labour + round(parts * 0.6)
    high = labour + round(parts * factor)
    gst = lambda x: round(x * (1 + GST_PERCENT / 100), 2)  # noqa: E731
    return {
        "items": items, "labour": labour, "parts": parts, "risk_level": str(risk_level or "Low").title(),
        "subtotal_low": low, "subtotal_high": high, "gst_percent": GST_PERCENT,
        "total_low": gst(low), "total_high": gst(high),
        "note": "An estimate only. The final bill is made by the service centre after the work is done.",
    }


# ==========================================================
# Centre ratings (from the existing "service feedback")
# ==========================================================
def center_ratings() -> Dict[int, Tuple[float, int]]:
    """{center_id: (average rating, number of ratings)} for centres that have at least one service rating."""
    db = SessionLocal()
    try:
        rows = (db.query(Booking.center_id, Feedback.rating)
                .join(Feedback, Feedback.booking_id == Booking.id)
                .filter(Feedback.kind == "service", Booking.center_id.isnot(None)).all())
        acc: Dict[int, List[int]] = {}
        for cid, rating in rows:
            acc.setdefault(int(cid), []).append(int(rating))
        return {cid: (round(sum(v) / len(v), 1), len(v)) for cid, v in acc.items()}
    finally:
        db.close()


# ==========================================================
# Reminders
# ==========================================================
def _day(value: Any) -> Optional[date]:
    try:
        return datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _is_pending(b: Dict[str, Any]) -> bool:
    return str(b.get("status") or "Booked").strip().lower() != "serviced"


def reminders_for(bookings: Iterable[Dict[str, Any]], today: Optional[date] = None, days: int = 2) -> Dict[str, List[Dict[str, Any]]]:
    """{"due": [...], "overdue": [...]} - pending bookings within `days` days (incl. today), and pending ones in the past.
    Each row gets `days_until` (negative when overdue)."""
    today = today or date.today()
    due, overdue = [], []
    for b in bookings:
        d = _day(b.get("booking_date"))
        if d is None or not _is_pending(b):
            continue
        row = dict(b)
        row["days_until"] = (d - today).days
        if d < today:
            overdue.append(row)
        elif d <= today + timedelta(days=max(0, days)):
            due.append(row)
    due.sort(key=lambda r: (r["days_until"], str(r.get("booking_time", ""))))
    overdue.sort(key=lambda r: r["days_until"])
    return {"due": due, "overdue": overdue}


def match_customer(booking: Dict[str, Any], customers: Iterable[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The vehicle record a booking belongs to: same phone, preferring the same vehicle model."""
    key = _phone_key(booking.get("phone"))
    if not key:
        return None
    same_phone = [c for c in customers if _phone_key(c.get("phone")) == key]
    for c in same_phone:
        if str(c.get("vehicle_model", "")).strip().lower() == str(booking.get("vehicle_model", "")).strip().lower():
            return c
    return same_phone[0] if same_phone else None


def _when_text(b: Dict[str, Any]) -> str:
    d = _day(b.get("booking_date"))
    day = d.strftime("%A, %d %B %Y") if d else str(b.get("booking_date", ""))
    return f"{day} at {b.get('booking_time', '')}".strip()


def _where_text(b: Dict[str, Any]) -> str:
    name = b.get("center_name") or b.get("dealer_name") or "your service centre"
    addr = b.get("center_address")
    return f"{name}" + (f", {addr}" if addr else "")


def send_due_reminders(
    bookings: List[Dict[str, Any]], customers: List[Dict[str, Any]],
    send: Callable[..., Tuple[bool, str]], create_note: Callable[[int, str], Any],
    recipients: Callable[[Dict[str, Any]], List[str]], today: Optional[date] = None, within_days: int = 1,
) -> Dict[str, Any]:
    """In-app notification + e-mail for every pending booking due today/tomorrow that has not been reminded yet.
    A booking is reminded once (Booking.reminder_sent)."""
    today = today or date.today()
    due = [b for b in reminders_for(bookings, today, within_days)["due"] if not b.get("reminder_sent")]
    reminded, emails_ok, details = 0, 0, []
    db = SessionLocal()
    try:
        for b in due:
            cust = match_customer(b, customers)
            text = (f"Reminder: your {b.get('service_type', 'service')} for {b.get('vehicle_model', 'your vehicle')} is booked for "
                    f"{_when_text(b)} at {_where_text(b)}. Booking #{b.get('id')}.")
            if cust is not None:
                try:
                    create_note(int(cust["id"]), text)
                except Exception as exc:  # a failed note must not stop the other reminders
                    details.append({"booking_id": b["id"], "problem": f"in-app notification failed: {exc}"})
            sent_to = []
            for to in (recipients(cust) if cust is not None else []):
                try:
                    ok, why = send(to_email=to, subject=f"AutoIntel AI - service reminder (booking #{b.get('id')})", message=text)
                except Exception as exc:
                    ok, why = False, str(exc)
                sent_to.append({"to": to, "sent": bool(ok), "reason": why})
                emails_ok += 1 if ok else 0
            row = db.query(Booking).filter(Booking.id == b["id"]).first()
            if row is not None:
                row.reminder_sent = True
            reminded += 1
            details.append({"booking_id": b["id"], "customer": (cust or {}).get("customer_name", b.get("customer_name", "")),
                            "when": _when_text(b), "emails": sent_to})
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return {"due": len(due), "reminded": reminded, "emails_sent": emails_ok, "details": details}


def next_service_date(booking: Dict[str, Any], customer: Optional[Dict[str, Any]], today: Optional[date] = None) -> Tuple[date, str]:
    """When this vehicle is next due: the service's km OR month interval, whichever comes first (like the cost forecast)."""
    today = today or date.today()
    km, mo = _SERVICE_CYCLE.get(str(booking.get("service_type") or ""), _SERVICE_CYCLE["General service"])
    mileage, age = _num((customer or {}).get("mileage")), _num((customer or {}).get("vehicle_age"))
    kmpm = mileage / (age * 12) if mileage > 0 and age > 0 else 1000.0
    kmpm = max(300.0, min(4000.0, kmpm))
    months = max(1, min(mo, math.ceil(km / kmpm)))
    return today + timedelta(days=round(months * 30.44)), f"{km:,} km or {mo} months, whichever is first"


def service_done_text(booking: Dict[str, Any], customer: Optional[Dict[str, Any]], today: Optional[date] = None) -> str:
    """The "your vehicle is ready" message: what was done, the bill, the next service date."""
    name = str((customer or {}).get("customer_name") or booking.get("customer_name") or "").strip()
    vehicle = booking.get("vehicle_model") or "your vehicle"
    lines = [f"Hello{(' ' + name) if name else ''}, your {vehicle} has been serviced and is ready for pickup.",
             f"Service: {booking.get('service_type', 'Service')} (booking #{booking.get('id')}) at {_where_text(booking)}."]
    if any(booking.get(k) for k in ("labour_charge", "parts_charge")):
        lines.append(f"Bill: Rs {bill_total(booking):,.2f} including GST. You can download the invoice from your AutoIntel AI account.")
    due, rule = next_service_date(booking, customer, today)
    lines.append(f"Next service due around {due.strftime('%d %B %Y')} ({rule}).")
    lines.append("Thank you - AutoIntel AI")
    return " ".join(lines)


def send_service_done(
    booking: Dict[str, Any], customers: List[Dict[str, Any]], send: Callable[..., Tuple[bool, str]],
    create_note: Callable[[int, str], Any], recipients: Callable[[Dict[str, Any]], List[str]],
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """In-app notification + e-mail + a ready WhatsApp link once a booking is marked Serviced. Never raises."""
    out: Dict[str, Any] = {"text": "", "notified": False, "emails": [], "whatsapp": ""}
    try:
        cust = match_customer(booking, customers)
        text = service_done_text(booking, cust, today)
        out["text"] = text
        out["whatsapp"] = whatsapp_link(booking.get("phone") or (cust or {}).get("phone"), text)
        if cust is None:
            return out
        try:
            create_note(int(cust["id"]), text)
            out["notified"] = True
        except Exception as exc:
            out["problem"] = f"in-app notification failed: {exc}"
        for to in recipients(cust):
            try:
                ok, why = send(to_email=to, subject=f"AutoIntel AI - your vehicle is ready (booking #{booking.get('id')})", message=text)
            except Exception as exc:
                ok, why = False, str(exc)
            out["emails"].append({"to": to, "sent": bool(ok), "reason": why})
    except Exception as exc:
        out["problem"] = f"could not notify: {exc}"
    return out


def send_booking_confirmation(
    booking: Dict[str, Any], customers: List[Dict[str, Any]], send: Callable[..., Tuple[bool, str]],
    recipients: Callable[[Dict[str, Any]], List[str]],
) -> Optional[Dict[str, Any]]:
    """Best-effort confirmation e-mail. Returns {"to", "sent", "reason"} or None when there is nobody to write to.
    Never raises."""
    try:
        cust = match_customer(booking, customers)
        if cust is None:
            return None
        to_list = recipients(cust)
        if not to_list:
            return None
        text = (f"Hello {cust.get('customer_name', '')},\n\nYour service booking #{booking.get('id')} is confirmed.\n"
                f"Vehicle : {booking.get('vehicle_model', '')}\nService : {booking.get('service_type', '')}\n"
                f"When    : {_when_text(booking)}\nWhere   : {_where_text(booking)}\n\nThank you - AutoIntel AI")
        results = []
        for to in to_list:
            ok, why = send(to_email=to, subject=f"AutoIntel AI - booking #{booking.get('id')} confirmed", message=text)
            results.append({"to": to, "sent": bool(ok), "reason": why})
        return results[0] if len(results) == 1 else {"to": ", ".join(r["to"] for r in results),
                                                     "sent": all(r["sent"] for r in results),
                                                     "reason": "; ".join(r["reason"] for r in results)}
    except Exception as exc:
        return {"to": "", "sent": False, "reason": f"could not send: {exc}"}


# ==========================================================
# Vehicle history
# ==========================================================
def bill_total(b: Dict[str, Any]) -> float:
    base = max(0.0, float(b.get("labour_charge") or 0) + float(b.get("parts_charge") or 0) - float(b.get("discount") or 0))
    gst = b.get("gst_percent")
    gst = 18.0 if gst is None else float(gst)
    return round(base * (1 + gst / 100), 2)


def vehicle_history(customer: Dict[str, Any], bookings: Iterable[Dict[str, Any]], limit_readings: int = 40) -> Dict[str, Any]:
    """Everything about one vehicle in one answer: its bookings (newest first), what was spent, risk readings, feedback."""
    key = _phone_key(customer.get("phone"))
    model = str(customer.get("vehicle_model", "")).strip().lower()
    mine = [b for b in bookings if key and _phone_key(b.get("phone")) == key
            and str(b.get("vehicle_model", "")).strip().lower() == model]
    mine.sort(key=lambda b: (str(b.get("booking_date", "")), int(b.get("id") or 0)), reverse=True)
    serviced = [b for b in mine if not _is_pending(b)]
    for b in mine:
        b["total"] = bill_total(b) if not _is_pending(b) and (b.get("labour_charge") or b.get("parts_charge")) else None
    db = SessionLocal()
    try:
        tel = (db.query(Telemetry).filter(Telemetry.customer_id == customer["id"])
               .order_by(Telemetry.id.desc()).limit(max(1, min(limit_readings, 200))).all())
        readings = [{"at": t.created_at.isoformat() if t.created_at else None, "risk_level": t.risk_level or "",
                     "battery_health": t.battery_health, "brake_wear": t.brake_wear,
                     "engine_temperature": t.engine_temperature, "tire_pressure": t.tire_pressure}
                    for t in reversed(tel)]
        fb = (db.query(Feedback).filter(Feedback.customer_id == customer["id"]).order_by(Feedback.id.desc()).limit(50).all())
        feedback = [{"kind": f.kind, "rating": f.rating, "comment": f.comment or "", "booking_id": f.booking_id,
                     "at": f.created_at.isoformat() if f.created_at else None} for f in fb]
    finally:
        db.close()
    last = serviced[0] if serviced else None
    return {
        "customer_id": customer["id"], "vehicle": customer.get("vehicle_model", ""),
        "visits": len(mine), "serviced": len(serviced),
        "pending": len(mine) - len(serviced),
        "total_spent": round(sum(bill_total(b) for b in serviced), 2),
        "last_service_date": (last or {}).get("booking_date"),
        "bookings": mine, "readings": readings, "feedback": feedback,
    }


# ==========================================================
# CSV export of bookings (admin)
# ==========================================================
CSV_COLUMNS = ["id", "booking_date", "booking_time", "customer_name", "phone", "company", "vehicle_model",
               "service_type", "status", "center_name", "center_city", "center_address",
               "labour_charge", "parts_charge", "discount", "gst_percent", "total", "serviced_at"]


def _safe_cell(value: Any) -> Any:
    """Stops a spreadsheet from running text that starts with = + - @ as a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def bookings_csv(rows: Iterable[Dict[str, Any]], center_id: Optional[int] = None, status: str = "",
                 date_from: str = "", date_to: str = "") -> str:
    """CSV text (with a BOM so Excel shows rupee signs and accents correctly)."""
    status = (status or "").strip().lower()
    f_from = _day(date_from) if date_from else None
    f_to = _day(date_to) if date_to else None
    if date_from and f_from is None or date_to and f_to is None:
        raise ValueError("Dates must look like 2026-12-31.")
    out = io.StringIO()
    out.write("﻿")
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    for b in rows:
        if center_id is not None and b.get("center_id") != center_id:
            continue
        if status and str(b.get("status") or "Booked").strip().lower() != status:
            continue
        d = _day(b.get("booking_date"))
        if f_from and (d is None or d < f_from):
            continue
        if f_to and (d is None or d > f_to):
            continue
        rec = dict(b)
        rec["total"] = bill_total(b) if not _is_pending(b) and (b.get("labour_charge") or b.get("parts_charge")) else ""
        w.writerow([_safe_cell(rec.get(c, "") if rec.get(c) is not None else "") for c in CSV_COLUMNS])
    return out.getvalue()


# ==========================================================
# CSV import of service centres (admin)
# ==========================================================
_MAX_IMPORT_ROWS = 2000
_MAX_IMPORT_CHARS = 1_000_000
IMPORT_TEMPLATE = "name,city,area,address,phone,brands,latitude,longitude,capacity\r\n" \
                  "Example Motors Koramangala,Bengaluru,Koramangala,\"80 Feet Road, Koramangala\",+91 80 1234 5678,,12.9352,77.6245,3\r\n"


def import_centers_csv(text: str) -> Dict[str, Any]:
    """Add the centres in a CSV. Needs the columns `name` and `city`; the others are optional. A centre that already
    exists (same name in the same city) is skipped. Returns {"added", "skipped", "errors": [...]}; bad rows are
    reported with their line number and never stop the good ones."""
    from backend.service_centers import save_center

    text = (text or "").lstrip("﻿")
    if not text.strip():
        raise ValueError("The file is empty.")
    if len(text) > _MAX_IMPORT_CHARS:
        raise ValueError("The file is too large (limit about 1 MB).")
    reader = csv.DictReader(io.StringIO(text))
    fields = [re.sub(r"\s+", "_", (f or "").strip().lower()) for f in (reader.fieldnames or [])]
    if "name" not in fields or "city" not in fields:
        raise ValueError("The first line must be a header that includes at least: name, city.")
    reader.fieldnames = fields

    db = SessionLocal()
    try:
        have = {(str(n).strip().lower(), str(c).strip().lower()) for n, c in db.query(ServiceCenter.name, ServiceCenter.city).all()}
    finally:
        db.close()

    added, skipped, errors = 0, 0, []
    for line, row in enumerate(reader, start=2):
        if line - 1 > _MAX_IMPORT_ROWS:
            errors.append(f"Stopped after {_MAX_IMPORT_ROWS} rows.")
            break
        get = lambda k: (row.get(k) or "").strip()  # noqa: E731
        if not any(get(k) for k in fields):
            continue
        name, city = get("name"), get("city")
        if not name or not city:
            errors.append(f"Line {line}: name and city are required.")
            continue
        if len(name) > 150 or len(city) > 100:
            errors.append(f"Line {line}: name or city is too long.")
            continue
        data: Dict[str, Any] = {"name": name, "city": city, "area": get("area")[:150], "address": get("address")[:300],
                                "phone": get("phone")[:30], "brands": get("brands")[:200]}
        try:
            for key, lo, hi in (("latitude", -90, 90), ("longitude", -180, 180)):
                if get(key):
                    v = float(get(key))
                    if not lo <= v <= hi:
                        raise ValueError(key)
                    data[key] = v
            if bool(get("latitude")) != bool(get("longitude")):
                raise ValueError("latitude and longitude go together")
            if get("capacity"):
                cap = int(float(get("capacity")))
                if not 1 <= cap <= 50:
                    raise ValueError("capacity")
                data["capacity"] = cap
        except ValueError as exc:
            errors.append(f"Line {line}: {exc} is not a valid value.")
            continue
        key = (name.lower(), city.lower())
        if key in have:
            skipped += 1
            continue
        save_center(data)
        have.add(key)
        added += 1
    return {"added": added, "skipped": skipped, "errors": errors[:50]}


# ==========================================================
# "Book a service now" suggestions (predictive maintenance)
# ==========================================================
def _n(value: Any) -> Optional[float]:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None            # 0 / empty means "no reading"


def service_suggestions(customers: Iterable[Dict[str, Any]], bookings: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Vehicles that should be serviced soon and do not have an open booking, most urgent first.
    Thresholds follow backend/prediction.py: battery < 70 (< 40 critical), brake wear > 50 (> 80), engine > 100 (> 110) C,
    tyre pressure outside 28-36 PSI, plus an AI risk level of High / Medium."""
    pending = [b for b in bookings if _is_pending(b)]
    out = []
    for c in customers:
        reasons: List[Tuple[int, str, str]] = []       # (severity, text, service)
        bat, brk, eng, tyre = (_n(c.get("battery_health")), _n(c.get("brake_wear")),
                               _n(c.get("engine_temperature")), _n(c.get("tire_pressure")))
        if bat is not None and bat < 70:
            reasons.append((2 if bat < 40 else 1, f"Battery health is {bat:g}%", "Battery check / replacement"))
        if brk is not None and brk > 50:
            reasons.append((2 if brk > 80 else 1, f"Brake wear is {brk:g}%", "Brake inspection / repair"))
        if eng is not None and eng > 100:
            reasons.append((2 if eng > 110 else 1, f"Engine temperature is {eng:g} C", "Engine / cooling system check"))
        if tyre is not None and not 28 <= tyre <= 36:
            reasons.append((1, f"Tyre pressure is {tyre:g} PSI (normal 28-36)", "Tire service & alignment"))
        risk = str(c.get("risk_level") or "").strip().title()
        if risk == "High":
            reasons.append((2, "AI risk level is High", "Full vehicle inspection"))
        elif risk == "Medium" and not reasons:
            reasons.append((1, "AI risk level is Medium", "General service"))
        if not reasons:
            continue
        if match_open_booking(c, pending):
            continue
        reasons.sort(key=lambda r: -r[0])
        services = list(dict.fromkeys(r[2] for r in reasons))[:4]
        out.append({
            "customer_id": c.get("id"), "customer_name": c.get("customer_name", ""), "vehicle": c.get("vehicle_model", ""),
            "city": c.get("city", ""), "risk_level": risk or "Low", "urgency": "Urgent" if reasons[0][0] == 2 else "Soon",
            "reasons": [r[1] for r in reasons], "suggested_services": services,
        })
    out.sort(key=lambda r: (r["urgency"] != "Urgent", str(r["customer_name"])))
    return out


def match_open_booking(customer: Dict[str, Any], pending_bookings: Iterable[Dict[str, Any]]) -> bool:
    key = _phone_key(customer.get("phone"))
    model = str(customer.get("vehicle_model", "")).strip().lower()
    return bool(key) and any(_phone_key(b.get("phone")) == key and str(b.get("vehicle_model", "")).strip().lower() == model
                             for b in pending_bookings)


# ==========================================================
# Calendar file (.ics) - works with Google Calendar, Apple Calendar, Outlook
# ==========================================================
def _ics_escape(text: Any) -> str:
    return (str(text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def _ics_fold(line: str) -> str:
    """RFC 5545: lines are at most 75 octets; longer ones continue on the next line after one space."""
    raw, out = line.encode("utf-8"), []
    while len(raw) > 75:
        cut = 75
        while cut > 0 and (raw[cut] & 0xC0) == 0x80:      # never split a multi-byte character
            cut -= 1
        out.append(raw[:cut].decode("utf-8"))
        raw = b" " + raw[cut:]
    out.append(raw.decode("utf-8"))
    return "\r\n".join(out)


def _slot_time(text: Any) -> Tuple[int, int]:
    for fmt in ("%I:%M %p", "%H:%M", "%I %p"):
        try:
            t = datetime.strptime(str(text or "").strip().upper(), fmt)
            return t.hour, t.minute
        except ValueError:
            continue
    return 9, 0


def bookings_ics(bookings: Iterable[Dict[str, Any]], include_serviced: bool = False) -> str:
    """An iCalendar file with one 1-hour event per booking (and a reminder 1 day before). Times are 'floating'
    (shown at the same clock time wherever the phone is), which is right for an appointment at a workshop."""
    stamp = _utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AutoIntel AI//Service bookings//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:AutoIntel AI service bookings"]
    for b in bookings:
        d = _day(b.get("booking_date"))
        if d is None or (not include_serviced and not _is_pending(b)):
            continue
        h, m = _slot_time(b.get("booking_time"))
        start = datetime(d.year, d.month, d.day, h, m)
        end = start + timedelta(hours=1)
        title = f"Vehicle service: {b.get('service_type', '')}".strip()
        where = _where_text(b)
        desc = f"Booking #{b.get('id')} - {b.get('vehicle_model', '')} - {b.get('service_type', '')}"
        lines += ["BEGIN:VEVENT", f"UID:booking-{b.get('id')}@autointel.ai", f"DTSTAMP:{stamp}",
                  f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{end:%Y%m%dT%H%M%S}",
                  f"SUMMARY:{_ics_escape(title)}", f"LOCATION:{_ics_escape(where)}", f"DESCRIPTION:{_ics_escape(desc)}",
                  "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_escape('Service tomorrow: ' + title)}",
                  "TRIGGER:-P1D", "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(x) for x in lines) + "\r\n"


# ==========================================================
# Remaining useful life - a TREND estimate (straight-line fit), not a trained model
# ==========================================================
# metric: (failure level, direction the value moves when it gets worse)
RUL_LIMITS = {
    "battery_health": (40.0, -1),
    "brake_wear": (80.0, +1),
    "engine_temperature": (110.0, +1),
    "tire_pressure": (28.0, -1),
}
_RUL_MAX_DAYS = 3650


def estimate_rul(customer_id: int, min_readings: int = 3, min_span_hours: float = 1.0) -> Dict[str, Any]:
    """For every sensor, how many days are left before it reaches its failure level if it keeps changing at the same
    pace. Needs at least `min_readings` readings that span `min_span_hours`; otherwise says so instead of guessing."""
    db = SessionLocal()
    try:
        rows = (db.query(Telemetry).filter(Telemetry.customer_id == customer_id).order_by(Telemetry.id.desc()).limit(500).all())
    finally:
        db.close()
    rows = [r for r in reversed(rows) if r.created_at is not None]
    out: Dict[str, Any] = {"customer_id": customer_id, "readings": len(rows), "metrics": {}, "soonest": None,
                           "method": "Straight-line trend of the sensor readings, with a 90% range (earliest to latest day) from the fit. An estimate to plan maintenance, not a guarantee."}
    if len(rows) < min_readings:
        out["note"] = f"Not enough readings yet ({len(rows)} of {min_readings} needed)."
        return out
    t0 = rows[0].created_at
    span_h = (rows[-1].created_at - t0).total_seconds() / 3600
    if span_h < min_span_hours:
        out["note"] = "The readings are too close together in time to see a trend."
        return out
    import numpy as np
    for name, (limit, worse) in RUL_LIMITS.items():
        pts = [((r.created_at - t0).total_seconds() / 86400.0, float(getattr(r, name))) for r in rows if getattr(r, name) is not None]
        if len(pts) < min_readings:
            continue
        x = np.array([p[0] for p in pts])
        y = np.array([p[1] for p in pts])
        if float(x.max() - x.min()) <= 0:
            continue
        slope, intercept = np.polyfit(x, y, 1)
        # 90% range of the slope (standard error of the fit): the fast end gives the earliest day, the slow end the latest
        slope_fast = slope_slow = float(slope)
        r2 = None
        try:
            from scipy import stats
            fit = stats.linregress(x, y)
            if len(x) > 2 and np.isfinite(fit.stderr):
                half = float(stats.t.ppf(0.95, len(x) - 2) * fit.stderr)
                slope_fast, slope_slow = (float(slope) + half * worse, float(slope) - half * worse)
            r2 = float(fit.rvalue ** 2) if np.isfinite(fit.rvalue) else None
        except Exception:
            pass
        current = float(slope * x.max() + intercept)          # the fitted value now (smooths out one noisy reading)
        beyond = (current - limit) * worse >= 0
        moving_worse = slope * worse > 1e-9
        if beyond:
            days, state = 0.0, "past the limit"
        elif not moving_worse:
            days, state = None, "stable or improving"
        else:
            days = min(_RUL_MAX_DAYS, max(0.0, (limit - current) / slope))
            state = "getting worse"
        def days_at(rate: float) -> Optional[float]:
            if beyond:
                return 0.0
            if rate * worse <= 1e-9:
                return None                       # at this end of the range the reading would never get there
            return round(min(_RUL_MAX_DAYS, max(0.0, (limit - current) / rate)), 1)

        out["metrics"][name] = {"current": round(current, 1), "limit": limit, "change_per_day": round(float(slope), 3),
                                "days_left": None if days is None else round(days, 1), "state": state,
                                "days_left_earliest": days_at(slope_fast) if days is not None else None,
                                "days_left_latest": days_at(slope_slow) if days is not None else None,
                                "fit_quality": None if r2 is None else round(r2, 2)}
    dated = [(m["days_left"], n) for n, m in out["metrics"].items() if m["days_left"] is not None]
    if dated:
        days, name = min(dated)
        out["soonest"] = {"metric": name, "days_left": days}
    if not out["metrics"]:
        out["note"] = "No usable sensor readings."
    return out


# ==========================================================
# WhatsApp message links - a FREE replacement for SMS (wa.me opens WhatsApp with the text typed in; the admin presses send)
# ==========================================================
def whatsapp_number(phone: Any) -> str:
    """Digits for a wa.me link (country code included), or '' when the number cannot be used.
    10 digits -> +91 added; 0 + 10 digits -> +91; 12-15 digits are taken as they are."""
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 10:
        return "91" + digits
    if len(digits) == 11 and digits.startswith("0"):
        return "91" + digits[1:]
    if 12 <= len(digits) <= 15:
        return digits
    return ""


def whatsapp_link(phone: Any, text: str) -> str:
    """https://wa.me/<number>?text=<message>, or '' when there is no usable number."""
    from urllib.parse import quote
    number = whatsapp_number(phone)
    return f"https://wa.me/{number}?text={quote(str(text or '').strip(), safe='')}" if number else ""


def whatsapp_reminders(bookings: List[Dict[str, Any]], customers: List[Dict[str, Any]],
                       today: Optional[date] = None, days: int = 2) -> List[Dict[str, Any]]:
    """One ready-to-send WhatsApp link for every pending booking due in the next `days` days."""
    rows = []
    for b in reminders_for(bookings, today, days)["due"]:
        cust = match_customer(b, customers)
        phone = b.get("phone") or (cust or {}).get("phone")
        text = (f"Reminder from AutoIntel AI: your {b.get('service_type', 'service')} for {b.get('vehicle_model', 'your vehicle')} "
                f"is booked for {_when_text(b)} at {_where_text(b)}. Booking #{b.get('id')}.")
        rows.append({"booking_id": b["id"], "customer": (cust or {}).get("customer_name", b.get("customer_name", "")),
                     "phone": str(phone or ""), "when": _when_text(b), "text": text, "link": whatsapp_link(phone, text)})
    return rows


# ==========================================================
# 12-month maintenance cost forecast (a planning guide, not a quote)
# ==========================================================
# service: (every N km, every N months)
_SERVICE_CYCLE: Dict[str, Tuple[int, int]] = {
    "Oil & filter change": (10000, 6),
    "General service": (15000, 12),
    "Tire service & alignment": (20000, 12),
    "Brake inspection / repair": (25000, 12),
    "Engine / cooling system check": (30000, 24),
    "AC service": (30000, 12),
}


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def cost_forecast(customer: Dict[str, Any], months: int = 12, today: Optional[date] = None) -> Dict[str, Any]:
    """Which services this vehicle will need in the next `months` months and roughly what they cost (GST included).
    Distance per month comes from mileage / age (limited to 300-4000 km, 1000 when unknown). A service falls due after
    its km OR month interval, whichever is first; a worn part (readings) is planned for month 1."""
    months = max(1, min(int(months or 12), 24))
    today = today or date.today()
    mileage, age = _num(customer.get("mileage")), _num(customer.get("vehicle_age"))
    kmpm = mileage / (age * 12) if mileage > 0 and age > 0 else 1000.0
    kmpm = max(300.0, min(4000.0, kmpm))

    first_due: Dict[str, int] = {}
    for name, (km, mo) in _SERVICE_CYCLE.items():
        every = max(1, min(mo, math.ceil(km / kmpm)))
        first_due[name] = every
    every_months = dict(first_due)
    urgent = {}
    if _num(customer.get("brake_wear")) >= 70:
        urgent["Brake inspection / repair"] = f"brake wear is {_num(customer.get('brake_wear')):g}%"
    if 0 < _num(customer.get("battery_health"), 100) < 50:
        urgent["Battery check / replacement"] = f"battery health is {_num(customer.get('battery_health')):g}%"
    if _num(customer.get("engine_temperature")) > 105:
        urgent["Engine / cooling system check"] = f"engine temperature is {_num(customer.get('engine_temperature')):g} C"
    tyre = _num(customer.get("tire_pressure"))
    if tyre and not 28 <= tyre <= 36:
        urgent["Tire service & alignment"] = f"tyre pressure is {tyre:g} PSI"
    for name in urgent:
        first_due[name] = 1
        every_months.setdefault(name, 36 if name == "Battery check / replacement" else 12)

    plan: Dict[int, List[str]] = {m: [] for m in range(1, months + 1)}
    for name, start in first_due.items():
        m = start
        while m <= months:
            plan[m].append(name)
            m += every_months[name]
    rows, total = [], 0.0
    for m in range(1, months + 1):
        names = plan[m]
        if not names:
            continue
        labour = sum(SERVICE_PRICES.get(n, (0, 0))[0] for n in names)
        parts = sum(SERVICE_PRICES.get(n, (0, 0))[1] for n in names)
        cost = round((labour + parts) * (1 + GST_PERCENT / 100), 2)
        total += cost
        month_start = date(today.year + (today.month - 1 + m - 1) // 12, (today.month - 1 + m - 1) % 12 + 1, 1)
        rows.append({"month": m, "label": month_start.strftime("%b %Y"), "services": names, "cost": cost})
    by_service: Dict[str, float] = {}
    for r in rows:
        for n in r["services"]:
            lab, prt = SERVICE_PRICES.get(n, (0, 0))
            by_service[n] = round(by_service.get(n, 0.0) + (lab + prt) * (1 + GST_PERCENT / 100), 2)
    return {"months": months, "km_per_month": round(kmpm), "plan": rows, "total": round(total, 2),
            "monthly_average": round(total / months, 2), "by_service": by_service,
            "urgent": [{"service": n, "reason": why} for n, why in urgent.items()],
            "note": ("A planning guide from typical prices (GST included) and standard service intervals - the workshop's "
                     "bill can differ. Distance per month is estimated from mileage and vehicle age.")}
