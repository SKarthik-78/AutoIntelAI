"""
backend/feedback.py
AutoIntel AI - customer feedback about their vehicle or about a service.
"""

from typing import Any, Dict, Iterable, List, Optional

from backend.database import SessionLocal
from backend.models import Feedback

KINDS = ("vehicle", "service")
MAX_COMMENT = 1000


def _to_dict(f: Feedback) -> Dict[str, Any]:
    return {
        "id": f.id,
        "customer_id": f.customer_id,
        "booking_id": f.booking_id,
        "kind": f.kind,
        "rating": f.rating,
        "comment": f.comment or "",
        "author": f.author or "",
        "customer_name": f.customer_name or "",
        "vehicle": f.vehicle or "",
        "service_type": f.service_type or "",
        "created_at": f.created_at.isoformat() if f.created_at else None,
    }


def add_feedback(
    customer_id: int,
    kind: str,
    rating: Any,
    comment: str,
    author: str = "",
    customer_name: str = "",
    vehicle: str = "",
    booking_id: Optional[int] = None,
    service_type: str = "",
) -> Dict[str, Any]:
    """Store one piece of feedback. Raises ValueError with a message fit to show the user."""
    if kind not in KINDS:
        raise ValueError("Feedback must be about the vehicle or about a service.")
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        raise ValueError("Please choose a rating from 1 to 5.")
    if not 1 <= rating <= 5:
        raise ValueError("Please choose a rating from 1 to 5.")
    comment = (comment or "").strip()
    if len(comment) > MAX_COMMENT:
        raise ValueError(f"Please keep the comment under {MAX_COMMENT} characters.")
    if kind == "service" and booking_id is None:
        raise ValueError("Choose which service this feedback is about.")

    db = SessionLocal()
    try:
        if kind == "service":
            if db.query(Feedback).filter(Feedback.booking_id == booking_id, Feedback.kind == "service").first():
                raise ValueError("You have already left feedback for this service.")
        row = Feedback(
            customer_id=customer_id, booking_id=booking_id if kind == "service" else None, kind=kind,
            rating=rating, comment=comment, author=(author or "")[:150], customer_name=(customer_name or "")[:150],
            vehicle=(vehicle or "")[:200], service_type=(service_type or "")[:150],
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _to_dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_feedback(customer_ids: Optional[Iterable[int]] = None, limit: int = 200) -> List[Dict[str, Any]]:
    """Newest first. customer_ids=None means everyone's (admin only - the API decides)."""
    db = SessionLocal()
    try:
        q = db.query(Feedback)
        if customer_ids is not None:
            ids = list(customer_ids)
            if not ids:
                return []
            q = q.filter(Feedback.customer_id.in_(ids))
        return [_to_dict(f) for f in q.order_by(Feedback.id.desc()).limit(max(1, min(limit, 500))).all()]
    finally:
        db.close()
