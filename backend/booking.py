"""
backend/booking.py
AutoIntel AI - Service Booking
==============================================================
FIXED (two bugs):
1. book_service() never set Booking.phone, even though that column
   is `nullable=False` in models.py. Every real call to POST
   /booking therefore crashed the API with a database
   IntegrityError (500 response) - phone is now a required
   parameter and is stored.
2. book_service() previously had no parameter for booking_time
   either, even though the Booking model has a booking_time column.
   main.py's /booking endpoint accepted booking_time from the
   client and had nowhere to put it, so bookings that *did* succeed
   were saved with an empty time. booking_time is now accepted and
   stored too.
"""

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import Booking, _utcnow


def _to_dict(booking: Booking) -> Dict[str, Any]:
    return {
        "id": booking.id,
        "customer_name": booking.customer_name,
        "phone": booking.phone,
        "vehicle_model": booking.vehicle_model,
        "company": booking.company,
        "booking_date": booking.booking_date,
        "booking_time": booking.booking_time,
        "service_type": booking.service_type,
        "dealer_name": booking.dealer_name,
        "status": booking.status,
        # the bill (all 0 until an admin marks the booking Serviced and enters the charges)
        "labour_charge": float(booking.labour_charge or 0),
        "parts_charge": float(booking.parts_charge or 0),
        "discount": float(booking.discount or 0),
        "gst_percent": float(18 if booking.gst_percent is None else booking.gst_percent),
        "bill_notes": booking.bill_notes or "",
        "serviced_at": booking.serviced_at.isoformat() if booking.serviced_at else None,
    }


# ==========================================================
# Book Service
# ==========================================================

def book_service(
    customer_name: str,
    phone: str,
    vehicle_model: str,
    company: str,
    booking_date: str,
    booking_time: str,
    service_type: str,
    dealer_name: str,
) -> Dict[str, Any]:

    db: Session = SessionLocal()

    try:

        booking = Booking(
            customer_name=customer_name,
            phone=phone or "N/A",
            vehicle_model=vehicle_model,
            company=company,
            booking_date=booking_date,
            booking_time=booking_time,
            service_type=service_type,
            dealer_name=dealer_name,
            status="Booked",
        )

        db.add(booking)
        db.commit()
        db.refresh(booking)

        return _to_dict(booking)

    except Exception:

        db.rollback()
        raise

    finally:

        db.close()


# ==========================================================
# Get Bookings
# ==========================================================

def get_bookings() -> List[Dict[str, Any]]:

    db: Session = SessionLocal()

    try:

        bookings = (
            db.query(Booking)
            .order_by(Booking.id.desc())
            .all()
        )

        return [_to_dict(booking) for booking in bookings]

    finally:

        db.close()

# ==========================================================
# Booking status: "Booked" (service still pending) -> "Serviced" (done)
# ==========================================================

BOOKING_STATUSES = ("Booked", "Serviced")


def update_booking_status(
    booking_id: int,
    status: str,
    bill: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Set a booking's status. Returns the updated booking, or None if there is no such booking.

    `bill` (optional, used with "Serviced") may hold labour_charge, parts_charge, discount,
    gst_percent and notes; only the keys that are present are changed.
    """
    if status not in BOOKING_STATUSES:
        raise ValueError(f"status must be one of {BOOKING_STATUSES}")

    db: Session = SessionLocal()

    try:

        booking = db.query(Booking).filter(Booking.id == booking_id).first()

        if booking is None:
            return None

        booking.status = status

        if status == "Serviced":
            if booking.serviced_at is None:
                booking.serviced_at = _utcnow()
            for field, column in (
                ("labour_charge", "labour_charge"),
                ("parts_charge", "parts_charge"),
                ("discount", "discount"),
                ("gst_percent", "gst_percent"),
            ):
                if bill and bill.get(field) is not None:
                    setattr(booking, column, float(bill[field]))
            if bill and bill.get("notes") is not None:
                booking.bill_notes = str(bill["notes"]).strip()
        else:
            booking.serviced_at = None  # "Undo": the service has not been done after all

        db.commit()
        db.refresh(booking)

        return _to_dict(booking)

    except Exception:

        db.rollback()
        raise

    finally:

        db.close()
