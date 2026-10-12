

import argparse
import sys

from backend.customer import (
    _ensure_login_account,  # reuse the exact same logic add_customer() uses
)
from backend.database import SessionLocal
from backend.models import Customer, User


def backfill(dry_run: bool = False) -> None:
    db = SessionLocal()
    created = []
    linked = []
    skipped = []

    try:
        customers = db.query(Customer).order_by(Customer.id.asc()).all()

        for customer in customers:
            email = (customer.email or "").strip()

            # Already has a matching user by email? Nothing to do.
            existing_by_email = (
                db.query(User).filter(User.email == email).first()
                if email
                else None
            )
            if existing_by_email is not None:
                skipped.append((customer.id, customer.customer_name, "already has account: " + existing_by_email.username))
                continue

            if dry_run:
                # Don't actually create anything in dry-run mode - just
                # report what *would* happen.
                base_preview = (customer.customer_name or email or "customer").strip().lower().replace(" ", "_")
                created.append((customer.id, customer.customer_name, base_preview + " (preview)"))
                continue

            user = _ensure_login_account(db, customer)
            if user is not None:
                created.append((customer.id, customer.customer_name, user.username))
            else:
                skipped.append((customer.id, customer.customer_name, "could not provision (no name/email, or conflict)"))

        if not dry_run:
            db.commit()

    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print(f"\n{'DRY RUN - ' if dry_run else ''}Backfill complete.")
    print(f"  Accounts created: {len(created)}")
    for cid, name, username in created:
        print(f"    - customer #{cid} ({name}) -> username: {username}")

    print(f"  Skipped (already linked or unresolvable): {len(skipped)}")
    for cid, name, reason in skipped:
        print(f"    - customer #{cid} ({name}): {reason}")

    if dry_run:
        print("\nNo changes were written. Re-run without --dry-run to apply.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backfill login accounts for existing customers.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview what would be created without writing to the database.",
    )
    args = parser.parse_args()

    try:
        backfill(dry_run=args.dry_run)
    except Exception as exc:
        print(f"Backfill failed: {exc}", file=sys.stderr)
        sys.exit(1)