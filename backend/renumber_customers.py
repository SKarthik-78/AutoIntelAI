"""
backend/renumber_customers.py
Give the customers the ids 1, 2, 3 ... (in their current order) with no gaps.

Everything that points to a customer id is updated too (notifications and feedback).
Notifications/feedback of customers that no longer exist are removed. Old report files
are named with the OLD ids, so they are moved to reports/old_reports_<time>/ (otherwise
an old report would show up under a different customer).

    python -m backend.renumber_customers            # preview, nothing is changed
    python -m backend.renumber_customers --apply    # do it (a backup copy of the database is made first)
    python -m backend.renumber_customers --first "Surya Karthik" --apply    # that customer becomes id 1, the rest follow
    python -m backend.renumber_customers --bookings --apply                 # ALSO number the service bookings 1, 2, 3 ...
(Bill numbers are built from the booking id, so bills already printed would carry the old numbers.)
Stop the API before running it.
"""

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import text

from backend.database import SessionLocal, init_db


def archive_reports(folder: Path) -> int:
    files = [p for p in Path(folder).glob("report_customer_*") if p.is_file()]
    if not files:
        return 0
    target = Path(folder) / f"old_reports_{datetime.now():%Y%m%d-%H%M%S}"
    target.mkdir(parents=True, exist_ok=True)
    for p in files:
        shutil.move(str(p), str(target / p.name))
    return len(files)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="really change the database (default: preview only)")
    ap.add_argument("--first", action="append", default=[], help="a customer name that should get the lowest id(s) (repeatable)")
    ap.add_argument("--bookings", action="store_true", help="also renumber the service bookings 1, 2, 3 ... (feedback is updated too)")
    ap.add_argument("--keep-reports", action="store_true", help="do not move the old report files")
    args = ap.parse_args(argv)

    init_db()
    db = SessionLocal()
    try:
        old_ids = [r[0] for r in db.execute(text("SELECT id FROM customers ORDER BY id")).fetchall()]
        if args.first:
            names = {n.strip().lower() for n in args.first}
            first = [r[0] for r in db.execute(text("SELECT id, customer_name FROM customers ORDER BY id")).fetchall()
                     if str(r[1] or "").strip().lower() in names]
            if not first:
                print(f"No customer named {', '.join(args.first)} was found - nothing to put first.")
            old_ids = first + [i for i in old_ids if i not in first]
        mapping = {old: new for new, old in enumerate(old_ids, 1)}
        changing = sum(1 for o, n in mapping.items() if o != n)
        orphan_notes = db.execute(text("SELECT COUNT(*) FROM notifications WHERE customer_id NOT IN (SELECT id FROM customers)")).scalar()
        orphan_fb = db.execute(text("SELECT COUNT(*) FROM feedback WHERE customer_id NOT IN (SELECT id FROM customers)")).scalar()
        print(f"Customers            : {len(old_ids)}  (ids now {min(old_ids) if old_ids else '-'} .. {max(old_ids) if old_ids else '-'})")
        print(f"Ids that will change : {changing}  (new ids 1 .. {len(old_ids)})")
        print(f"Orphan notifications/feedback to remove: {orphan_notes} / {orphan_fb}")
        b_old = [r[0] for r in db.execute(text("SELECT id FROM bookings ORDER BY id")).fetchall()] if args.bookings else []
        b_map = {old: new for new, old in enumerate(b_old, 1)}
        if args.bookings:
            print(f"Bookings             : {len(b_old)}  (ids now {min(b_old) if b_old else '-'} .. {max(b_old) if b_old else '-'}, "
                  f"{sum(1 for o, n in b_map.items() if o != n)} will change)")
        if not args.apply:
            print("\nPreview only - nothing was changed. Add --apply to do it.")
            return 0

        from backend.config import REPORT_FOLDER
        from backend.database import DATABASE_PATH
        if DATABASE_PATH and str(DATABASE_PATH) not in ("", ":memory:"):
            backup = f"{DATABASE_PATH}.backup-{datetime.now():%Y%m%d-%H%M%S}"
            shutil.copy2(str(DATABASE_PATH), backup)
            print(f"\nBackup saved: {backup}")

        db.execute(text("DELETE FROM notifications WHERE customer_id NOT IN (SELECT id FROM customers)"))
        db.execute(text("DELETE FROM feedback WHERE customer_id NOT IN (SELECT id FROM customers)"))
        offset = (max(old_ids) if old_ids else 0) + len(old_ids) + 1000      # park every id out of the way first
        db.execute(text("UPDATE customers SET id = id + :o"), {"o": offset})
        db.execute(text("UPDATE notifications SET customer_id = customer_id + :o"), {"o": offset})
        db.execute(text("UPDATE feedback SET customer_id = customer_id + :o"), {"o": offset})
        for old, new in mapping.items():
            for sql in ("UPDATE customers SET id = :n WHERE id = :o",
                        "UPDATE notifications SET customer_id = :n WHERE customer_id = :o",
                        "UPDATE feedback SET customer_id = :n WHERE customer_id = :o"):
                db.execute(text(sql), {"n": new, "o": old + offset})
        try:   # a table created with AUTOINCREMENT remembers its highest id
            db.execute(text("UPDATE sqlite_sequence SET seq = :n WHERE name = 'customers'"), {"n": len(old_ids)})
        except Exception:
            pass
        if args.bookings and b_old:
            boff = max(b_old) + len(b_old) + 1000
            db.execute(text("UPDATE bookings SET id = id + :o"), {"o": boff})
            db.execute(text("UPDATE feedback SET booking_id = booking_id + :o WHERE booking_id IS NOT NULL"), {"o": boff})
            for old, new in b_map.items():
                db.execute(text("UPDATE bookings SET id = :n WHERE id = :o"), {"n": new, "o": old + boff})
                db.execute(text("UPDATE feedback SET booking_id = :n WHERE booking_id = :o"), {"n": new, "o": old + boff})
            try:
                db.execute(text("UPDATE sqlite_sequence SET seq = :n WHERE name = 'bookings'"), {"n": len(b_old)})
            except Exception:
                pass
            print(f"Bookings are now numbered 1 .. {len(b_old)}.")
        db.commit()
        moved = 0 if args.keep_reports else archive_reports(REPORT_FOLDER)
        print(f"Done. Customers are now numbered 1 .. {len(old_ids)}. Old report files moved: {moved}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
