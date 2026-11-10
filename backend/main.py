"""
backend/main.py
AutoIntel AI - Main FastAPI Application
==============================================================
FIXED (this revision):
1. PUT /customers/{id} used the full "create" model, so every omitted
   field was overwritten with its default (battery -> 100, risk -> "",
   company -> "" ...). It now uses a separate all-optional update model
   and only applies the fields the client actually sent.
2. API endpoints had no authentication. /login now returns a signed,
   expiring bearer token (backend/security.py). Customer endpoints,
   GET /bookings and /report require a valid token; DELETE requires an
   admin. /register (public), /login, /predict, /chat and POST /booking
   stay open.
3. /report no longer returns a server filesystem path; it returns a
   filename plus a download URL served by GET /report/download/{name}.
4. Customer e-mail / phone are validated server-side.
5. POST /booking accepts an optional company and stores it.
6. Login rate-limiting: after MAX_LOGIN_ATTEMPTS failed logins for the
   same client+username within LOCKOUT_SECONDS, /login returns 429.
7. Record-level access control (this revision). Being logged in used to
   be enough to read, edit and report on EVERY customer, and to list every
   booking. Now (rules live in backend/access.py):
     * admin            -> everything, as before
     * any other account -> only customer records whose e-mail matches the
       e-mail on its own account, the bookings made with those records'
       phone numbers, and reports for those records. Anything else looks
       like "not found" (404) so ids can't be probed.
     * a non-admin creating a customer has the record's e-mail forced to
       their own; a non-admin cannot change a record's e-mail (that is the
       admin's account-linking tool).
   The role/e-mail are re-read from the database on every request (not
   trusted from the token), so demoting or deleting an account takes
   effect immediately instead of when its token expires.
Earlier fixes kept: /booking forwards phone + booking_time, /register
ignores any client-supplied role.
"""

import hmac
from contextlib import asynccontextmanager
import os
import re
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from starlette.concurrency import run_in_threadpool
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, field_validator, model_validator

from backend.access import (
    is_center_manager,
    filter_bookings,
    filter_customers,
    is_admin,
    norm_email,
    owns_customer,
    report_customer_id,
)
from backend.auth import (
    demo_customers, demo_enabled, demo_login, get_user, login_user, register_user,
    request_password_reset, reset_password,
)
from backend.booking import BOOKING_STATUSES, SlotFullError, book_service, get_bookings, update_booking_status
from backend.chatbot import ask_llm
from backend import metrics, scheduler, service_extras as extras, weekly_alerts
from backend.service_centers import bookings_per_center, create_manager, get_center, list_centers, list_managers, save_center
from backend.email_service import send_email_detailed
from backend.feedback import add_feedback, feedback_summary, get_feedback
from backend.notify_targets import (
    build_email,
    build_email_html,
    email_recipients,
    summarise,
)
from backend.config import REPORT_FOLDER, TOKEN_TTL_SECONDS
from backend.notifications import (
    create_notification,
    get_all_notifications,
    get_notification,
    get_notifications,
    mark_notification_read,
)
from backend.customer import (
    add_customer,
    delete_customer,
    get_customer,
    get_customers,
    update_customer,
)
from backend.database import init_db
from backend.prediction import explain_prediction, predict_vehicle_risk
from backend.report import generate_report
from backend.security import create_token, verify_token
from backend.utils import validate_email, validate_phone

# --------------------------------------------------
# App
# --------------------------------------------------
@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Start the automatic reminder loop with the API (it does nothing unless REMINDER_AUTO=1) and stop it with the API."""
    scheduler.start(_send_reminders_now)
    weekly_alerts.start(_send_weekly_now)          # does nothing unless WEEKLY_ALERT_AUTO=1
    try:
        yield
    finally:
        scheduler.stop()
        weekly_alerts.stop()


app = FastAPI(
    lifespan=_lifespan,
    title="AutoIntel AI API",
    description="AI-powered vehicle maintenance and customer management API",
    version="1.0.0",
)

init_db()


@app.middleware("http")
async def _versioned_paths_and_metrics(request: Request, call_next):
    """/api/v1/<anything> is the same as /<anything> (so a client can pin a version), and every request is counted
    for GET /metrics."""
    path = request.scope.get("path", "")
    if path == "/api/v1" or path.startswith("/api/v1/"):
        new_path = path[len("/api/v1"):] or "/"
        request.scope["path"] = new_path
        request.scope["raw_path"] = new_path.encode("utf-8")
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        metrics.observe(request.method, getattr(route, "path", None) or "(unmatched)", status, time.perf_counter() - started)


# --------------------------------------------------
# Login rate limiting (in-memory, per process)
# --------------------------------------------------
MAX_LOGIN_ATTEMPTS = int(os.getenv("MAX_LOGIN_ATTEMPTS", 5))
LOCKOUT_SECONDS = int(os.getenv("LOCKOUT_SECONDS", 900))

_failed_logins: Dict[str, List[float]] = defaultdict(list)
_failed_lock = threading.Lock()


def _login_key(request: Request, username: str) -> str:
    host = request.client.host if request.client else "unknown"
    return f"{host}|{(username or '').strip().lower()}"


def _recent_failures(key: str) -> List[float]:
    cutoff = time.monotonic() - LOCKOUT_SECONDS
    _failed_logins[key] = [t for t in _failed_logins[key] if t > cutoff]
    return _failed_logins[key]


# --------------------------------------------------
# Auth dependencies
# --------------------------------------------------
def current_user(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authentication required.")
    claims = verify_token(authorization[7:].strip())
    if claims is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    # Role and e-mail come from the database, not the token, so a demoted
    # or deleted account loses access immediately.
    account = get_user(claims["username"])
    if account is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    return {
        "username": account["username"],
        "role": account.get("role") or "customer",
        "email": account.get("email") or "",
        "center_id": account.get("center_id"),
    }


def staff_user(user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """An administrator, or a centre manager (who is limited to their own centre by the endpoint using this)."""
    if not (is_admin(user) or is_center_manager(user)):
        raise HTTPException(status_code=403, detail="Administrator or service-centre manager access required.")
    return user


def admin_user(user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user


def _owned_customer_or_404(customer_id: int, user: Dict[str, Any]) -> Dict[str, Any]:
    """The customer record if it exists AND the user may access it; otherwise
    404 either way, so a non-admin can't tell which ids exist."""
    customer = get_customer(customer_id)
    if customer is None or not owns_customer(user, customer):
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


