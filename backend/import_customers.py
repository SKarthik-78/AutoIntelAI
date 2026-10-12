"""
backend/import_customers.py
Load a new customer/vehicle Excel file into the database.

    python -m backend.import_customers dataset/FILE.xlsx                          # preview
    python -m backend.import_customers dataset/FILE.xlsx --replace-all           # preview of a full replacement
    python -m backend.import_customers dataset/FILE.xlsx --replace-all --apply   # do it (backup made first)

--replace-all removes every customer that is NOT in the file, together with the
customer login accounts of the removed customers. Kept: customers whose e-mail is an
ADMIN account's, and customers with a booking or feedback (add --drop-used to remove
those too). The admin login itself is never touched.
Without --replace-all, customers linked to a login, a booking or feedback are kept.
Add --keep-old to keep every current customer and only add the file's rows.
"""

import argparse
import re
import shutil
import sys
from datetime import datetime
from typing import Any, Dict, List

from backend.database import SessionLocal, init_db
from backend.models import Booking, Customer, Feedback, Notification, PasswordReset, User


def _last10(value: Any) -> str:
    d = re.sub(r"\D", "", str(value or ""))
    return d[-10:] if len(d) >= 10 else ""


def _norm_email(value: Any) -> str:
    return str(value or "").strip().lower()


def used_ids(db) -> set:
    """Customers with a booking or written feedback (a login account alone does not count)."""
    booking_phones = {_last10(b.phone) for b in db.query(Booking).all()} - {""}
    feedback_ids = {f.customer_id for f in db.query(Feedback).all()}
    return {c.id for c in db.query(Customer).all() if _last10(c.phone) in booking_phones or c.id in feedback_ids}


def protected_ids(db) -> set:
    """Used customers plus those whose e-mail is a login account."""
    user_emails = {_norm_email(u.email) for u in db.query(User).all() if u.email}
    return used_ids(db) | {c.id for c in db.query(Customer).all() if _norm_email(c.email) in user_emails}


COLUMNS = {
    "Owner Name": "customer_name", "Email": "email", "Phone": "phone", "City": "city",
    "Company": "company", "Vehicle Model": "vehicle_model", "Vehicle Age (Years)": "vehicle_age",
    "Mileage (km)": "mileage", "Battery Health (%)": "battery_health",
    "Engine Temperature (°C)": "engine_temperature", "Tire Pressure (PSI)": "tire_pressure",
    "Brake Wear (%)": "brake_wear", "Fuel Efficiency (km/L)": "fuel_efficiency",
    "Service History": "service_history", "Predicted Issue": "predicted_issue",
    "Risk Level": "risk_level", "Recommended Action": "recommended_action",
}
NUMBERS = {"vehicle_age", "mileage", "battery_health", "engine_temperature", "tire_pressure", "brake_wear", "fuel_efficiency"}


def read_rows(path: str) -> List[Dict[str, Any]]:
    import pandas as pd
    df = pd.read_excel(path)
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise SystemExit(f"The file is missing these columns: {', '.join(missing)}")
    rows = []
    for _, r in df.iterrows():
        row: Dict[str, Any] = {}
        for col, field in COLUMNS.items():
            v = r[col]
            if field in NUMBERS:
                row[field] = float(v) if str(v).strip() not in ("", "nan") else 0.0
            else:
                row[field] = "" if str(v) == "nan" else str(v).strip()
        rows.append(row)
    names = [r["customer_name"].lower() for r in rows]
    if len(names) != len(set(names)):
        raise SystemExit("The file itself has repeated customer names - fix it first.")
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", help="the .xlsx file to load")
    ap.add_argument("--apply", action="store_true", help="really change the database (default: preview only)")
    ap.add_argument("--keep-old", action="store_true", help="keep every current customer and only add the file's rows")
    ap.add_argument("--drop-used", action="store_true",
                    help="with --replace-all: also remove old customers that have a booking or feedback (their bookings stay listed)")
    ap.add_argument("--replace-all", action="store_true",
                    help="remove every customer not in the file (and not used by a booking or feedback), with their customer logins")
    args = ap.parse_args(argv)

    rows = read_rows(args.file)
    init_db()
    db = SessionLocal()
    try:
        current = db.query(Customer).order_by(Customer.id).all()
        file_emails = {_norm_email(r["email"]) for r in rows}
        if args.keep_old:
            keep_ids = {c.id for c in current}
        elif args.replace_all:
            used = set() if args.drop_used else used_ids(db)
            admin_emails = {_norm_email(u.email) for u in db.query(User).all() if (u.role or "") == "admin" and u.email}
            keep_ids = {c.id for c in current
                        if c.id in used or _norm_email(c.email) in file_emails or _norm_email(c.email) in admin_emails}
        else:
            keep_ids = protected_ids(db)
        kept = [c for c in current if c.id in keep_ids]
        remove = [c for c in current if c.id not in keep_ids]
        k_names = {c.customer_name.strip().lower() for c in kept}
        k_emails = {_norm_email(c.email) for c in kept}
        k_phones = {_last10(c.phone) for c in kept}
        add = [r for r in rows if r["customer_name"].lower() not in k_names
               and _norm_email(r["email"]) not in k_emails and _last10(r["phone"]) not in k_phones]
        gone_emails = {_norm_email(c.email) for c in remove} - k_emails
        old_accounts = [u for u in db.query(User).all()
                        if args.replace_all and (u.role or "customer") == "customer" and _norm_email(u.email) in gone_emails]

        print(f"File rows            : {len(rows)}")
        print(f"Customers now        : {len(current)}")
        print(f"Kept                 : {len(kept)}")
        print(f"Will be removed      : {len(remove)}")
        old_kept = [c for c in kept if _norm_email(c.email) not in file_emails]
        if args.replace_all and old_kept:
            print(f"Old customers that stay ({len(old_kept)}): " + ", ".join(f"{c.customer_name} <{c.email}>" for c in old_kept[:12]))
        if args.replace_all:
            print(f"Login accounts removed: {len(old_accounts)}  (customer accounts of the removed customers only)")
        print(f"Will be added        : {len(add)}  (skipped {len(rows) - len(add)} already there or clashing)")
        print(f"Customers afterwards : {len(kept) + len(add)}")
        for r in add[:5]:
            print(f"  + {r['customer_name']:<24} {r['company']} {r['vehicle_model']:<18} {r['risk_level']}")
        if not args.apply:
            print("\nPreview only - nothing was changed. Add --apply to do it.")
            return 0

        from backend.database import DATABASE_PATH
        if DATABASE_PATH and str(DATABASE_PATH) not in ("", ":memory:"):
            backup = f"{DATABASE_PATH}.backup-{datetime.now():%Y%m%d-%H%M%S}"
            shutil.copy2(str(DATABASE_PATH), backup)
            print(f"\nBackup saved: {backup}")

        for u in old_accounts:
            db.query(PasswordReset).filter(PasswordReset.user_id == u.id).delete(synchronize_session=False)
            db.delete(u)
        ids = [c.id for c in remove]
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            db.query(Notification).filter(Notification.customer_id.in_(chunk)).delete(synchronize_session=False)
            db.query(Customer).filter(Customer.id.in_(chunk)).delete(synchronize_session=False)
        db.commit()
        db.expunge_all()
        for r in add:
            db.add(Customer(insurance="Active", warranty="Available", reviewed=False, **r))
        db.commit()
        names = [n[0].strip().lower() for n in db.query(Customer.customer_name).all()]
        print(f"Done. Customers now: {len(names)} | duplicate names: {len(names) - len(set(names))}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
