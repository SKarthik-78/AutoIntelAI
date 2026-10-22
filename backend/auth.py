"""
backend/auth.py
AutoIntel AI - Authentication

FIXED:
- Duplicate e-mail no longer leaks the raw SQL / bcrypt hash to the client;
  e-mail uniqueness is checked up front and DB errors return a generic message.
- login() returns one generic message for "unknown user" and "wrong password"
  (no username enumeration) and does a dummy bcrypt check for unknown users
  so response time doesn't reveal which usernames exist.
- Passwords over bcrypt's 72-byte limit are rejected at registration and
  can no longer crash login() with a ValueError.
- login_user_limited(): same as login_user() but with a failed-attempt
  limit. The Streamlit login page uses it when the API is unreachable, so
  that fallback path can't be used to guess passwords without limit.
"""

import html
import os
import secrets
from datetime import timedelta
from typing import Any, Dict, Optional, Tuple

import bcrypt
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.email_service import send_email_detailed
from backend.models import PasswordReset, User, _utcnow
from backend.ratelimit import LoginLimiter

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # bcrypt limit
INVALID_CREDENTIALS = "Invalid username or password."
LOCKED_OUT_MESSAGE = "Too many failed login attempts. Please try again later."

# Same knobs as the API's /login limiter (backend/main.py).
_local_limiter = LoginLimiter(
    int(os.getenv("MAX_LOGIN_ATTEMPTS", 5)),
    int(os.getenv("LOCKOUT_SECONDS", 900)),
)

_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt())


def _user_dict(user: User) -> Dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "center_id": getattr(user, "center_id", None),
    }


def register_user(
    username: str,
    email: str,
    password: str,
    full_name: str = "",
    role: str = "customer",
) -> Tuple[bool, str]:
    username = (username or "").strip()
    email = (email or "").strip()

    if not username:
        return False, "Username is required."
    if len(password or "") < MIN_PASSWORD_LENGTH:
        return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > MAX_PASSWORD_BYTES:
        return False, f"Password must be at most {MAX_PASSWORD_BYTES} bytes."

    db: Session = SessionLocal()
    try:
        if db.query(User).filter(User.username == username).first():
            return False, "Username already exists."

        if email and db.query(User).filter(
            func.lower(User.email) == email.lower()
        ).first():
            return False, "An account with this email already exists."

        hashed_password = bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")

        user = User(
            username=username,
            email=email or None,  # NULL, not "", so the unique index can't collide
            password=hashed_password,
            full_name=full_name,
            role=role,
        )
        db.add(user)
        db.commit()
        return True, "Registration Successful."

    except IntegrityError:
        db.rollback()
        return False, "Username or email already exists."

    except Exception as exc:
        db.rollback()
        print(f"[Auth] Registration error: {type(exc).__name__}: {exc}")
        return False, "Registration failed. Please try again."

    finally:
        db.close()


def login(username: str, password: str, otp: Any = None) -> Tuple[bool, Any]:
    db: Session = SessionLocal()
    try:
        user = db.query(User).filter(User.username == (username or "").strip()).first()
        password_bytes = (password or "").encode("utf-8")

        if user is None:
            try:
                bcrypt.checkpw(password_bytes[:MAX_PASSWORD_BYTES], _DUMMY_HASH)
            except Exception:
                pass
            return False, INVALID_CREDENTIALS

        try:
            valid_password = bcrypt.checkpw(
                password_bytes[:MAX_PASSWORD_BYTES],
                user.password.encode("utf-8"),
            )
        except (ValueError, TypeError):
            valid_password = False

        if not valid_password:
            return False, INVALID_CREDENTIALS

        # Two-step login: only asked for AFTER the password is right, so it reveals nothing to a guesser.
        if user.mfa_enabled and user.mfa_secret:
            from backend.mfa import check_login_code
            ok, why = check_login_code(user.username, otp)
            if not ok:
                return False, why

        return True, _user_dict(user)

    finally:
        db.close()


def login_user(username: str, password: str, otp: Any = None) -> Tuple[bool, Any]:
    return login(username, password, otp)


