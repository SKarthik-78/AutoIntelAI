"""
frontend/session_access.py
AutoIntel AI - Session-aware access helpers for the Streamlit pages

The pages call the REST API first (which enforces access rules on the
server) and fall back to the in-process backend only when the API server
cannot be reached at all. In that fallback there is no server to enforce
anything, so the pages apply the same rules themselves via these helpers.

If backend.access can't be imported, everything here fails CLOSED
(a non-admin sees nothing).
"""

import os
from typing import Any, Dict, List

import streamlit as st

try:
    from backend.access import (  # noqa: F401
        filter_bookings,
        filter_customers,
        is_admin,
        owns_customer,
    )
except ImportError:  # fail closed
    def is_admin(user: Any) -> bool:  # type: ignore[misc]
        return False

    def owns_customer(user: Any, customer: Any) -> bool:  # type: ignore[misc]
        return False

    def filter_customers(user: Any, customers: Any) -> List[Dict[str, Any]]:  # type: ignore[misc]
        return []

    def filter_bookings(user: Any, bookings: Any, customers: Any) -> List[Dict[str, Any]]:  # type: ignore[misc]
        return []


def demo_mode() -> bool:
    """True when the sign-in gate is disabled (AUTOINTEL_REQUIRE_LOGIN=0)."""
    return os.getenv("AUTOINTEL_REQUIRE_LOGIN", "1") == "0"


def local_user() -> Dict[str, Any]:
    """The account whose rules apply to in-process (no-API) data access."""
    if demo_mode():
        return {"username": "demo", "role": "admin", "email": ""}
    return st.session_state.get("current_user") or {}


def auth_headers() -> Dict[str, str]:
    token = st.session_state.get("auth_token")
    return {"Authorization": f"Bearer {token}"} if token else {}
