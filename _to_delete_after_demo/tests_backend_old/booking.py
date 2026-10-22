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

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import Booking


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
        }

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

        return [
            {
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
            }
            for booking in bookings
        ]

    finally:

        db.close()