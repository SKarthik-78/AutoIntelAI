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

import os
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, field_validator

from backend.access import (
    filter_bookings,
    filter_customers,
    is_admin,
    norm_email,
    owns_customer,
    report_customer_id,
)
from backend.auth import get_user, login_user, register_user
from backend.booking import book_service, get_bookings
from backend.chatbot import ask_llm
from backend.email_service import send_email_detailed
from backend.sms_service import send_sms_detailed
from backend.config import REPORT_FOLDER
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
from backend.prediction import predict_vehicle_risk
from backend.report import generate_report
from backend.security import create_token, verify_token
from backend.utils import validate_email, validate_phone

# --------------------------------------------------
# App
# --------------------------------------------------
app = FastAPI(
    title="AutoIntel AI API",
    description="AI-powered vehicle maintenance and customer management API",
    version="1.0.0",
)

init_db()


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
    }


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


class BookingRequest(BaseModel):
    customer_name: str
    phone: str
    vehicle_model: str
    service_type: str
    booking_date: str
    booking_time: str
    company: Optional[str] = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str
    email: str
    password: str
    full_name: Optional[str] = ""
    role: Optional[str] = "customer"  # accepted for compatibility, ignored


class ReportRequest(BaseModel):
    customer_id: int


class NotificationCreate(BaseModel):
    customer_id: int
    message: str
    send_sms: bool = False  # also text the customer (needs Twilio)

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
    """Save the in-app notification, then e-mail (and optionally text) the customer.
    "Saved" and "delivered" are different things, so the real delivery result of
    each channel is returned: {"sent": bool, "reason": "..."}."""
    customer = get_customer(data.customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    note = create_notification(data.customer_id, data.message)

    email_to = (customer.get("email") or "").strip()
    if email_to:
        sent, reason = send_email_detailed(
            to_email=email_to, subject="AutoIntel AI - Vehicle Alert", message=data.message
        )
    else:
        sent, reason = False, "this customer has no e-mail address."
    result: Dict[str, Any] = {
        "message": "Notification saved",
        "notification": note,
        "email": {"to": email_to, "sent": sent, "reason": reason},
    }

    if data.send_sms:
        sms_sent, sms_reason = send_sms_detailed(customer.get("phone") or "", data.message)
        result["sms"] = {"to": customer.get("phone") or "", "sent": sms_sent, "reason": sms_reason}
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
@app.post("/booking")
def api_booking(booking: BookingRequest):
    result = book_service(
        booking.customer_name,
        booking.phone,
        booking.vehicle_model,
        booking.company or "",
        booking.booking_date,
        booking.booking_time,
        booking.service_type,
        "Authorized Service Center",
    )
    return {"message": "Service booking created successfully", "result": result}


@app.get("/bookings")
def api_get_bookings(user: Dict[str, Any] = Depends(current_user)):
    rows = get_bookings()
    if is_admin(user):
        return rows
    return filter_bookings(user, rows, get_customers())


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

    success, result = login_user(data.username, data.password)
    if not success:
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
