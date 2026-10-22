"""
backend/notifications.py
AutoIntel AI - Per-customer notifications

"Notify customer" on the dashboard's Alerts page stores a message here; the
customer then sees it (unread first-class, newest first) on their own
Overview page and can dismiss it.

The dashboard talks to this through the API (POST /notifications,
GET /notifications/{customer_id}, PUT /notifications/{id}/read) and, only
when the API cannot be reached, imports these functions directly.
"""

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import Notification


def _to_dict(note: Notification) -> Dict[str, Any]:
    return {
        "id": note.id,
        "customer_id": note.customer_id,
        "message": note.message,
        "is_read": bool(note.is_read),
        "created_at": note.created_at.isoformat() if note.created_at else None,
    }


def create_notification(customer_id: int, message: str) -> Dict[str, Any]:
    db: Session = SessionLocal()
    try:
        note = Notification(customer_id=customer_id, message=str(message).strip(), is_read=False)
        db.add(note)
        db.commit()
        db.refresh(note)
        return _to_dict(note)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_notifications(customer_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    """Newest first."""
    db: Session = SessionLocal()
    try:
        rows = (
            db.query(Notification)
            .filter(Notification.customer_id == customer_id)
            .order_by(Notification.id.desc())
            .limit(limit)
            .all()
        )
        return [_to_dict(n) for n in rows]
    finally:
        db.close()


def get_all_notifications(limit: int = 200) -> List[Dict[str, Any]]:
    """Everything that was sent, newest first (admin overview: who was
    notified, and whether they have read it yet)."""
    db: Session = SessionLocal()
    try:
        rows = db.query(Notification).order_by(Notification.id.desc()).limit(limit).all()
        return [_to_dict(n) for n in rows]
    finally:
        db.close()


def get_notification(notification_id: int) -> Optional[Dict[str, Any]]:
    db: Session = SessionLocal()
    try:
        note = db.query(Notification).filter(Notification.id == notification_id).first()
        return _to_dict(note) if note else None
    finally:
        db.close()


def mark_notification_read(notification_id: int) -> bool:
    db: Session = SessionLocal()
    try:
        note = db.query(Notification).filter(Notification.id == notification_id).first()
        if note is None:
            return False
        note.is_read = True
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def delete_customer_notifications(customer_id: int) -> int:
    """Remove a deleted customer's notifications so none are left orphaned."""
    db: Session = SessionLocal()
    try:
        count = db.query(Notification).filter(Notification.customer_id == customer_id).delete()
        db.commit()
        return count
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