# --------------------------------------------------
# Root
# --------------------------------------------------
@app.get("/")
def root():
    return {
        "message": "AutoIntel AI API is running",
        "status": "success",
        "docs": "/docs",
    }


# --------------------------------------------------
# Models
# --------------------------------------------------
def _check_email(value: Optional[str]) -> Optional[str]:
    if value is not None and not validate_email(value):
        raise ValueError("Invalid email address")
    return value


def _check_phone(value: Optional[str]) -> Optional[str]:
    if value is not None and not validate_phone(value):
        raise ValueError("Phone number must have 10-15 digits")
    return value


class Customer(BaseModel):
    customer_name: str
    email: str
    phone: str
    city: Optional[str] = ""
    company: Optional[str] = ""
    vehicle_model: Optional[str] = ""
    vehicle_age: Optional[int] = 0
    mileage: Optional[float] = 0
    battery_health: Optional[float] = 100
    engine_temperature: Optional[float] = 90
    tire_pressure: Optional[float] = 32
    brake_wear: Optional[float] = 0
    fuel_efficiency: Optional[float] = 0
    service_history: Optional[str] = ""
    insurance: Optional[str] = "Active"
    warranty: Optional[str] = "Available"
    predicted_issue: Optional[str] = ""
    risk_level: Optional[str] = ""
    recommended_action: Optional[str] = ""

    _v_email = field_validator("email")(_check_email)
    _v_phone = field_validator("phone")(_check_phone)


class CustomerUpdate(BaseModel):
    """Partial update: every field optional, only sent fields are applied."""
    customer_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    city: Optional[str] = None
    company: Optional[str] = None
    vehicle_model: Optional[str] = None
    vehicle_age: Optional[int] = None
    mileage: Optional[float] = None
    battery_health: Optional[float] = None
    engine_temperature: Optional[float] = None
    tire_pressure: Optional[float] = None
    brake_wear: Optional[float] = None
    fuel_efficiency: Optional[float] = None
    service_history: Optional[str] = None
    insurance: Optional[str] = None
    warranty: Optional[str] = None
    predicted_issue: Optional[str] = None
    risk_level: Optional[str] = None
    recommended_action: Optional[str] = None
    reviewed: Optional[bool] = None  # "Mark reviewed" / "Undo" on the Alerts page

    _v_email = field_validator("email")(_check_email)
    _v_phone = field_validator("phone")(_check_phone)


class PredictRequest(BaseModel):
    company: str
    vehicle_model: str
    vehicle_age: int
    mileage: float
    battery_health: float
    engine_temperature: float
    tire_pressure: float
    brake_wear: float
    fuel_efficiency: float
    service_history: str


class ChatRequest(BaseModel):
    question: str


