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

import os
from typing import Any, Dict, Optional, Tuple

import bcrypt
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import User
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


def login(username: str, password: str) -> Tuple[bool, Any]:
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

        return True, _user_dict(user)

    finally:
        db.close()


def login_user(username: str, password: str) -> Tuple[bool, Any]:
    return login(username, password)


def login_user_limited(username: str, password: str) -> Tuple[bool, Any]:
    """login_user() with a per-username failed-attempt limit (in-process)."""
    key = (username or "").strip().lower()
    if _local_limiter.blocked(key):
        return False, LOCKED_OUT_MESSAGE
    success, result = login(username, password)
    if success:
        _local_limiter.reset(key)
    else:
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
