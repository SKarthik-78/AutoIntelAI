"""
backend/reset_mfa.py - recovery tool: look at / switch off two-step login for an account (run on the server).

    python -m backend.reset_mfa admin            # show whether two-step login is ON for "admin"
    python -m backend.reset_mfa admin --reset    # turn it OFF and forget the secret (log in with the password only)

This is for the person who owns the server and database (like backend/create_admin.py). It needs file access to
the database, so it cannot be used through the website or API. Afterwards the user can set two-step login up again
from Profile -> Security.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.database import SessionLocal, init_db  # noqa: E402
from backend.models import User  # noqa: E402


def status(username: str) -> dict | None:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            return None
        return {"username": user.username, "role": user.role, "mfa_enabled": bool(user.mfa_enabled),
                "secret_saved": bool(user.mfa_secret)}
    finally:
        db.close()


def reset(username: str) -> bool:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            return False
        user.mfa_enabled = False
        user.mfa_secret = ""
        db.commit()
        return True
    finally:
        db.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("username")
    ap.add_argument("--reset", action="store_true", help="turn two-step login off for this account")
    args = ap.parse_args()
    init_db()
    info = status(args.username)
    if info is None:
        print(f"No account named '{args.username}'.")
        return 1
    print(f"{info['username']} ({info['role']}): two-step login is {'ON' if info['mfa_enabled'] else 'OFF'}"
          f"{' (a secret is saved)' if info['secret_saved'] else ''}")
    if args.reset:
        reset(args.username)
        print("Two-step login has been switched OFF. Log in with the password only.")
    elif info["mfa_enabled"]:
        print("To switch it off:  python -m backend.reset_mfa " + args.username + " --reset")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
