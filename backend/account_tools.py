"""
backend/account_tools.py
AutoIntel AI - see which accounts exist and fix an account's e-mail address.

"Forgot password" e-mails its code to the address saved on the account, so the
address typed on the login page must match one of these.

Run from the project root:
    python -m backend.account_tools list
    python -m backend.account_tools set-email --username admin --email you@gmail.com
    python -m backend.account_tools delete --username admin7
    python -m backend.account_tools check-links          # which customers can / cannot see their vehicle
    python -m backend.account_tools fix-links            # preview the repair
    python -m backend.account_tools fix-links --apply    # do it
Passwords are never shown.
"""

import argparse
import sys

from backend.database import SessionLocal, init_db
from backend.models import User


def list_accounts():
    db = SessionLocal()
    try:
        return [(u.username, u.role, u.email or "") for u in db.query(User).order_by(User.id).all()]
    finally:
        db.close()


def set_email(username: str, email: str):
    email = (email or "").strip()
    if "@" not in email:
        return False, "That does not look like an e-mail address."
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            return False, f"No account named '{username}'."
        from sqlalchemy import func
        clash = db.query(User).filter(func.lower(User.email) == email.lower(), User.id != user.id).first()
        if clash is not None:
            return False, f"'{clash.username}' already uses that e-mail address."
        user.email = email
        db.commit()
        return True, f"'{username}' now uses {email}."
    finally:
        db.close()


def delete_account(username: str):
    """Delete one account. Refuses to delete an administrator (promote someone else first, or use --allow-admin)."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            return False, f"No account named '{username}'."
        if (user.role or "").lower() == "admin":
            others = db.query(User).filter(User.role == "admin", User.id != user.id).count()
            if others == 0:
                return False, "That is the only administrator - it will not be deleted."
        db.delete(user)
        db.commit()
        return True, f"Account '{username}' deleted."
    finally:
        db.close()


def _norm_email(value) -> str:
    return str(value or "").strip().lower()


def _name_key(value) -> str:
    """'Aditya Verma', 'aditya_verma' and 'aditya_verma7' all become 'aditya verma'."""
    import re
    text = re.sub(r"\d+$", "", str(value or "").strip().lower())
    return re.sub(r"[\s_.\-]+", " ", text).strip()


def link_report():
    """A customer login sees the vehicle whose e-mail equals the login's e-mail. Which ones don't match?"""
    from backend.models import Customer
    db = SessionLocal()
    try:
        users = db.query(User).filter(User.role == "customer").order_by(User.id).all()
        customers = db.query(Customer).order_by(Customer.id).all()
        user_emails = {_norm_email(u.email) for u in users}
        cust_emails = {_norm_email(c.email) for c in customers}
        lonely_users = [(u.id, u.username, u.full_name or "", u.email or "") for u in users if _norm_email(u.email) not in cust_emails]
        lonely_customers = [(c.id, c.customer_name, c.email or "", f"{c.company} {c.vehicle_model}".strip())
                            for c in customers if _norm_email(c.email) not in user_emails]
        return len(users), len(customers), lonely_users, lonely_customers
    finally:
        db.close()


def plan_link_fix():
    """Pair each login that has no vehicle with an unclaimed vehicle of the same name (oldest with oldest)."""
    _, _, lonely_users, lonely_customers = link_report()
    by_name = {}
    for c in lonely_customers:
        by_name.setdefault(_name_key(c[1]), []).append(c)
    plan, left = [], []
    for u in lonely_users:
        pool = by_name.get(_name_key(u[1]) or _name_key(u[2]))
        if pool:
            c = pool.pop(0)
            plan.append((u[1], u[3], c[2], c[1], c[3]))      # username, old e-mail, new e-mail, customer, vehicle
        else:
            left.append(u)
    return plan, left


def apply_link_fix(plan):
    db = SessionLocal()
    done = 0
    try:
        for username, _old, new_email, _cust, _veh in plan:
            user = db.query(User).filter(User.username == username).first()
            if user is None:
                continue
            from sqlalchemy import func
            if db.query(User).filter(func.lower(User.email) == _norm_email(new_email), User.id != user.id).first():
                continue            # that e-mail already belongs to another login - never overwrite it
            user.email = new_email
            done += 1
        db.commit()
        return done
    finally:
        db.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="List accounts / fix an account's e-mail.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    se = sub.add_parser("set-email")
    se.add_argument("--username", required=True)
    se.add_argument("--email", required=True)
    de = sub.add_parser("delete")
    de.add_argument("--username", required=True)
    de.add_argument("--allow-admin", action="store_true", help="needed to delete an account whose role is admin")
    sub.add_parser("check-links")
    fx = sub.add_parser("fix-links")
    fx.add_argument("--apply", action="store_true", help="write the changes (without it, only a preview is shown)")
    args = parser.parse_args(argv)
    init_db()
    if args.cmd == "check-links":
        n_users, n_cust, lu, lc = link_report()
        print(f"{n_users} customer logins, {n_cust} vehicle records.")
        print(f"\nLogins whose e-mail matches NO vehicle record ({len(lu)}) - these customers see an empty dashboard:")
        for _id, username, name, email in lu[:40]:
            print(f"  {username:<24}{email}")
        if len(lu) > 40:
            print(f"  ... and {len(lu) - 40} more")
        print(f"\nVehicle records with NO login ({len(lc)}):")
        for _id, name, email, veh in lc[:40]:
            print(f"  {name:<24}{email:<34}{veh}")
        if len(lc) > 40:
            print(f"  ... and {len(lc) - 40} more")
        print("\nNext: python -m backend.account_tools fix-links   (preview the repair)")
        return 0
    if args.cmd == "fix-links":
        plan, left = plan_link_fix()
        print(f"{len(plan)} login(s) can be matched to an unclaimed vehicle of the same name:")
        for username, old, new, cust, veh in plan[:60]:
            print(f"  {username:<24}{old}  ->  {new}   ({cust}, {veh})")
        if len(plan) > 60:
            print(f"  ... and {len(plan) - 60} more")
        if left:
            print(f"\n{len(left)} login(s) have no unclaimed vehicle with the same name, e.g. " + ", ".join(u[1] for u in left[:8]))
        if not args.apply:
            print("\nPreview only - nothing was changed. Add --apply to write it.")
            return 0
        print(f"\nDone: {apply_link_fix(plan)} login e-mail(s) updated.")
        return 0
    if args.cmd == "list":
        rows = list_accounts()
        print(f"{'USERNAME':<24}{'ROLE':<10}E-MAIL")
        for name, role, email in rows:
            print(f"{name:<24}{role:<10}{email or '(none - password reset will not work)'}")
        print(f"\n{len(rows)} account(s).")
        return 0
    if args.cmd == "delete":
        rows = {r[0]: r for r in list_accounts()}
        row = rows.get(args.username)
        if row and row[1].lower() == "admin" and not args.allow_admin:
            print(f"'{args.username}' is an administrator. Add --allow-admin if you really want to delete it.")
            return 1
        ok, msg = delete_account(args.username)
        print(msg)
        return 0 if ok else 1
    ok, msg = set_email(args.username, args.email)
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
