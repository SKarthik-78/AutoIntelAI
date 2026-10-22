"""
backend/security.py
AutoIntel AI - Signed, expiring API tokens (stdlib only)

Tokens are HMAC-SHA256 signed and carry {username, role, exp}. They are
returned by POST /login and must be sent as `Authorization: Bearer <token>`.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, Optional

from backend.config import SECRET_KEY, TOKEN_TTL_SECONDS

if SECRET_KEY:
    _SECRET = SECRET_KEY.encode("utf-8")
else:
    # No SECRET_KEY configured: use a random per-process key rather than a
    # publicly-known default. Tokens stop working when the server restarts.
    _SECRET = secrets.token_bytes(32)
    print(
        "[Security] SECRET_KEY is not set - using a temporary random key. "
        "Set SECRET_KEY in .env so logins survive restarts."
    )


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload_b64: str) -> str:
    return _b64(hmac.new(_SECRET, payload_b64.encode("ascii"), hashlib.sha256).digest())


def create_token(user: Dict[str, Any]) -> str:
    payload = {
        "u": user.get("username", ""),
        "r": user.get("role", "customer"),
        "exp": int(time.time()) + int(TOKEN_TTL_SECONDS),
    }
    payload_b64 = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{payload_b64}.{_sign(payload_b64)}"


def verify_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        payload_b64, signature = token.split(".", 1)
        if not hmac.compare_digest(signature, _sign(payload_b64)):
            return None
        payload = json.loads(_unb64(payload_b64))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return {"username": payload["u"], "role": payload.get("r", "customer")}
    except Exception:
        return None
