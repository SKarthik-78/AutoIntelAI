"""
backend/utils.py
AutoIntel AI - Shared Validation & Scoring Helpers

This module was referenced by frontend/customer.py, frontend/profile.py,
and frontend/dashboard.py but did not exist in the project, which is
why those pages either crashed on import or silently fell back to
permissive stub validators.
"""

import re
from typing import Any


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_email(email: str) -> bool:
    """Basic email shape check: something@something.tld."""
    if not email or not isinstance(email, str):
        return False
    return bool(_EMAIL_RE.match(email.strip()))


def validate_phone(phone: str) -> bool:
    """Accepts 10-digit numbers, optionally with +country code, spaces or dashes."""
    if not phone:
        return True  # phone is optional in most forms; don't block on blank
    digits = re.sub(r"[^\d]", "", phone)
    return 10 <= len(digits) <= 15


def vehicle_health_score(battery_health: Any, brake_wear: Any) -> int:
    """
    Simple composite health score (0-100) from battery health and brake wear,
    used by frontend/profile.py's "Health Score" metric.

    battery_health: 0-100, higher is healthier.
    brake_wear: 0-100, higher is WORSE (more worn).
    """
    try:
        battery = float(battery_health)
    except (TypeError, ValueError):
        battery = 0.0

    try:
        brake = float(brake_wear)
    except (TypeError, ValueError):
        brake = 0.0

    battery = max(0.0, min(100.0, battery))
    brake = max(0.0, min(100.0, brake))

    brake_health = 100.0 - brake
    score = (battery * 0.6) + (brake_health * 0.4)

    return int(round(max(0.0, min(100.0, score))))
