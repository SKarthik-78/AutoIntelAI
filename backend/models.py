"""
backend/models.py
AutoIntel AI - SQLAlchemy Database Models
"""

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from backend.database import Base


def _utcnow() -> datetime:
    """Naive UTC timestamp (datetime.utcnow() is deprecated in Python 3.12)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)

    customer_name = Column(String(150), nullable=False)
    email = Column(String(150), nullable=False)
    phone = Column(String(30), nullable=False)
    city = Column(String(100), nullable=False)

    company = Column(String(100), nullable=False)
    vehicle_model = Column(String(150), nullable=False)

    vehicle_age = Column(Float, default=0)
    mileage = Column(Float, default=0)

    battery_health = Column(Float, default=0)
    engine_temperature = Column(Float, default=0)
    tire_pressure = Column(Float, default=0)
    brake_wear = Column(Float, default=0)
    fuel_efficiency = Column(Float, default=0)

    service_history = Column(String(100), default="No History")

    insurance = Column(String(50), default="Active")
    warranty = Column(String(50), default="Available")

    predicted_issue = Column(String(255), default="Not Predicted")
    risk_level = Column(String(50), default="Low")
    recommended_action = Column(Text, default="Regular maintenance recommended.")

    # Set by "Mark reviewed" on the Alerts page: the admin has looked at this alert.
    reviewed = Column(Boolean, default=False)

    created_at = Column(DateTime, default=_utcnow)


class Notification(Base):
    """A message an admin sent to a customer ("Notify customer" on the Alerts page)."""
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, nullable=False, index=True)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=_utcnow)


class Booking(Base):
    __tablename__ = "bookings"

    id = Column(Integer, primary_key=True, index=True)

    customer_name = Column(String(150), nullable=False)
    phone = Column(String(30), nullable=False)

    company = Column(String(100), default="")
    vehicle_model = Column(String(150), nullable=False)

    service_type = Column(String(400), nullable=False)   # may list several jobs joined by " + "
    booking_date = Column(String(50), nullable=False)
    booking_time = Column(String(50), default="")
    dealer_name = Column(String(150), default="")
    center_id = Column(Integer, nullable=True)       # the service centre chosen (service_centers.id)

    status = Column(String(50), default="Booked")
    reminder_sent = Column(Boolean, default=False)   # the "your service is coming up" reminder has been sent

    # The bill, filled in when an admin marks the booking "Serviced".
    labour_charge = Column(Float, default=0)
    parts_charge = Column(Float, default=0)
    discount = Column(Float, default=0)
    gst_percent = Column(Float, default=18)
    bill_notes = Column(Text, default="")
    serviced_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=_utcnow)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)

    username = Column(String(100), unique=True, nullable=False)
    email = Column(String(150), unique=True, nullable=True)
    password = Column(String(255), nullable=False)

    full_name = Column(String(150), default="")
    role = Column(String(50), default="customer")

    # Two-step login (backend/mfa.py). The secret is set during setup; mfa_enabled turns it on.
    mfa_secret = Column(String(64), default="")
    mfa_enabled = Column(Boolean, default=False)

    # Only for role "center_manager": the service centre this person runs (service_centers.id).
    center_id = Column(Integer, nullable=True)

    created_at = Column(DateTime, default=_utcnow)


class PasswordReset(Base):
    """A one-time "forgot password" code e-mailed to the account owner (only a hash is stored)."""
    __tablename__ = "password_resets"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    code_hash = Column(String(255), nullable=False)
    attempts = Column(Integer, default=0)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=_utcnow)


class Feedback(Base):
    """What a customer wrote about their vehicle or about a service (rating 1-5 + free text)."""
    __tablename__ = "feedback"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, nullable=False, index=True)   # the vehicle record it is about
    booking_id = Column(Integer, nullable=True, index=True)     # set for service feedback
    kind = Column(String(20), nullable=False, default="vehicle")  # "vehicle" | "service"
    rating = Column(Integer, nullable=False, default=3)
    comment = Column(Text, default="")
    author = Column(String(150), default="")
    customer_name = Column(String(150), default="")
    vehicle = Column(String(200), default="")
    service_type = Column(String(150), default="")
    created_at = Column(DateTime, default=_utcnow)


class Telemetry(Base):
    """One sensor reading sent by a vehicle (or a simulator) to POST /telemetry."""
    __tablename__ = "telemetry"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, nullable=False, index=True)
    battery_health = Column(Float, nullable=True)
    engine_temperature = Column(Float, nullable=True)
    tire_pressure = Column(Float, nullable=True)
    brake_wear = Column(Float, nullable=True)
    fuel_efficiency = Column(Float, nullable=True)
    mileage = Column(Float, nullable=True)
    risk_level = Column(String(50), default="Low")
    predicted_issue = Column(String(255), default="")
    source = Column(String(50), default="device")
    created_at = Column(DateTime, default=_utcnow, index=True)


class ServiceCenter(Base):
    """A workshop where customers can book a service. Admins can add, edit and switch centres off."""
    __tablename__ = "service_centers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    city = Column(String(100), nullable=False)
    area = Column(String(150), default="")          # locality, e.g. "Koramangala"
    address = Column(String(300), default="")
    phone = Column(String(30), default="")
    brands = Column(String(200), default="")        # comma separated; empty = every brand
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    active = Column(Boolean, default=True)
    capacity = Column(Integer, default=3)           # vehicles this centre can take in ONE time slot
    created_at = Column(DateTime, default=_utcnow)
