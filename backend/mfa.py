"""
backend/mfa.py
AutoIntel AI - Multi-factor authentication (time-based one-time codes, RFC 6238)

Works with Google Authenticator, Microsoft Authenticator, Authy and similar apps.
Standard library only - no extra package is needed.

Flow
  1. POST /auth/mfa/setup   (logged in)  -> a secret + otpauth:// link to scan as a QR code
  2. POST /auth/mfa/enable  {code}       -> turns 2-step login on once the first code is correct
  3. POST /login            {otp}        -> required from then on
  4. POST /auth/mfa/disable {password, code}
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

import bcrypt

from backend.database import SessionLocal
from backend.models import User

PERIOD = 30
DIGITS = 6
ISSUER = "AutoIntel AI"


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _code_at(secret: str, counter: int) -> str:
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(value).zfill(DIGITS)


def totp(secret: str, at: Optional[float] = None) -> str:
    return _code_at(secret, int((time.time() if at is None else at) // PERIOD))


def verify_code(secret: str, code: Any, window: int = 1, at: Optional[float] = None) -> bool:
    """True if `code` is the current code (or one step either side, for clock drift)."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if not secret or len(code) != DIGITS:
        return False
    counter = int((time.time() if at is None else at) // PERIOD)
    return any(hmac.compare_digest(_code_at(secret, counter + d), code) for d in range(-window, window + 1))


def provisioning_uri(username: str, secret: str) -> str:
    return f"otpauth://totp/{quote(ISSUER)}:{quote(username)}?secret={secret}&issuer={quote(ISSUER)}&digits={DIGITS}&period={PERIOD}"


def is_enabled(username: str) -> bool:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        return bool(user and user.mfa_enabled and user.mfa_secret)
    finally:
        db.close()


def check_login_code(username: str, code: Any) -> Tuple[bool, str]:
    """Used by login: (ok, message). Accounts without MFA always pass."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == (username or "").strip()).first()
        if user is None or not (user.mfa_enabled and user.mfa_secret):
            return True, ""
        if not str(code or "").strip():
            return False, "MFA_REQUIRED"
        if verify_code(user.mfa_secret, code):
            return True, ""
        return False, "Invalid authentication code."
    finally:
        db.close()


def start_setup(username: str) -> Dict[str, Any]:
    """Create (or replace) a pending secret. 2-step login stays OFF until enable() succeeds."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            raise ValueError("Account not found.")
        if user.mfa_enabled:
            raise ValueError("Two-step login is already on. Turn it off first to set it up again.")
        secret = new_secret()
        user.mfa_secret = secret
        db.commit()
        return {"secret": secret, "otpauth_uri": provisioning_uri(user.username, secret), "issuer": ISSUER}
    finally:
        db.close()


def enable(username: str, code: Any) -> bool:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None or not user.mfa_secret or not verify_code(user.mfa_secret, code):
            return False
        user.mfa_enabled = True
        db.commit()
        return True
    finally:
        db.close()


def disable(username: str, password: str, code: Any) -> Tuple[bool, str]:
    """Turning it off needs BOTH the password and a current code."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None or not user.mfa_enabled:
            return False, "Two-step login is not on."
        try:
            good_password = bcrypt.checkpw((password or "").encode("utf-8")[:72], user.password.encode("utf-8"))
        except (ValueError, TypeError):
            good_password = False
        if not good_password or not verify_code(user.mfa_secret, code):
            return False, "Password or authentication code is wrong."
        user.mfa_enabled = False
        user.mfa_secret = ""
        db.commit()
        return True, "Two-step login turned off."
    finally:
        db.close()