def login_user_limited(username: str, password: str, otp: Any = None) -> Tuple[bool, Any]:
    """login_user() with a per-username failed-attempt limit (in-process)."""
    key = (username or "").strip().lower()
    if _local_limiter.blocked(key):
        return False, LOCKED_OUT_MESSAGE
    success, result = login(username, password, otp)
    if success:
        _local_limiter.reset(key)
    elif result != "MFA_REQUIRED":          # being asked for the code is not a failed attempt
        _local_limiter.record_failure(key)
    return success, result


def get_user(username: str) -> Optional[Dict[str, Any]]:
    db: Session = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        return _user_dict(user) if user is not None else None
    finally:
        db.close()


def delete_user(username: str) -> bool:
    db: Session = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            return False
        db.delete(user)
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# --------------------------------------------------
# Forgot password: a 6-digit code is e-mailed, then exchanged for a new password
# --------------------------------------------------
RESET_CODE_MINUTES = int(os.getenv("RESET_CODE_MINUTES", 15))
RESET_MAX_ATTEMPTS = 5          # wrong guesses allowed per code
RESET_RESEND_SECONDS = 60       # minimum gap between two codes for one account
RESET_REQUESTED_MESSAGE = (
    "If that account exists and has an e-mail address, a 6-digit code has been sent to it. "
    f"It is valid for {RESET_CODE_MINUTES} minutes."
)
RESET_BAD_CODE_MESSAGE = "That code is invalid or has expired. Please request a new one."


def _find_user_for_reset(db: Session, identifier: str) -> Optional[User]:
    ident = (identifier or "").strip()
    if not ident:
        return None
    user = db.query(User).filter(User.username == ident).first()
    if user is None and "@" in ident:
        user = db.query(User).filter(func.lower(User.email) == ident.lower()).first()
    return user


# ---------------------------------------------------------------
# DEMO sign-in (for presentations). Off unless DEMO_LOGIN=1 in .env.
# Only CUSTOMER accounts that own a vehicle record can be opened this way -
# never an administrator. Set DEMO_LOGIN=0 (or delete the line) afterwards and
# every customer needs their password again.
# ---------------------------------------------------------------
def demo_enabled() -> bool:
    return os.getenv("DEMO_LOGIN", "0").strip() == "1"


def demo_customers(limit: int = 5000) -> list:
    """[{username, name, vehicle}] for customers with a vehicle record (matched by e-mail)."""
    if not demo_enabled():
        return []
    from backend.models import Customer
    db: Session = SessionLocal()
    try:
        rows = (
            db.query(User, Customer)
            .join(Customer, func.lower(Customer.email) == func.lower(User.email))
            .filter(User.role == "customer")
            .order_by(User.username)
            .limit(limit)
            .all()
        )
        seen, out = set(), []
        for user, cust in rows:
            if user.username in seen:
                continue
            seen.add(user.username)
            out.append({
                "username": user.username,
                "name": user.full_name or cust.customer_name or user.username,
                "vehicle": (cust.vehicle_model if (cust.company or "").strip().lower() in (cust.vehicle_model or "").lower()
                            else f"{cust.company} {cust.vehicle_model}").strip(),
            })
        return out
    finally:
        db.close()


def demo_login(username: str) -> Tuple[bool, Any]:
    """Sign in as a customer without a password - only while DEMO_LOGIN=1."""
    if not demo_enabled():
        return False, "Demo sign-in is switched off."
    db: Session = SessionLocal()
    try:
        user = db.query(User).filter(User.username == (username or "").strip()).first()
        if user is None or (user.role or "").lower() != "customer":
            return False, "Demo sign-in works for customer accounts only."
        return True, _user_dict(user)
    finally:
        db.close()


