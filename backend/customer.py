"""
backend/customer.py
AutoIntel AI - Customer CRUD (SQLAlchemy ORM)
"""

import re
import secrets
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import Customer, Notification, User


def _to_dict(customer: Customer) -> Dict[str, Any]:
    return {
        "id": customer.id,
        "customer_name": customer.customer_name,
        "email": customer.email,
        "phone": customer.phone,
        "city": customer.city,
        "company": customer.company,
        "vehicle_model": customer.vehicle_model,
        "vehicle_age": customer.vehicle_age,
        "mileage": customer.mileage,
        "battery_health": customer.battery_health,
        "engine_temperature": customer.engine_temperature,
        "tire_pressure": customer.tire_pressure,
        "brake_wear": customer.brake_wear,
        "fuel_efficiency": customer.fuel_efficiency,
        "service_history": customer.service_history,
        "insurance": customer.insurance,
        "warranty": customer.warranty,
        "predicted_issue": customer.predicted_issue,
        "risk_level": customer.risk_level,
        "recommended_action": customer.recommended_action,
        "reviewed": bool(customer.reviewed),
        "created_at": customer.created_at.isoformat() if customer.created_at else None,
    }


def _ensure_login_account(db: Session, customer: Customer) -> Optional[User]:
    """Make sure a customer-role login exists for this customer's e-mail.

    Returns the existing or newly created User (added to `db`, caller commits),
    or None when the customer has no e-mail. New accounts get a random password
    the customer must reset with "Forgot password"."""
    import bcrypt
    from sqlalchemy import func

    email = (customer.email or "").strip()
    if not email:
        return None
    existing = db.query(User).filter(func.lower(User.email) == email.lower()).first()
    if existing is not None:
        return existing

    base = re.sub(r"[^a-z0-9_]+", "_", (customer.customer_name or email.split("@")[0]).strip().lower()).strip("_") or "customer"
    username, n = base, 1
    while db.query(User).filter(User.username == username).first() is not None:
        n += 1
        username = f"{base}_{n}"

    password = bcrypt.hashpw(secrets.token_urlsafe(12).encode(), bcrypt.gensalt()).decode()
    user = User(username=username, email=email, password=password,
                full_name=customer.customer_name or "", role="customer")
    db.add(user)
    db.flush()
    return user


def add_customer(data: Dict[str, Any]) -> Dict[str, Any]:
    db: Session = SessionLocal()
    try:
        customer = Customer(
            customer_name=data.get("customer_name", ""),
            email=data.get("email", ""),
            phone=data.get("phone") or "N/A",
            city=data.get("city") or "",
            company=data.get("company") or "",
            vehicle_model=data.get("vehicle_model") or "",
            vehicle_age=data.get("vehicle_age", 0),
            mileage=data.get("mileage", 0),
            battery_health=data.get("battery_health", 0),
            engine_temperature=data.get("engine_temperature", 0),
            tire_pressure=data.get("tire_pressure", 0),
            brake_wear=data.get("brake_wear", 0),
            fuel_efficiency=data.get("fuel_efficiency", 0),
            service_history=data.get("service_history") or "No History",
            insurance=data.get("insurance") or "Active",
            warranty=data.get("warranty") or "Available",
            predicted_issue=data.get("predicted_issue") or "Not Predicted",
            risk_level=data.get("risk_level") or "Low",
            recommended_action=data.get(
                "recommended_action", "Regular maintenance recommended."
            ),
        )

        db.add(customer)
        db.commit()
        db.refresh(customer)
        return _to_dict(customer)

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


def get_customers() -> List[Dict[str, Any]]:
    db: Session = SessionLocal()
    try:
        customers = db.query(Customer).order_by(Customer.id.asc()).all()
        return [_to_dict(c) for c in customers]
    finally:
        db.close()


def get_customer(customer_id: int) -> Optional[Dict[str, Any]]:
    db: Session = SessionLocal()
    try:
        customer = db.query(Customer).filter(Customer.id == customer_id).first()
        if customer is None:
            return None
        return _to_dict(customer)
    finally:
        db.close()


def update_customer(
    customer_id: int, data: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    db: Session = SessionLocal()
    try:
        customer = db.query(Customer).filter(Customer.id == customer_id).first()
        if customer is None:
            return None

        for field in (
            "customer_name", "email", "phone", "city", "company",
            "vehicle_model", "vehicle_age", "mileage", "battery_health",
            "engine_temperature", "tire_pressure", "brake_wear",
            "fuel_efficiency", "service_history", "insurance", "warranty",
            "predicted_issue", "risk_level", "recommended_action",
        ):
            if field in data and data[field] is not None:
                value = data[field]
                if field == "phone" and not str(value).strip():
                    value = "N/A"  # same convention as add_customer()
                setattr(customer, field, value)

        # "Mark reviewed" / "Undo" on the Alerts page
        if data.get("reviewed") is not None:
            customer.reviewed = bool(data["reviewed"])

        db.commit()
        db.refresh(customer)
        return _to_dict(customer)

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


def delete_customer(customer_id: int) -> bool:
    db: Session = SessionLocal()
    try:
        customer = db.query(Customer).filter(Customer.id == customer_id).first()
        if customer is None:
            return False

        # a deleted customer's notifications would otherwise be left orphaned
        db.query(Notification).filter(Notification.customer_id == customer_id).delete()
        db.delete(customer)
        db.commit()
        return True

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()