class ServiceCenterIn(BaseModel):
    name: Optional[str] = None
    city: Optional[str] = None
    area: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    brands: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    active: Optional[bool] = None
    capacity: Optional[int] = None        # vehicles the centre can take in one time slot

    @field_validator("capacity")
    @classmethod
    def _check_capacity(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and not 1 <= value <= 50:
            raise ValueError("Capacity must be between 1 and 50 vehicles per time slot.")
        return value


class EstimateRequest(BaseModel):
    service_type: str
    risk_level: Optional[str] = "Low"


class CentersImport(BaseModel):
    csv: str


class ManagerIn(BaseModel):
    username: str
    email: str
    password: str
    full_name: Optional[str] = ""

    @field_validator("email")
    @classmethod
    def _check_manager_email(cls, value: str) -> str:
        return _check_email(value) or ""


class BookingRequest(BaseModel):
    customer_name: str
    phone: str
    vehicle_model: str
    service_type: str
    booking_date: str
    booking_time: str
    company: Optional[str] = ""
    center_id: Optional[int] = None      # the service centre chosen from GET /service-centers

    @field_validator("service_type")
    @classmethod
    def _check_service_type(cls, value: str) -> str:
        # one booking may cover several jobs: "AC service + Oil & filter change"
        value = (value or "").strip()
        if not value:
            raise ValueError("Choose at least one service.")
        if len(value) > 400:
            raise ValueError("That is too many services for one booking.")
        return value


class BookingStatusUpdate(BaseModel):
    status: str
    # The bill - only used together with status "Serviced".
    labour_charge: Optional[float] = None
    parts_charge: Optional[float] = None
    discount: Optional[float] = None
    gst_percent: Optional[float] = None
    notes: Optional[str] = None

    @field_validator("status")
    @classmethod
    def _check_status(cls, value: str) -> str:
        value = (value or "").strip().title()
        if value not in BOOKING_STATUSES:
            raise ValueError(f"Status must be one of: {', '.join(BOOKING_STATUSES)}.")
        return value

    @field_validator("labour_charge", "parts_charge", "discount")
    @classmethod
    def _check_amount(cls, value: Optional[float]) -> Optional[float]:
        if value is None:
            return value
        if not (0 <= value <= 10_000_000):
            raise ValueError("Amounts must be between 0 and 10,000,000.")
        return round(value, 2)

    @field_validator("gst_percent")
    @classmethod
    def _check_gst(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and not (0 <= value <= 100):
            raise ValueError("GST must be between 0 and 100 percent.")
        return value

    @field_validator("notes")
    @classmethod
    def _check_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if len(value) > 500:
            raise ValueError("Notes are too long (max 500 characters).")
        return value

    @model_validator(mode="after")
    def _discount_not_above_charges(self) -> "BookingStatusUpdate":
        if self.discount is not None:
            if self.discount > (self.labour_charge or 0) + (self.parts_charge or 0):
                raise ValueError("The discount cannot be more than labour + parts.")
        return self


class LoginRequest(BaseModel):
    username: str
    password: str
    otp: Optional[str] = None      # 6-digit code, only needed when the account has two-step login on


class RegisterRequest(BaseModel):
    username: str
    email: str
    password: str
    full_name: Optional[str] = ""
    role: Optional[str] = "customer"  # accepted for compatibility, ignored


class ForgotPasswordRequest(BaseModel):
    identifier: str  # username or e-mail


class ResetPasswordRequest(BaseModel):
    identifier: str
    code: str
    new_password: str


class FeedbackRequest(BaseModel):
    customer_id: int
    kind: str                      # "vehicle" | "service"
    rating: int
    comment: Optional[str] = ""
    booking_id: Optional[int] = None


class ReportRequest(BaseModel):
    customer_id: int


class NotificationCreate(BaseModel):
    customer_id: int
    message: str

    @field_validator("message")
    @classmethod
    def _check_message(cls, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError("Message must not be empty.")
        if len(value) > 2000:
            raise ValueError("Message is too long (max 2000 characters).")
        return value


# --------------------------------------------------
# Customer APIs (login required; admin = everything, others = own records;
# delete = admin only)
# --------------------------------------------------
@app.get("/customers")
def api_get_customers(user: Dict[str, Any] = Depends(current_user)):
    return filter_customers(user, get_customers())


@app.get("/customers/{customer_id}")
def api_get_customer(customer_id: int, user: Dict[str, Any] = Depends(current_user)):
    return _owned_customer_or_404(customer_id, user)


@app.post("/customers")
def api_add_customer(customer: Customer, user: Dict[str, Any] = Depends(current_user)):
    data = customer.model_dump()
    if not is_admin(user):
        if not user["email"]:
            raise HTTPException(
                status_code=403,
                detail="Add an e-mail address to your account before adding a vehicle.",
            )
        data["email"] = user["email"]  # a non-admin can only add records for themselves
    created = add_customer(data)
    return {"message": "Customer created successfully", "customer": created}


@app.put("/customers/{customer_id}")
def api_update_customer(
    customer_id: int, customer: CustomerUpdate, user: Dict[str, Any] = Depends(current_user)
):
    _owned_customer_or_404(customer_id, user)
    changes = customer.model_dump(exclude_unset=True)
    if (
        not is_admin(user)
        and "email" in changes
        and norm_email(changes["email"]) != norm_email(user["email"])
    ):
        raise HTTPException(
            status_code=403,
            detail="Only administrators can change which account a record belongs to.",
        )
    updated = update_customer(customer_id, changes)
    if updated is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return {"message": "Customer updated successfully", "customer": updated}


@app.delete("/customers/{customer_id}", dependencies=[Depends(admin_user)])
def api_delete_customer(customer_id: int):
    if not delete_customer(customer_id):
        raise HTTPException(status_code=404, detail="Customer not found")
    return {"message": "Customer deleted successfully"}


# --------------------------------------------------
# Prediction / Chat (open)
# --------------------------------------------------
@app.post("/predict")
def api_predict(data: PredictRequest):
    return predict_vehicle_risk(data.model_dump())


@app.post("/predict/explain")
def api_predict_explain(data: PredictRequest, user: Dict[str, Any] = Depends(current_user)):
    """The prediction and how much each reading drives the risk (Shapley values) - also used by the what-if simulator."""
    return explain_prediction(data.model_dump())


@app.get("/customers/{customer_id}/explain")
def api_customer_explain(customer_id: int, user: Dict[str, Any] = Depends(current_user)):
    """Why this vehicle has its risk level (yours; admin: any)."""
    c = _owned_customer_or_404(customer_id, user)
    keys = ("company", "vehicle_model", "vehicle_age", "mileage", "battery_health", "engine_temperature",
            "tire_pressure", "brake_wear", "fuel_efficiency", "service_history")
    return explain_prediction({k: c.get(k) for k in keys})


@app.post("/chat")
def api_chat(data: ChatRequest):
    answer = ask_llm(data.question)
    return {"question": data.question, "answer": answer, "assistant": "AutoIntel AI"}


# --------------------------------------------------
# Notifications ("Notify customer" on the Alerts page)
#   * only an admin can send one
#   * a customer can read / dismiss only their own
# --------------------------------------------------
@app.post("/notifications")
def api_create_notification(data: NotificationCreate, user: Dict[str, Any] = Depends(admin_user)):
    """Save the in-app notification, then e-mail it.
    "Saved" and "delivered" are different things, so the real delivery result of
    the e-mail is returned: {"to": ..., "sent": bool, "reason": "..."}.
    Recipients: the customer's own e-mail, or the addresses in NOTIFY_EMAIL_TO
    when it is set (see backend/notify_targets.py)."""
    customer = get_customer(data.customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    note = create_notification(data.customer_id, data.message)

    subject, body = build_email(customer, data.message)
    email_results = [
        (to, *send_email_detailed(to_email=to, subject=subject, message=body,
                                  html_message=build_email_html(customer, data.message)))
        for to in email_recipients(customer)
    ]
    result: Dict[str, Any] = {
        "message": "Notification saved",
        "notification": note,
        "email": summarise(email_results),
    }
    return result


@app.get("/notifications")
def api_list_notifications(limit: int = 200, user: Dict[str, Any] = Depends(admin_user)):
    """Admin overview of every notification that was sent, newest first."""
    return get_all_notifications(max(1, min(int(limit), 500)))


@app.get("/notifications/{customer_id}")
def api_get_notifications(customer_id: int, user: Dict[str, Any] = Depends(current_user)):
    _owned_customer_or_404(customer_id, user)
    return get_notifications(customer_id)


@app.put("/notifications/{notification_id}/read")
def api_mark_notification_read(notification_id: int, user: Dict[str, Any] = Depends(current_user)):
    note = get_notification(notification_id)
    if note is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    # 404 (not 403) if it belongs to someone else's record, so ids can't be probed
    _owned_customer_or_404(note["customer_id"], user)
    mark_notification_read(notification_id)
    return {"message": "Marked as read"}


# --------------------------------------------------
# Booking (creating is public; listing requires login and is scoped)
# --------------------------------------------------
@app.get("/service-centers")
def api_service_centers(city: str = "", company: str = ""):
    """Centres a customer can choose when booking (open: it holds no personal data). Filter by city and brand."""
    return list_centers(city=city, company=company)


@app.post("/service-centers")
def api_add_service_center(data: ServiceCenterIn, user: Dict[str, Any] = Depends(admin_user)):
    return {"message": "Service centre added", "center": save_center(data.model_dump(exclude_none=True))}


@app.put("/service-centers/{center_id}")
def api_update_service_center(center_id: int, data: ServiceCenterIn, user: Dict[str, Any] = Depends(admin_user)):
    saved = save_center(data.model_dump(exclude_none=True), center_id)
    if saved is None:
        raise HTTPException(status_code=404, detail="Service centre not found")
    return {"message": "Service centre saved", "center": saved}


@app.get("/service-centers/summary")
def api_service_center_summary(user: Dict[str, Any] = Depends(admin_user)):
    """Admin: how many vehicles are booked at each centre."""
    return bookings_per_center()


@app.get("/service-centers/nearest")
def api_nearest_centers(lat: Optional[float] = None, lon: Optional[float] = None, city: str = "",
                        company: str = "", limit: int = 5):
    """Centres nearest to a point (lat + lon) or to the middle of a city, with the distance in km. Open: no personal data."""
    centers = list_centers(company=company)
    if lat is None or lon is None:
        point = extras.city_point(centers, city) if city.strip() else None
        if point is None:
            raise HTTPException(status_code=400, detail="Give lat and lon, or the name of a city that has service centres.")
        lat, lon = point
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status_code=400, detail="lat must be -90..90 and lon -180..180.")
    return {"from": {"lat": lat, "lon": lon}, "centers": extras.nearest_centers(centers, lat, lon, limit)}


@app.get("/service-centers/{center_id}/slots")
def api_center_slots(center_id: int, date: str):
    """How many places are left in each time slot of a centre on a day (date=YYYY-MM-DD). Open."""
    try:
        slots = extras.slot_availability(center_id, date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if slots is None:
        raise HTTPException(status_code=404, detail="Service centre not found")
    return {"center_id": center_id, "date": date[:10], "slots": slots}


@app.post("/service-centers/import")
def api_import_centers(data: CentersImport, user: Dict[str, Any] = Depends(admin_user)):
    """Admin: add many centres from CSV text (header: name,city,area,address,phone,brands,latitude,longitude,capacity)."""
    try:
        return extras.import_centers_csv(data.csv)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/service-centers/import-template")
def api_import_template():
    return {"csv": extras.IMPORT_TEMPLATE}


@app.post("/booking/estimate")
def api_booking_estimate(data: EstimateRequest):
    """A price range for the chosen services, before booking. Open: it holds no personal data."""
    try:
        return extras.estimate_cost(data.service_type, data.risk_level or "Low")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/booking")
def api_booking(booking: BookingRequest, background: BackgroundTasks):
    dealer = "Authorized Service Center"
    if booking.center_id is not None:
        center = get_center(booking.center_id)
        if center is None or not center["active"]:
            raise HTTPException(status_code=400, detail="Please choose a service centre from the list.")
        dealer = center["label"]
    try:
        result = book_service(
            booking.customer_name,
            booking.phone,
            booking.vehicle_model,
            booking.company or "",
            booking.booking_date,
            booking.booking_time,
            booking.service_type,
            dealer,
            booking.center_id,
        )
    except SlotFullError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    out = _without_bill(result)

    def _confirm() -> None:   # runs AFTER the answer is sent: a slow mail server never delays or fails the booking
        try:
            centre = get_center(booking.center_id) if booking.center_id else None
            shown = {**result, "center_name": (centre or {}).get("name", ""), "center_address": (centre or {}).get("address", "")}
            customers = get_customers()
            extras.send_booking_confirmation(shown, customers, send_email_detailed, email_recipients)
        except Exception as exc:
            print(f"[booking] confirmation e-mail skipped: {exc}")

    background.add_task(_confirm)
    out_mail = "queued"
    return {"message": "Service booking created successfully", "result": out, "email": out_mail}


_BILL_FIELDS = ("labour_charge", "parts_charge", "discount", "gst_percent", "bill_notes")


def _without_bill(booking: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in booking.items() if k not in _BILL_FIELDS}


@app.get("/bookings")
def api_get_bookings(user: Dict[str, Any] = Depends(current_user)):
    rows = get_bookings()
    if is_admin(user):
        return rows
    # customers see only their own bookings - and, once serviced, their own bill (read-only)
    return filter_bookings(user, rows, get_customers())


@app.put("/bookings/{booking_id}/status")
def api_update_booking_status(
    booking_id: int, data: BookingStatusUpdate, user: Dict[str, Any] = Depends(staff_user)
):
    """Admin (any booking) or a centre manager (only bookings of their own centre): mark a booking "Serviced"
    (done, optionally with its bill) or back to "Booked" (still pending)."""
    if not is_admin(user):
        mine = {b["id"] for b in filter_bookings(user, get_bookings(), [])}
        if booking_id not in mine:
            raise HTTPException(status_code=404, detail="Booking not found")      # not theirs: same answer as "missing"
    bill = data.model_dump(exclude={"status"}, exclude_none=True) if data.status == "Serviced" else None
    before = next((b for b in get_bookings() if b["id"] == booking_id), None)
    booking = update_booking_status(booking_id, data.status, bill)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    out: Dict[str, Any] = {"message": f"Booking marked {booking['status']}", "booking": booking}
    # tell the customer once, when the booking turns from pending into Serviced (editing the bill later does not resend)
    if booking["status"] == "Serviced" and before is not None and str(before.get("status", "")).lower() != "serviced":
        try:
            centre = get_center(booking["center_id"]) if booking.get("center_id") else None
            shown = {**booking, "center_name": (centre or {}).get("name", ""), "center_address": (centre or {}).get("address", "")}
            out["customer_notice"] = extras.send_service_done(shown, get_customers(), send_email_detailed, create_notification, email_recipients)
        except Exception as exc:   # the booking is already saved; a notice problem must never undo it
            out["customer_notice"] = {"notified": False, "problem": f"could not notify: {exc}"}
    return out


@app.get("/bookings/export.csv")
def api_export_bookings(center_id: Optional[int] = None, status: str = "", date_from: str = "", date_to: str = "",
                        user: Dict[str, Any] = Depends(admin_user)):
    """Admin: the bookings as a CSV file (filter by centre, status and date range)."""
    try:
        text = extras.bookings_csv(get_bookings(), center_id, status, date_from, date_to)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return Response(content=text.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="bookings.csv"'})


@app.get("/reminders")
def api_reminders(days: int = 2, user: Dict[str, Any] = Depends(current_user)):
    """Bookings coming up in the next `days` days, and pending ones whose date has passed (your own; admin: all)."""
    rows = filter_bookings(user, get_bookings(), get_customers())
    if not is_admin(user):
        rows = [_without_bill(b) for b in rows]
    return extras.reminders_for(rows, days=max(0, min(days, 30)))


def _send_reminders_now() -> Dict[str, Any]:
    """One reminder run (used by the admin's button AND by the automatic scheduler)."""
    return extras.send_due_reminders(get_bookings(), get_customers(), send_email_detailed, create_notification,
                                     email_recipients)


@app.post("/reminders/send")
def api_send_reminders(user: Dict[str, Any] = Depends(admin_user)):
    """Admin: notify (in-app + e-mail) the customers whose booking is today or tomorrow. Each booking is reminded once."""
    return scheduler.run_locked(_send_reminders_now)


def _send_weekly_now() -> Dict[str, Any]:
    """One weekly-alert run (admin button AND the automatic weekly loop)."""
    return weekly_alerts.send_weekly_alerts(get_customers(), get_bookings(), get_all_notifications(50000),
                                            send_email_detailed, create_notification, email_recipients)


@app.get("/alerts/weekly/status")
def api_weekly_status(user: Dict[str, Any] = Depends(admin_user)):
    """Admin: is the weekly alert on (WEEKLY_ALERT_AUTO=1), settings, last run, who is due, and a sample message."""
    return {**weekly_alerts.status(), **weekly_alerts.preview(get_customers(), get_bookings(), get_all_notifications(50000))}


@app.post("/alerts/weekly/send")
def api_weekly_send(user: Dict[str, Any] = Depends(admin_user)):
    """Admin: send the weekly alert now to every customer that is due (nobody gets two inside 7 days)."""
    return weekly_alerts.run_locked(_send_weekly_now)


@app.get("/reminders/schedule")
def api_reminder_schedule(user: Dict[str, Any] = Depends(admin_user)):
    """Admin: is the automatic reminder loop on (REMINDER_AUTO=1), how often, and what its last run did."""
    return scheduler.status()


@app.get("/customers/{customer_id}/history")
def api_vehicle_history(customer_id: int, user: Dict[str, Any] = Depends(current_user)):
    """One vehicle's service history: visits, what was spent, sensor risk readings and feedback."""
    customer = _owned_customer_or_404(customer_id, user)
    history = extras.vehicle_history(customer, get_bookings())
    return history


@app.get("/service-suggestions")
def api_service_suggestions(user: Dict[str, Any] = Depends(current_user)):
    """Vehicles that should be booked in now (sensor readings / AI risk), without an open booking. Yours; admin: all."""
    customers = filter_customers(user, get_customers())
    return extras.service_suggestions(customers, get_bookings())


def _calendar_response(text: str, name: str) -> Response:
    return Response(content=text.encode("utf-8"), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/bookings/calendar.ics")
def api_calendar_all(user: Dict[str, Any] = Depends(current_user)):
    """Your upcoming (not yet serviced) bookings as a calendar file - opens in Google / Apple / Outlook calendar."""
    rows = filter_bookings(user, get_bookings(), get_customers())
    return _calendar_response(extras.bookings_ics(rows), "autointel-bookings.ics")


@app.get("/bookings/{booking_id}/calendar.ics")
def api_calendar_one(booking_id: int, user: Dict[str, Any] = Depends(current_user)):
    rows = filter_bookings(user, get_bookings(), get_customers())
    booking = next((b for b in rows if b["id"] == booking_id), None)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    return _calendar_response(extras.bookings_ics([booking], include_serviced=True), f"autointel-booking-{booking_id}.ics")


@app.get("/customers/{customer_id}/rul")
def api_vehicle_rul(customer_id: int, user: Dict[str, Any] = Depends(current_user)):
    """Estimated days left before each sensor reaches its failure level, from the trend of the vehicle's readings."""
    customer = _owned_customer_or_404(customer_id, user)
    return extras.estimate_rul(customer["id"])


@app.get("/customers/{customer_id}/cost-forecast")
def api_cost_forecast(customer_id: int, months: int = 12, user: Dict[str, Any] = Depends(current_user)):
    """Services this vehicle will need in the next months and what they will roughly cost (yours; admin: any)."""
    customer = _owned_customer_or_404(customer_id, user)
    return extras.cost_forecast(customer, months=months)


@app.get("/reminders/whatsapp")
def api_whatsapp_reminders(days: int = 2, user: Dict[str, Any] = Depends(admin_user)):
    """Admin: a ready-to-send WhatsApp link (wa.me, free) for every booking due in the next days."""
    return {"items": extras.whatsapp_reminders(get_bookings(), get_customers(), days=max(0, min(days, 30)))}


@app.post("/service-centers/{center_id}/manager")
def api_create_center_manager(center_id: int, data: ManagerIn, user: Dict[str, Any] = Depends(admin_user)):
    """Admin: create a login for the person who runs this service centre."""
    ok, msg = create_manager(center_id, data.username, data.email, data.password, data.full_name or "")
    if not ok:
        raise HTTPException(status_code=404 if msg == "Service centre not found." else 400, detail=msg)
    return {"message": msg}


@app.get("/service-centers/managers")
def api_list_center_managers(user: Dict[str, Any] = Depends(admin_user)):
    return list_managers()


@app.get("/centre/me")
def api_my_centre(user: Dict[str, Any] = Depends(current_user)):
    """For a centre manager: their centre and its booking counts."""
    if not is_center_manager(user):
        raise HTTPException(status_code=403, detail="Service-centre manager access required.")
    centre = get_center(user["center_id"])
    if centre is None:
        raise HTTPException(status_code=404, detail="Your service centre no longer exists.")
    rows = filter_bookings(user, get_bookings(), [])
    return {"center": centre, "bookings": len(rows),
            "pending": sum(1 for b in rows if str(b.get("status") or "Booked").lower() != "serviced")}


@app.get("/metrics")
def api_metrics(token: str = "", authorization: Optional[str] = Header(default=None)):
    """Prometheus-format metrics. Admin login, or ?token=<METRICS_TOKEN> when METRICS_TOKEN is set in .env."""
    wanted = os.getenv("METRICS_TOKEN", "").strip()
    allowed = bool(wanted) and hmac.compare_digest(token.encode(), wanted.encode())
    if not allowed:
        if not is_admin(current_user(authorization)):
            raise HTTPException(status_code=403, detail="Administrator access required.")
    bookings = get_bookings()
    gauges = {
        "autointel_customers_total": len(get_customers()),
        "autointel_bookings_total": len(bookings),
        "autointel_bookings_pending": sum(1 for b in bookings if str(b.get("status") or "Booked").lower() != "serviced"),
        "autointel_service_centers_total": len(list_centers(include_inactive=True)),
    }
    return Response(content=metrics.render(gauges), media_type="text/plain; version=0.0.4; charset=utf-8")


# --------------------------------------------------
# Authentication
# --------------------------------------------------
@app.post("/login")
def api_login(data: LoginRequest, request: Request):
    key = _login_key(request, data.username)
    with _failed_lock:
        if len(_recent_failures(key)) >= MAX_LOGIN_ATTEMPTS:
            raise HTTPException(
                status_code=429,
                detail="Too many failed login attempts. Please try again later.",
            )

    success, result = login_user(data.username, data.password, data.otp)
    if not success:
        if result == "MFA_REQUIRED":        # password was right: ask for the code, not counted as a failure
            raise HTTPException(status_code=401, detail="MFA_REQUIRED", headers={"X-MFA-Required": "1"})
        with _failed_lock:
            _failed_logins[key].append(time.monotonic())
        raise HTTPException(status_code=401, detail=str(result))

    with _failed_lock:
        _failed_logins.pop(key, None)
    token = create_token(result)
    return {
        "message": "Login successful",
        "token": token,
        "user": {**result, "token": token},
    }


# --------------------------------------------------
# Two-step login (authenticator app)
# --------------------------------------------------
class MfaCode(BaseModel):
    code: str


class MfaDisable(BaseModel):
    password: str
    code: str


@app.get("/auth/mfa/status")
def api_mfa_status(user: Dict[str, Any] = Depends(current_user)):
    from backend.mfa import is_enabled
    return {"enabled": is_enabled(user["username"])}


@app.post("/auth/mfa/setup")
def api_mfa_setup(user: Dict[str, Any] = Depends(current_user)):
    from backend.mfa import start_setup
    try:
        return start_setup(user["username"])
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.post("/auth/mfa/enable")
def api_mfa_enable(data: MfaCode, user: Dict[str, Any] = Depends(current_user)):
    from backend.mfa import enable
    if not enable(user["username"], data.code):
        raise HTTPException(status_code=400, detail="That code is not correct. Check the time on your phone and try again.")
    return {"enabled": True, "message": "Two-step login is now on."}


@app.post("/auth/mfa/disable")
def api_mfa_disable(data: MfaDisable, user: Dict[str, Any] = Depends(current_user)):
    from backend.mfa import disable
    ok, message = disable(user["username"], data.password, data.code)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"enabled": False, "message": message}


# --------------------------------------------------
# Live vehicle telemetry
#   POST /telemetry           an admin token, or the X-Device-Key header (DEVICE_API_KEY in .env)
#   GET  /telemetry/{id}      history of one vehicle (its owner or an admin)
#   GET  /telemetry           latest readings of all vehicles (admin)
#   WS   /ws/telemetry        every new reading, pushed live (admin, ?token=...)
# --------------------------------------------------
class TelemetryRequest(BaseModel):
    customer_id: int
    battery_health: Optional[float] = None
    engine_temperature: Optional[float] = None
    tire_pressure: Optional[float] = None
    brake_wear: Optional[float] = None
    fuel_efficiency: Optional[float] = None
    mileage: Optional[float] = None


class _LiveFeed:
    """The browsers / apps watching /ws/telemetry. New readings are pushed to all of them."""

    def __init__(self) -> None:
        self.clients: List[WebSocket] = []

    async def broadcast(self, event: Dict[str, Any]) -> None:
        for ws in list(self.clients):
            try:
                await ws.send_json(event)
            except Exception:
                if ws in self.clients:
                    self.clients.remove(ws)


live_feed = _LiveFeed()


def _device_key_ok(key: Optional[str]) -> bool:
    expected = os.getenv("DEVICE_API_KEY", "").strip()
    return bool(expected) and bool(key) and hmac.compare_digest(str(key), expected)


@app.post("/telemetry")
async def api_post_telemetry(
    data: TelemetryRequest,
    authorization: Optional[str] = Header(default=None),
    x_device_key: Optional[str] = Header(default=None),
):
    from starlette.concurrency import run_in_threadpool

    from backend.telemetry import ingest

    if _device_key_ok(x_device_key):
        source = "device"
    else:
        admin_user(current_user(authorization))      # raises 401 / 403 when not an administrator
        source = "admin"
    try:
        result = await run_in_threadpool(ingest, data.customer_id, data.model_dump(exclude={"customer_id"}), source)
    except LookupError:
        raise HTTPException(status_code=404, detail="Customer not found")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await live_feed.broadcast({"type": "telemetry", **result})
    return result


@app.get("/telemetry")
def api_latest_telemetry(limit: int = 50, user: Dict[str, Any] = Depends(admin_user)):
    from backend.telemetry import latest
    return latest(limit)


@app.get("/telemetry/{customer_id}/anomalies")
def api_customer_anomalies(customer_id: int, limit: int = 200, user: Dict[str, Any] = Depends(current_user)):
    from backend.telemetry import anomalies_for
    customer = get_customer(customer_id)
    if customer is None or not (is_admin(user) or owns_customer(user, customer)):
        raise HTTPException(status_code=404, detail="Customer not found")
    return anomalies_for(customer_id, limit)


@app.post("/auth/refresh")
def api_refresh_token(user: Dict[str, Any] = Depends(current_user)):
    """Swap a still-valid token for a fresh one (new expiry). The old token keeps working until it expires."""
    account = get_user(user["username"])
    if account is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    return {"token": create_token(account), "expires_in": TOKEN_TTL_SECONDS}


@app.get("/telemetry/{customer_id}")
def api_customer_telemetry(customer_id: int, limit: int = 100, user: Dict[str, Any] = Depends(current_user)):
    from backend.telemetry import history
    _owned_customer_or_404(customer_id, user)
    return history(customer_id, limit)


@app.websocket("/ws/telemetry")
async def ws_telemetry(websocket: WebSocket):
    claims = verify_token(websocket.query_params.get("token", ""))
    account = get_user(claims["username"]) if claims else None
    if account is None or not is_admin(account):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    live_feed.clients.append(websocket)
    try:
        while True:
            await websocket.receive_text()      # keep the connection open; the client may send pings
    except WebSocketDisconnect:
        pass
    finally:
        if websocket in live_feed.clients:
            live_feed.clients.remove(websocket)


@app.get("/demo-customers")
def api_demo_customers():
    """Customers that can be opened without a password. Empty unless DEMO_LOGIN=1 on the server."""
    return demo_customers() if demo_enabled() else []


class DemoLoginRequest(BaseModel):
    username: str


@app.post("/demo-login")
def api_demo_login(data: DemoLoginRequest):
    ok, result = demo_login(data.username[:150])
    if not ok:
        raise HTTPException(status_code=403, detail=str(result))
    token = create_token(result)
    return {"message": "Demo login", "token": token, "user": {**result, "token": token}}


@app.post("/register")
def api_register(data: RegisterRequest):
    # Never trust a client-supplied role on a public endpoint.
    success, result = register_user(
        data.username,
        data.email,
        data.password,
        data.full_name or "",
        "customer",
    )
    if not success:
        raise HTTPException(status_code=400, detail=str(result))
    return {"message": result}


@app.post("/forgot-password")
def api_forgot_password(data: ForgotPasswordRequest):
    _, message = request_password_reset(data.identifier[:150])
    return {"message": message}


@app.post("/reset-password")
def api_reset_password(data: ResetPasswordRequest):
    ok, message = reset_password(data.identifier[:150], data.code[:20], data.new_password)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message}


# --------------------------------------------------
# Customer feedback (about the vehicle / about a service)
# --------------------------------------------------
def _vehicle_label(customer: Dict[str, Any]) -> str:
    company = str(customer.get("company") or "").strip()
    model = str(customer.get("vehicle_model") or "").strip()
    first = re.split(r"[\s\-]+", company.lower())[0] if company else ""
    return model if first and model.lower().startswith(first) else f"{company} {model}".strip()


@app.post("/feedback")
def api_add_feedback(data: FeedbackRequest, user: Dict[str, Any] = Depends(current_user)):
    customer = _owned_customer_or_404(data.customer_id, user)     # only about your own vehicle
    booking = None
    if data.kind == "service":
        mine = filter_bookings(user, get_bookings(), get_customers())
        booking = next((b for b in mine if b["id"] == data.booking_id), None)
        if booking is None:
            raise HTTPException(status_code=404, detail="Booking not found")
        if str(booking.get("status", "")).lower() != "serviced":
            raise HTTPException(status_code=400, detail="You can review a service once it has been completed.")
    try:
        saved = add_feedback(
            customer_id=customer["id"], kind=data.kind, rating=data.rating, comment=data.comment or "",
            author=user.get("full_name") or user.get("username") or "",
            customer_name=customer.get("customer_name", ""),
            vehicle=_vehicle_label(customer),
            booking_id=data.booking_id, service_type=(booking or {}).get("service_type", ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"message": "Thank you for your feedback!", "feedback": saved}


@app.get("/feedback")
def api_get_feedback(limit: int = 3000, kind: Optional[str] = None, user: Dict[str, Any] = Depends(current_user)):
    if is_admin(user):
        return get_feedback(None, limit, kind)
    return get_feedback([c["id"] for c in filter_customers(user, get_customers())], limit, kind)


@app.get("/feedback/summary")
def api_feedback_summary(user: Dict[str, Any] = Depends(admin_user)):
    """Admin: totals, averages, unhappy count and the rating of every service centre (counted in the database)."""
    return feedback_summary()


# --------------------------------------------------
# Report
# --------------------------------------------------
@app.post("/report")
def api_report(data: ReportRequest, user: Dict[str, Any] = Depends(current_user)):
    customer = _owned_customer_or_404(data.customer_id, user)
    filename = Path(generate_report(customer)).name
    return {
        "message": "Report generated successfully",
        "filename": filename,
        "download_url": f"/report/download/{filename}",
    }


@app.get("/report/download/{filename}")
def api_download_report(filename: str, user: Dict[str, Any] = Depends(current_user)):
    # Block path traversal: only bare file names inside REPORT_FOLDER.
    if Path(filename).name != filename:
        raise HTTPException(status_code=400, detail="Invalid file name")
    path = (REPORT_FOLDER / filename).resolve()
    if REPORT_FOLDER.resolve() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Report not found")
    if not is_admin(user):
        # Report files are named report_customer_<id>_<timestamp>.<ext>;
        # a non-admin may only download reports of their own records.
        cid = report_customer_id(filename)
        owner = get_customer(cid) if cid is not None else None
        if owner is None or not owns_customer(user, owner):
            raise HTTPException(status_code=404, detail="Report not found")
    return FileResponse(str(path), filename=filename)


# --------------------------------------------------
# MLOps: re-train the prediction model (admin only)
# --------------------------------------------------
@app.get("/model/drift")
async def api_model_drift(user: Dict[str, Any] = Depends(admin_user)):
    """Admin: have the vehicles in use drifted away from the data the model was trained on? (PSI + KS test)"""
    from backend import drift
    return await run_in_threadpool(drift.drift_report)


@app.get("/model/comparison")
def api_model_comparison(user: Dict[str, Any] = Depends(admin_user)):
    """Admin: the last model-comparison table (made by  python tools/compare_models.py)."""
    import json
    from backend import retrain
    f = retrain.ROOT / "reports" / "model_comparison.json"
    if not f.exists():
        return {"available": False, "note": "No comparison yet. Run  python tools\\compare_models.py  once."}
    return {"available": True, **json.loads(f.read_text(encoding="utf-8"))}


@app.post("/model/retrain")
async def api_retrain_model(apply: bool = False, user: Dict[str, Any] = Depends(admin_user)):
    """Train on the dataset + labelled database rows. Dry run unless ?apply=true; a better model is
    promoted (old files backed up to model/versions/) and hot-reloaded."""
    from backend import prediction, retrain
    report = await run_in_threadpool(retrain.retrain, None, apply)
    if report.get("promoted"):
        prediction.reload_model()
    return report


@app.get("/model/versions")
def api_model_versions(user: Dict[str, Any] = Depends(admin_user)):
    from backend import retrain
    return {"versions": retrain.list_versions()}


@app.post("/model/rollback")
def api_model_rollback(version: Optional[str] = None, user: Dict[str, Any] = Depends(admin_user)):
    """Admin: restore an older saved model (default newest) and hot-reload it."""
    from backend import prediction, retrain
    try:
        result = retrain.rollback(version=version)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    prediction.reload_model()
    return result


@app.get("/model/status")
def api_model_status(user: Dict[str, Any] = Depends(admin_user)):
    import json as _json
    from backend import prediction, retrain
    report_file = retrain.MODEL_DIR / "retrain_report.json"
    last = None
    if report_file.exists():
        try:
            last = _json.loads(report_file.read_text(encoding="utf-8"))
        except Exception:
            last = None
    return {"model_loaded": prediction.model is not None,
            "model_type": type(prediction.model).__name__ if prediction.model is not None else None,
            "last_retrain": last}


# --------------------------------------------------
# OAuth 2.0 sign-in (Google / Microsoft) - active only when credentials are in .env (backend/oauth.py)
# --------------------------------------------------
@app.get("/auth/oauth/providers")
def api_oauth_providers():
    from backend import oauth
    return [{"id": k, "label": v["label"]} for k, v in oauth.providers().items()]


@app.get("/auth/oauth/{provider}/login")
def api_oauth_login(provider: str):
    from fastapi.responses import RedirectResponse
    from backend import oauth
    if provider not in oauth.providers():
        raise HTTPException(status_code=404, detail="This sign-in provider is not configured.")
    return RedirectResponse(oauth.authorize_url(provider))


@app.get("/auth/oauth/{provider}/callback")
async def api_oauth_callback(provider: str, code: str = "", state: str = "", error: str = ""):
    from urllib.parse import urlencode
    from fastapi.responses import RedirectResponse
    from starlette.concurrency import run_in_threadpool
    from backend import oauth

    def back(**params):
        return RedirectResponse(f"{oauth.frontend_url()}/?{urlencode(params)}")

    if provider not in oauth.providers():
        raise HTTPException(status_code=404, detail="This sign-in provider is not configured.")
    if error or not code:
        return back(oauth_error="Sign-in was cancelled.")
    if not oauth.check_state(state, provider):
        return back(oauth_error="Sign-in expired or was tampered with. Please try again.")
    try:
        profile = await run_in_threadpool(oauth.fetch_profile, provider, code)
        ok, user = await run_in_threadpool(oauth.login_or_create, profile["email"], profile["name"])
    except ValueError as exc:
        return back(oauth_error=str(exc))
    if not ok:
        return back(oauth_error=str(user))
    return back(oauth_token=create_token(user))


@app.get("/auth/me")
def api_me(user: Dict[str, Any] = Depends(current_user)):
    """Who the bearer token belongs to (used after an OAuth redirect)."""
    account = get_user(user["username"]) or {}
    return {k: account.get(k) for k in ("id", "username", "email", "full_name", "role")}