def request_password_reset(identifier: str) -> Tuple[bool, str]:
    """E-mail a one-time code to the account's address.

    The answer is the same whether or not the account exists, so this form can't be used to
    find out who has an account. A delivery problem is printed in the API terminal instead.
    """
    db: Session = SessionLocal()
    try:
        user = _find_user_for_reset(db, identifier)
        if user is None or not (user.email or "").strip():
            # shown only in the API terminal, never to the visitor
            why = "no account has that username/e-mail" if user is None else f"account '{user.username}' has no e-mail saved"
            print(f"[Auth] Password reset not sent: {why}. Run: python -m backend.account_tools list")
            return True, RESET_REQUESTED_MESSAGE

        now = _utcnow()
        latest = (
            db.query(PasswordReset)
            .filter(PasswordReset.user_id == user.id)
            .order_by(PasswordReset.id.desc())
            .first()
        )
        if latest is not None and latest.created_at and (now - latest.created_at).total_seconds() < RESET_RESEND_SECONDS:
            return True, RESET_REQUESTED_MESSAGE  # a code was just sent; don't let this be used to spam an inbox

        code = f"{secrets.randbelow(1_000_000):06d}"
        db.query(PasswordReset).filter(PasswordReset.user_id == user.id).delete()  # older codes stop working
        db.add(PasswordReset(
            user_id=user.id,
            code_hash=bcrypt.hashpw(code.encode("utf-8"), bcrypt.gensalt()).decode("utf-8"),
            expires_at=now + timedelta(minutes=RESET_CODE_MINUTES),
        ))
        db.commit()
        name = user.full_name or user.username
        email_to = user.email.strip()
    finally:
        db.close()

    text = (
        f"Hello {name},\n\nYour AutoIntel AI password reset code is: {code}\n\n"
        f"It is valid for {RESET_CODE_MINUTES} minutes. If you did not ask for this, ignore this e-mail - "
        "your password has not been changed.\n\nAutoIntel AI"
    )
    page = (
        f"<p>Hello {html.escape(name)},</p><p>Your AutoIntel AI password reset code is:</p>"
        f"<p style='font-size:28px;letter-spacing:6px;font-weight:bold'>{code}</p>"
        f"<p>It is valid for {RESET_CODE_MINUTES} minutes. If you did not ask for this, ignore this e-mail - "
        "your password has not been changed.</p>"
    )
    delivered, reason = send_email_detailed(email_to, "AutoIntel AI - password reset code", text, page)
    if not delivered:
        print(f"[Auth] Password-reset e-mail NOT delivered: {reason}")
    return True, RESET_REQUESTED_MESSAGE


def reset_password(identifier: str, code: str, new_password: str) -> Tuple[bool, str]:
    """Set a new password if `code` is the live code for this account."""
    if len(new_password or "") < MIN_PASSWORD_LENGTH:
        return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    password_bytes = new_password.encode("utf-8")
    if len(password_bytes) > MAX_PASSWORD_BYTES:
        return False, f"Password must be at most {MAX_PASSWORD_BYTES} bytes."

    code = (code or "").strip().replace(" ", "")
    db: Session = SessionLocal()
    try:
        user = _find_user_for_reset(db, identifier)
        record = (
            db.query(PasswordReset).filter(PasswordReset.user_id == user.id).order_by(PasswordReset.id.desc()).first()
            if user is not None else None
        )
        if record is None or record.expires_at < _utcnow() or (record.attempts or 0) >= RESET_MAX_ATTEMPTS:
            return False, RESET_BAD_CODE_MESSAGE

        try:
            good = bool(code) and bcrypt.checkpw(code.encode("utf-8"), record.code_hash.encode("utf-8"))
        except (ValueError, TypeError):
            good = False
        if not good:
            record.attempts = (record.attempts or 0) + 1
            db.commit()
            return False, RESET_BAD_CODE_MESSAGE

        user.password = bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")
        db.query(PasswordReset).filter(PasswordReset.user_id == user.id).delete()  # one use only
        db.commit()
        _local_limiter.reset((user.username or "").strip().lower())  # let them straight in
        return True, "Password changed. You can now sign in with the new password."
    except Exception as exc:
        db.rollback()
        print(f"[Auth] Password reset error: {type(exc).__name__}: {exc}")
        return False, "Could not reset the password. Please try again."
    finally:
        db.close()
