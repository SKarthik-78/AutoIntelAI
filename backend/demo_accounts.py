"""
backend/demo_accounts.py
Create customer login accounts for the faculty demo (used by the "Quick customer access" box on the
login page, which needs DEMO_LOGIN=1 in .env) and, optionally, a few example bookings + a bill.

A demo box lists a customer only if a customer-role login account exists with the SAME e-mail as the
customer record. Replacing the customers deletes those accounts, so run this afterwards.

    python -m backend.demo_accounts                       # preview, nothing is changed
    python -m backend.demo_accounts --apply               # create 5 demo accounts (2 High, 2 Medium, 1 Low risk)
    python -m backend.demo_accounts --apply --bookings    # also add one serviced booking (with bill) + one upcoming booking each
    python -m backend.demo_accounts --apply --include "Surya Karthik"      # also make a login for this customer
    python -m backend.demo_accounts --apply --password "MyPass123"         # one password for all (default: a random one, shown once)
    python -m backend.demo_accounts --all --apply                          # a login for EVERY customer (all appear in the demo box)
"""

import argparse
import bcrypt
import re
import secrets
import sys
from typing import Any, List


from backend.auth import register_user
from backend.booking import book_service, get_bookings, update_booking_status
from backend.database import SessionLocal, init_db
from backend.models import Customer, User

ISSUE_SERVICE = {
    "battery": "Battery check / replacement",
    "brake": "Brake inspection / pad replacement",
    "engine": "Engine diagnostics",
    "tire": "Tyre pressure & alignment",
}


def _last10(value: Any) -> str:
    d = re.sub(r"\D", "", str(value or ""))
    return d[-10:] if len(d) >= 10 else ""


def _username(db, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".") or "customer"
    candidate, n = base, 1
    while db.query(User).filter(User.username == candidate).first():
        n += 1
        candidate = f"{base}{n}"
    return candidate


def pick(db, count: int, include: List[str]) -> List[Customer]:
    linked = {(u.email or "").strip().lower() for u in db.query(User).all()}
    free = [c for c in db.query(Customer).order_by(Customer.id).all() if (c.email or "").strip().lower() not in linked]
    chosen: List[Customer] = []
    for name in include:
        match = [c for c in free if c.customer_name.strip().lower() == name.strip().lower()]
        if not match:
            print(f"  (no unlinked customer named '{name}' - skipped)")
            continue
        chosen.append(match[0])
    want = {"High": max(1, round(count * 0.4)), "Medium": max(1, round(count * 0.4))}
    want["Low"] = max(1, count - want["High"] - want["Medium"])
    models_used = {c.vehicle_model for c in chosen}
    for risk in ("High", "Medium", "Low"):
        have = sum(1 for c in chosen if (c.risk_level or "").title() == risk)
        for c in free:
            if len(chosen) >= count + len(include) or have >= want[risk]:
                break
            if c in chosen or (c.risk_level or "").title() != risk or c.vehicle_model in models_used:
                continue
            chosen.append(c); models_used.add(c.vehicle_model); have += 1
        if have < want[risk]:                       # not enough distinct models: allow repeats
            for c in free:
                if have >= want[risk]:
                    break
                if c not in chosen and (c.risk_level or "").title() == risk:
                    chosen.append(c); have += 1
    return chosen


def add_bookings(c: Customer) -> None:
    existing = {_last10(b["phone"]) for b in get_bookings()}
    if _last10(c.phone) in existing:
        return
    issue = (c.predicted_issue or "").strip().lower()
    service = ISSUE_SERVICE.get(issue, "Full vehicle inspection")
    done = book_service(c.customer_name, c.phone, c.vehicle_model, c.company, "2026-09-20", "10:00 AM",
                        "Full vehicle inspection + Oil change", "Authorized Service Center")
    update_booking_status(done["id"], "Serviced", {"labour_charge": 2500, "parts_charge": 3200, "discount": 0,
                                                    "gst_percent": 18, "notes": "Demo bill"})
    book_service(c.customer_name, c.phone, c.vehicle_model, c.company, "2026-10-12", "11:00 AM",
                 service, "Authorized Service Center")


def _make_all(db, args) -> int:
    """One login per customer that has an e-mail and no account yet (one shared password, hashed once)."""
    linked = {(u.email or "").strip().lower() for u in db.query(User).all()}
    todo, seen = [], set()
    for c in db.query(Customer).order_by(Customer.id).all():
        e = (c.email or "").strip().lower()
        if e and e not in linked and e not in seen:
            seen.add(e)
            todo.append(c)
    print(f"Customers without a login: {len(todo)}")
    if not todo:
        return 0
    if not args.apply:
        print("Preview only - nothing was changed. Add --apply to create them.")
        return 0
    password = args.password or secrets.token_urlsafe(9)
    if len(password) < 8:
        print("Password must be at least 8 characters.")
        return 1
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    used = {u[0] for u in db.query(User.username).all()}
    for c in todo:
        base = re.sub(r"[^a-z0-9]+", ".", (c.customer_name or "").lower()).strip(".") or "customer"
        name, n = base, 1
        while name in used:
            n += 1
            name = f"{base}{n}"
        used.add(name)
        db.add(User(username=name, email=c.email.strip(), password=hashed,
                    full_name=c.customer_name or "", role="customer"))
    db.commit()
    print(f"{len(todo)} customer login(s) created. They all now appear in 'Quick customer access'.")
    print("Make sure .env has DEMO_LOGIN=1 and restart the API.")
    if args.bookings:
        print("(--bookings is ignored with --all; use it on the small demo set instead.)")
    if not args.password:
        print(f"Password for these accounts (shown once): {password}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="really create the accounts (default: preview only)")
    ap.add_argument("--count", type=int, default=5, help="how many demo customers (default 5)")
    ap.add_argument("--include", action="append", default=[], help="a customer name to give a login too (repeatable)")
    ap.add_argument("--all", action="store_true", help="give EVERY customer that has an e-mail a login (all show in the demo box)")
    ap.add_argument("--bookings", action="store_true", help="also add example bookings and a bill for each")
    ap.add_argument("--password", default="", help="one password for all the demo accounts (default: random, shown once)")
    args = ap.parse_args(argv)

    init_db()
    db = SessionLocal()
    try:
        if args.all:
            return _make_all(db, args)
        chosen = pick(db, max(1, args.count), args.include)
        if not chosen:
            print("No customer without a login was found.")
            return 1
        password = args.password or secrets.token_urlsafe(9)
        print(f"Demo customers ({len(chosen)}):")
        plan = []
        for c in chosen:
            u = _username(db, c.customer_name)
            plan.append((c, u))
            print(f"  {u:<28} {c.customer_name:<24} {c.company} {c.vehicle_model:<18} {c.risk_level}   <{c.email}>")
        if not args.apply:
            print("\nPreview only - nothing was changed. Add --apply to do it.")
            return 0
        made = 0
        for c, u in plan:
            ok, msg = register_user(u, c.email, password, c.customer_name, "customer")
            print(f"  {'created' if ok else 'NOT created'}: {u}" + ("" if ok else f" - {msg}"))
            if ok:
                made += 1
                if args.bookings:
                    add_bookings(c)
        print(f"\n{made} demo account(s) created" + (" with example bookings and a bill" if args.bookings else "") + ".")
        print("Make sure .env has DEMO_LOGIN=1 and restart the API: the login page then shows 'Quick customer access'.")
        if not args.password:
            print(f"Password for these accounts (shown once): {password}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
