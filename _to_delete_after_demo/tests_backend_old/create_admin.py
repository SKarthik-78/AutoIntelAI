"""
backend/create_admin.py
AutoIntel AI - Create (or promote) an administrator account

The public /register endpoint only ever creates "customer" accounts, so
administrators must be provisioned here, on the server, by someone with
access to the database.

Usage (run from the project root):
    python -m backend.create_admin --username admin --email admin@example.com
    python -m backend.create_admin --username existing_user --promote
The password is prompted for interactively (never passed on the command line).
"""

import argparse
import getpass
import sys

from backend.auth import register_user
from backend.database import SessionLocal, init_db
from backend.models import User


def promote_user(username: str) -> bool:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            return False
        user.role = "admin"
        db.commit()
        return True
    finally:
        db.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Create or promote an AutoIntel AI admin.")
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", default="")
    parser.add_argument("--full-name", default="Administrator")
    parser.add_argument("--promote", action="store_true",
                        help="Promote an existing user to admin instead of creating one.")
    args = parser.parse_args(argv)

    init_db()

    if args.promote:
        if promote_user(args.username):
            print(f"User '{args.username}' is now an admin.")
            return 0
        print(f"User '{args.username}' not found.")
        return 1

    if not args.email:
        print("--email is required when creating a new admin.")
        return 1

    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Confirm password: "):
        print("Passwords do not match.")
        return 1

    ok, message = register_user(args.username, args.email, password, args.full_name, role="admin")
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
