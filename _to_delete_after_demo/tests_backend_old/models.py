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

    service_type = Column(String(150), nullable=False)
    booking_date = Column(String(50), nullable=False)
    booking_time = Column(String(50), default="")
    dealer_name = Column(String(150), default="")

    status = Column(String(50), default="Booked")
    created_at = Column(DateTime, default=_utcnow)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)

    username = Column(String(100), unique=True, nullable=False)
    email = Column(String(150), unique=True, nullable=True)
    password = Column(String(255), nullable=False)

    full_name = Column(String(150), default="")
    role = Column(String(50), default="customer")

    created_at = Column(DateTime, default=_utcnow)