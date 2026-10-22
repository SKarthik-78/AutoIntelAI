import re
from typing import Any, Dict, Iterable, List, Optional

_REPORT_NAME = re.compile(r"^report_customer_(\d+)_")


def is_admin(user: Optional[Dict[str, Any]]) -> bool:
    return str((user or {}).get("role", "")).strip().lower() == "admin"


def is_center_manager(user: Optional[Dict[str, Any]]) -> bool:
    """A workshop manager: sees and services only the bookings of their own service centre."""
    return str((user or {}).get("role", "")).strip().lower() == "center_manager" and (user or {}).get("center_id") is not None


def norm_email(value: Any) -> str:
    return str(value or "").strip().lower()


def owns_customer(user: Optional[Dict[str, Any]], customer: Optional[Dict[str, Any]]) -> bool:
    """True if `user` may access this customer record."""
    if customer is None:
        return False
    if is_admin(user):
        return True
    mine = norm_email((user or {}).get("email"))
    return bool(mine) and mine == norm_email(customer.get("email"))


def filter_customers(user: Optional[Dict[str, Any]], customers: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [c for c in customers if owns_customer(user, c)]


def _phone_key(phone: Any) -> str:
    """Last 10 digits, so '+91 98765 43210' and '9876543210' compare equal.
    Anything shorter than 7 digits (e.g. 'N/A') is treated as 'no phone'."""
    digits = re.sub(r"\D", "", str(phone or ""))
    return digits[-10:] if len(digits) >= 7 else ""


def filter_bookings(
    user: Optional[Dict[str, Any]],
    bookings: Iterable[Dict[str, Any]],
    customers: Iterable[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Bookings the user may see: admins get all; everyone else only the
    bookings whose phone matches one of the user's own customer records."""
    if is_admin(user):
        return list(bookings)
    if is_center_manager(user):
        return [b for b in bookings if b.get("center_id") == user.get("center_id")]
    my_phones = {_phone_key(c.get("phone")) for c in filter_customers(user, customers)}
    my_phones.discard("")
    return [b for b in bookings if _phone_key(b.get("phone")) in my_phones]


def report_customer_id(filename: str) -> Optional[int]:
    """Customer id encoded in a generated report's file name
    (report_customer_<id>_<timestamp>.pdf), or None if it isn't one."""
    match = _REPORT_NAME.match(str(filename or ""))
    return int(match.group(1)) if match else None
