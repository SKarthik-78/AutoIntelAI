"""
backend/oauth.py - "Sign in with Google / Microsoft" (OAuth 2.0 authorization-code flow).

A provider is enabled only when its credentials are in .env:
    GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET
    MICROSOFT_CLIENT_ID / MICROSOFT_CLIENT_SECRET   (+ MICROSOFT_TENANT, default "common")
    OAUTH_REDIRECT_BASE=http://127.0.0.1:8000       (where the API is reachable by the browser)
    FRONTEND_URL=http://localhost:8501              (where the browser is sent after sign-in)
Register this redirect URI in the provider's console:  <OAUTH_REDIRECT_BASE>/auth/oauth/<provider>/callback

The e-mail address returned by the provider (must be verified) identifies the account. First-time users get a
customer account; an existing account with the same e-mail is signed in. OAuth users skip the MFA step because
the provider has already authenticated them.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlencode

import requests

STATE_TTL = 600
_SCOPE = "openid email profile"


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def providers() -> Dict[str, Dict[str, str]]:
    """Configured providers only."""
    out: Dict[str, Dict[str, str]] = {}
    if _env("GOOGLE_CLIENT_ID") and _env("GOOGLE_CLIENT_SECRET"):
        out["google"] = {
            "label": "Google", "client_id": _env("GOOGLE_CLIENT_ID"), "client_secret": _env("GOOGLE_CLIENT_SECRET"),
            "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
            "token_url": "https://oauth2.googleapis.com/token",
            "userinfo_url": "https://openidconnect.googleapis.com/v1/userinfo",
        }
    if _env("MICROSOFT_CLIENT_ID") and _env("MICROSOFT_CLIENT_SECRET"):
        tenant = _env("MICROSOFT_TENANT", "common")
        base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
        out["microsoft"] = {
            "label": "Microsoft", "client_id": _env("MICROSOFT_CLIENT_ID"), "client_secret": _env("MICROSOFT_CLIENT_SECRET"),
            "auth_url": f"{base}/authorize", "token_url": f"{base}/token",
            "userinfo_url": "https://graph.microsoft.com/oidc/userinfo",
        }
    return out


def redirect_uri(provider: str) -> str:
    return f"{_env('OAUTH_REDIRECT_BASE', 'http://127.0.0.1:8000').rstrip('/')}/auth/oauth/{provider}/callback"


def frontend_url() -> str:
    return _env("FRONTEND_URL", "http://localhost:8501").rstrip("/")


# ---- signed, expiring `state` (protects the callback against forgery) ----------------------------
def _key() -> bytes:
    from backend.security import _SECRET
    return _SECRET if isinstance(_SECRET, bytes) else str(_SECRET).encode()


def make_state(provider: str, now: Optional[float] = None) -> str:
    body = f"{provider}.{int(now or time.time())}.{secrets.token_urlsafe(8)}"
    return f"{body}.{hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()[:32]}"


def check_state(state: str, provider: str, now: Optional[float] = None) -> bool:
    try:
        body, sig = state.rsplit(".", 1)
        name, issued, _ = body.split(".", 2)
        good = hmac.compare_digest(sig, hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()[:32])
        return good and name == provider and 0 <= (now or time.time()) - int(issued) <= STATE_TTL
    except Exception:
        return False


def authorize_url(provider: str) -> str:
    cfg = providers()[provider]
    params = {"client_id": cfg["client_id"], "redirect_uri": redirect_uri(provider), "response_type": "code",
              "scope": _SCOPE, "state": make_state(provider)}
    if provider == "google":
        params["prompt"] = "select_account"
    return f"{cfg['auth_url']}?{urlencode(params)}"


def fetch_profile(provider: str, code: str) -> Dict[str, Any]:
    """Exchange the code for a token and read the user's profile. Raises ValueError with a clear message."""
    cfg = providers()[provider]
    try:
        tok = requests.post(cfg["token_url"], data={
            "client_id": cfg["client_id"], "client_secret": cfg["client_secret"], "code": code,
            "redirect_uri": redirect_uri(provider), "grant_type": "authorization_code"}, timeout=15)
        access = tok.json().get("access_token")
        if tok.status_code != 200 or not access:
            raise ValueError("The provider rejected the sign-in.")
        info = requests.get(cfg["userinfo_url"], headers={"Authorization": f"Bearer {access}"}, timeout=15).json()
    except requests.RequestException:
        raise ValueError("Could not reach the sign-in provider.")
    email = (info.get("email") or "").strip().lower()
    if not email or info.get("email_verified") is False:
        raise ValueError("The provider did not return a verified e-mail address.")
    return {"email": email, "name": info.get("name") or email.split("@")[0]}


def login_or_create(email: str, name: str = "") -> Tuple[bool, Any]:
    """Sign in the account that owns this e-mail, creating a customer account the first time."""
    from backend.auth import _user_dict
    from backend.database import SessionLocal
    from backend.models import User
    import bcrypt

    email = (email or "").strip().lower()
    if not email:
        return False, "No e-mail address."
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            base = re.sub(r"[^a-z0-9._-]", "", email.split("@")[0]) or "user"
            username, n = base, 1
            while db.query(User).filter(User.username == username).first():
                n += 1
                username = f"{base}{n}"
            random_pw = bcrypt.hashpw(secrets.token_urlsafe(24).encode(), bcrypt.gensalt()).decode()
            user = User(username=username, email=email, password=random_pw, full_name=name or username, role="customer")
            db.add(user)
            db.commit()
            db.refresh(user)
        return True, _user_dict(user)
    finally:
        db.close()
