"""
force_seed_admin.py
AutoIntel AI - Admin seeding / diagnostic tool
==============================================================
Run from the project root:

    python force_seed_admin.py                      # show DB path + users, create "admin" if missing
    python force_seed_admin.py --username boss --email boss@example.com
    python force_seed_admin.py --reset-password     # set a new password for an EXISTING admin
    python force_seed_admin.py --promote            # make an EXISTING user an admin

What changed from the old version:
- It no longer creates/resets accounts with the hard-coded password
  "Admin@123" (a publicly-known default credential that was also silently
  re-applied every time the script ran). The password is now typed in
  (hidden) and follows the same rules as the app's registration form.
- It goes through the app's own code (backend.auth / backend.database), so
  the account is created exactly the way /register would create it - same
  bcrypt hashing, same validation, same tables - instead of raw SQL.
- An existing account is never modified unless you pass --reset-password
  or --promote.
- The old script imported DATABASE_PATH from backend.database, which
  the backend had stopped exporting, so it exited immediately. It's
  exported again (backend/database.py).

The preferred way to create administrators is still
    python -m backend.create_admin --username admin --email you@example.com
This script exists mainly to show you WHICH database file the app reads.
Delete it from any deployed copy of the project.
"""

import argparse
import getpass
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    import bcrypt
    from backend.auth import MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH, register_user
    from backend.config import DATABASE_URL
    from backend.database import DATABASE_PATH, SessionLocal, init_db
    from backend.models import User
except Exception as exc:  # pragma: no cover - environment problems
    print(f"ERROR: could not import the backend: {type(exc).__name__}: {exc}")
    print("Run this from the AutoIntelAI project root (the folder that contains 'backend/'),")
    print("and make sure the requirements are installed:  pip install -r requirements.txt")
    sys.exit(1)


def ask_password() -> str:
    while True:
        first = getpass.getpass(f"New password (min {MIN_PASSWORD_LENGTH} characters): ")
        if len(first) < MIN_PASSWORD_LENGTH:
            print(f"  Too short - at least {MIN_PASSWORD_LENGTH} characters.")
            continue
        if len(first.encode("utf-8")) > MAX_PASSWORD_BYTES:
            print(f"  Too long - at most {MAX_PASSWORD_BYTES} bytes.")
            continue
        if first != getpass.getpass("Confirm password: "):
            print("  Passwords do not match.")
            continue
        return first


def main() -> int:
    parser = argparse.ArgumentParser(description="Show the database the app uses and seed an admin account.")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--email", default="", help="required when creating a new admin")
    parser.add_argument("--reset-password", action="store_true", help="set a new password for an existing account")
    parser.add_argument("--promote", action="store_true", help="make an existing account an administrator")
    args = parser.parse_args()

    print("=" * 60)
    print("AutoIntel AI - Admin seed / diagnostic")
    print("=" * 60)
    print(f"DATABASE_URL          : {DATABASE_URL}")
    print(f"SQLite file           : {DATABASE_PATH}")
    print(f"File exists?          : {DATABASE_PATH.exists() if DATABASE_PATH else 'n/a (not a SQLite database)'}")
    print("-" * 60)

    init_db()  # creates missing tables / columns exactly like the API does at startup

    db = SessionLocal()
    try:
        users = db.query(User).order_by(User.id).all()
        print(f"Users in this database ({len(users)}):")
        if not users:
            print("  (none)")
        for u in users:
            print(f"  id={u.id} username={u.username!r} email={u.email!r} role={u.role!r}")
        print("-" * 60)

        user = db.query(User).filter(User.username == args.username).first()

        if user is None:
            if not args.email:
                print(f"'{args.username}' does not exist. Re-run with --email to create it, e.g.:")
                print(f"  python force_seed_admin.py --username {args.username} --email you@example.com")
                return 1
            password = ask_password()
            ok, message = register_user(args.username, args.email, password, "Administrator", role="admin")
            print(message if ok else f"FAILED: {message}")
            return 0 if ok else 1

        changed = False
        if args.promote and user.role != "admin":
            user.role = "admin"
            changed = True
            print(f"'{user.username}' is now an admin.")
        if args.reset_password:
            user.password = bcrypt.hashpw(ask_password().encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
            changed = True
            print(f"Password for '{user.username}' was reset.")
        if changed:
            db.commit()
        else:
            print(f"'{user.username}' already exists (role={user.role!r}) - nothing changed.")
            print("Use --reset-password to set a new password or --promote to grant admin.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
