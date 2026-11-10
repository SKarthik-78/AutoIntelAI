"""AutoIntel AI - add PAST service records (with bills) for every service centre.

Why: a workshop's history is more than the registered customers. This script adds past, already-serviced bookings
for vehicles that belong to OTHER people (names that are not in the customers table), spread over every service
centre and over the last months, each with a complete bill (labour, parts, discount, GST) so the Bookings page,
the bills, the analytics and the revenue figures have real-looking history to show.

The records are SAMPLE data (invented names and phone numbers). Every row is tagged "[HIST]" in bill_notes, so:
    python tools/seed_service_history.py                 add the history (8 per centre, last 18 months)
    python tools/seed_service_history.py --per-centre 15 more per centre
    python tools/seed_service_history.py --months 24     go further back
    python tools/seed_service_history.py --reset         remove ONLY the [HIST] rows, then add again
    python tools/seed_service_history.py --remove        remove ONLY the [HIST] rows and stop
    python tools/seed_service_history.py --dry-run       show what would be added, change nothing
    python tools/seed_service_history.py --pending 12    add 12 vehicles WAITING for service (status Booked, no bill yet)
    python tools/seed_service_history.py --pending 12 --reset    replace the earlier waiting ones
    python tools/seed_service_history.py --remove-pending        remove only the waiting ones added this way
It never touches real bookings or customers, and running it twice does not double the data (use --reset to redo).
A CSV of what was added (with the bill totals) is written to reports/service_history.csv.
"""
from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TAG = "[HIST]"
PEND_TAG = "[PEND]"
SLOTS = ["09:00 AM", "10:00 AM", "11:00 AM", "12:00 PM", "02:00 PM", "03:00 PM", "04:00 PM", "05:00 PM"]
GST = 18.0

# (labour charge, lowest parts bill, highest parts bill) per job; the labour matches frontend/invoice.py
SERVICES: Dict[str, Tuple[int, int, int]] = {
    "General service": (1500, 1800, 4500),
    "Oil & filter change": (800, 2200, 5200),
    "Brake inspection / repair": (1200, 3500, 14000),
    "Battery check / replacement": (300, 0, 18000),
    "Tire service & alignment": (900, 600, 16000),
    "Engine / cooling system check": (1000, 500, 9000),
    "AC service": (1200, 900, 6500),
    "Full vehicle inspection": (1000, 0, 1500),
}
# how often each job is picked (routine jobs are more common than big repairs)
WEIGHTS = {
    "General service": 22, "Oil & filter change": 20, "Brake inspection / repair": 12, "Battery check / replacement": 8,
    "Tire service & alignment": 12, "Engine / cooling system check": 8, "AC service": 10, "Full vehicle inspection": 8,
}
VEHICLES = [
    ("BMW", "BMW 3 Series", 1.00), ("BMW", "BMW X3", 1.05), ("BMW", "BMW X5", 1.20),
    ("Mercedes-Benz", "Mercedes C-Class", 1.05), ("Mercedes-Benz", "Mercedes GLC", 1.10),
    ("Mercedes-Benz", "Mercedes S-Class", 1.35),
]
FIRST = [
    "Aarav", "Vivaan", "Aditya", "Arjun", "Rohan", "Kabir", "Ishaan", "Karan", "Rahul", "Siddharth", "Varun", "Manish",
    "Harsh", "Pranav", "Yash", "Nitin", "Deepak", "Suresh", "Ramesh", "Mahesh", "Anil", "Vijay", "Sanjay", "Ajay",
    "Ananya", "Diya", "Isha", "Kavya", "Meera", "Neha", "Pooja", "Riya", "Sneha", "Tanvi", "Priya", "Divya", "Shreya",
    "Anjali", "Lakshmi", "Sunita", "Rekha", "Swati", "Nisha", "Pallavi", "Bhavna", "Kriti", "Aditi", "Radhika",
]
LAST = [
    "Sharma", "Verma", "Gupta", "Iyer", "Nair", "Reddy", "Rao", "Patel", "Shah", "Mehta", "Desai", "Joshi", "Kulkarni",
    "Bose", "Das", "Mukherjee", "Banerjee", "Chatterjee", "Singh", "Kapoor", "Malhotra", "Khanna", "Bhatia", "Chopra",
    "Menon", "Pillai", "Naidu", "Chowdary", "Agarwal", "Jain", "Saxena", "Tiwari", "Mishra", "Pandey", "Thakur",
    "Rathore", "Shekhawat", "Hegde", "Shetty", "Kamath", "Patil", "Deshmukh", "Bhosale", "Yadav", "Ghosh", "Sen",
]


def _money_round(x: float, step: int = 10) -> int:
    return int(round(x / step) * step)


def build_bill(rng: random.Random, jobs: List[str], brand_factor: float) -> Dict[str, float]:
    labour = 0
    parts = 0
    for job in jobs:
        base_labour, lo, hi = SERVICES[job]
        labour += _money_round(base_labour * rng.uniform(0.95, 1.20), 50)
        if hi:
            # most parts bills are in the lower half of the range; a few are a big repair
            parts += _money_round((lo + (hi - lo) * (rng.random() ** 1.8)) * brand_factor, 10)
    subtotal = labour + parts
    roll = rng.random()
    discount = 0
    if roll > 0.90:
        discount = _money_round(subtotal * 0.10, 10)    # loyalty / festival offer
    elif roll > 0.70:
        discount = _money_round(subtotal * 0.05, 10)
    return {"labour_charge": float(labour), "parts_charge": float(parts), "discount": float(discount), "gst_percent": GST}


def bill_total(b: Dict[str, float]) -> Dict[str, float]:
    """Same arithmetic as frontend/invoice.compute_bill (tested to agree), kept local so the script has no UI import."""
    try:
        from frontend.invoice import compute_bill
        r = compute_bill(b["labour_charge"], b["parts_charge"], b["discount"], b["gst_percent"])
        return {k: float(v) for k, v in r.items()}
    except Exception:
        sub = b["labour_charge"] + b["parts_charge"]
        disc = min(b["discount"], sub)
        taxable = sub - disc
        gst = round(taxable * b["gst_percent"] / 100, 2)
        return {"subtotal": sub, "discount": disc, "taxable": taxable, "gst_amount": gst, "total": round(taxable + gst, 2)}


def make_records(centres: List[Any], per_centre: int, months: int, seed: int, taken_names: Set[str],
                 today: Optional[date] = None) -> List[Dict[str, Any]]:
    """The invented past bookings (plain dicts); pure function, so it is easy to test."""
    rng = random.Random(seed)
    today = today or date.today()
    start = today - timedelta(days=max(30, int(months * 30.4)))
    names = set(taken_names)
    phones: Set[str] = set()
    jobs_pool = list(SERVICES)
    weights = [WEIGHTS[j] for j in jobs_pool]
    out: List[Dict[str, Any]] = []

    def new_name() -> str:
        for _ in range(500):
            n = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            if n.lower() not in names:
                names.add(n.lower())
                return n
        for _ in range(5000):                                        # pool used up: add a middle initial
            n = f"{rng.choice(FIRST)} {rng.choice('ABCDEFGHIJKLMNOPRSTV')}. {rng.choice(LAST)}"
            if n.lower() not in names:
                break
        names.add(n.lower())
        return n

    def new_phone() -> str:
        while True:
            p = f"+91 {rng.choice('6789')}{''.join(rng.choice('0123456789') for _ in range(9))}"
            if p not in phones:
                phones.add(p)
                return p

    for centre in centres:
        brands = [b.strip().lower() for b in str(getattr(centre, "brands", "") or "").split(",") if b.strip()]
        allowed = [v for v in VEHICLES if not brands or v[0].lower() in brands] or VEHICLES
        label = f"{centre.name} - {', '.join(x for x in (centre.area, centre.city) if x)}"
        for k in range(per_centre):
            company, model, factor = rng.choice(allowed)
            n_jobs = rng.choices([1, 2, 3], weights=[62, 30, 8])[0]
            jobs: List[str] = []
            while len(jobs) < n_jobs:
                j = rng.choices(jobs_pool, weights=weights)[0]
                if j not in jobs:
                    jobs.append(j)
            day = start + timedelta(days=rng.randint(0, (today - timedelta(days=1) - start).days))
            slot = rng.choice(SLOTS)
            hh = datetime.strptime(slot, "%I:%M %p")
            serviced_at = datetime.combine(day, hh.time()) + timedelta(hours=rng.randint(3, 7), minutes=rng.randint(0, 50))
            serviced_at = min(serviced_at, datetime.combine(day, datetime.strptime('08:30 PM', '%I:%M %p').time()))  # same day
            bill = build_bill(rng, jobs, factor)
            out.append({
                "customer_name": new_name(), "phone": new_phone(), "company": company, "vehicle_model": model,
                "service_type": " + ".join(jobs), "booking_date": day.isoformat(), "booking_time": slot,
                "dealer_name": label, "center_id": getattr(centre, "id", None), "status": "Serviced",
                **bill, "bill_notes": f"{TAG} Past service record · invoice H{centre.id or 0:03d}-{k + 1:03d}",
                "serviced_at": serviced_at, "created_at": datetime.combine(day - timedelta(days=rng.randint(1, 6)), hh.time()),
                "city": getattr(centre, "city", ""),
            })
    out.sort(key=lambda r: (r["booking_date"], r["booking_time"]))
    return out


def make_pending(centres: List[Any], n: int, seed: int, taken_names: Set[str],
                 today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Vehicles waiting for service: status Booked, no bill yet. About a quarter are already overdue."""
    rng = random.Random(seed + 7)
    today = today or date.today()
    names = set(taken_names)
    phones: Set[str] = set()
    used_slots: Set[Tuple[Any, str, str]] = set()
    jobs_pool = list(SERVICES)
    weights = [WEIGHTS[j] for j in jobs_pool]
    out: List[Dict[str, Any]] = []
    order = list(centres)
    rng.shuffle(order)
    for k in range(max(0, n)):
        centre = order[k % len(order)]
        brands = [b.strip().lower() for b in str(getattr(centre, "brands", "") or "").split(",") if b.strip()]
        allowed = [v for v in VEHICLES if not brands or v[0].lower() in brands] or VEHICLES
        company, model, _f = rng.choice(allowed)
        for _ in range(200):
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            if name.lower() not in names:
                names.add(name.lower())
                break
        else:
            for _ in range(5000):
                name = f"{rng.choice(FIRST)} {rng.choice('ABCDEFGHIJKLMNOPRSTV')}. {rng.choice(LAST)}"
                if name.lower() not in names:
                    break
            names.add(name.lower())
        while True:
            phone = f"+91 {rng.choice('6789')}{''.join(rng.choice('0123456789') for _ in range(9))}"
            if phone not in phones:
                phones.add(phone)
                break
        jobs: List[str] = []
        for _ in range(rng.choices([1, 2], weights=[75, 25])[0]):
            j = rng.choices(jobs_pool, weights=weights)[0]
            if j not in jobs:
                jobs.append(j)
        for _ in range(100):                                    # one vehicle per centre, day and time
            if rng.random() < 0.25:
                day = today - timedelta(days=rng.randint(1, 7))     # overdue: booked, never serviced
            else:
                day = today + timedelta(days=rng.randint(0, 14))
            slot = rng.choice(SLOTS)
            if (centre.id, day.isoformat(), slot) not in used_slots:
                used_slots.add((centre.id, day.isoformat(), slot))
                break
        label = f"{centre.name} - {', '.join(x for x in (centre.area, centre.city) if x)}"
        hh = datetime.strptime(slot, "%I:%M %p")
        out.append({
            "customer_name": name, "phone": phone, "company": company, "vehicle_model": model,
            "service_type": " + ".join(jobs), "booking_date": day.isoformat(), "booking_time": slot,
            "dealer_name": label, "center_id": getattr(centre, "id", None), "status": "Booked",
            "labour_charge": 0.0, "parts_charge": 0.0, "discount": 0.0, "gst_percent": GST,
            "bill_notes": f"{PEND_TAG} Waiting for service", "serviced_at": None,
            "created_at": datetime.combine(min(day, today) - timedelta(days=rng.randint(1, 5)), hh.time()),
            "city": getattr(centre, "city", ""),
        })
    out.sort(key=lambda r: (r["booking_date"], r["booking_time"]))
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-centre", type=int, default=8, help="past bookings added for every centre (default 8)")
    ap.add_argument("--months", type=int, default=18, help="how far back the history goes (default 18)")
    ap.add_argument("--seed", type=int, default=2026, help="random seed: the same number gives the same data")
    ap.add_argument("--reset", action="store_true", help="delete the [HIST] rows first, then add them again")
    ap.add_argument("--remove", action="store_true", help="delete the [HIST] rows and stop")
    ap.add_argument("--pending", type=int, default=None, metavar="N",
                    help="add N vehicles WAITING for service (status Booked) instead of the history")
    ap.add_argument("--remove-pending", action="store_true", help="delete the waiting ones added with --pending")
    ap.add_argument("--dry-run", action="store_true", help="only show the summary; change nothing")
    ap.add_argument("--csv", default=str(ROOT / "reports" / "service_history.csv"), help="where to write the CSV copy")
    args = ap.parse_args(argv)

    from backend.database import SessionLocal, init_db
    from backend.models import Booking, Customer, ServiceCenter

    init_db()      # creates missing tables / columns and the sample centres on a brand-new database
    db = SessionLocal()
    try:
        # ---- vehicles waiting for service (status Booked) ----
        if args.remove_pending or args.pending is not None:
            waiting = db.query(Booking).filter(Booking.bill_notes.like(f"{PEND_TAG}%"), Booking.status == "Booked")
            have = waiting.count()
            if args.remove_pending or args.reset:
                if have and not args.dry_run:
                    waiting.delete(synchronize_session=False)
                    db.commit()
                print(f"Removed {have} waiting booking(s).")
                have = 0
                if args.remove_pending:
                    return 0
            if have:
                print(f"{have} waiting bookings are already in the database - nothing added. Use --reset to redo them.")
                return 0
            centres = db.query(ServiceCenter).order_by(ServiceCenter.city, ServiceCenter.name).all()
            if not centres:
                print("No service centres found. Add centres first (dashboard > Service centres), then run this again.")
                return 1
            taken = {str(n).lower() for (n,) in db.query(Customer.customer_name).all()}
            taken |= {str(n).lower() for (n,) in db.query(Booking.customer_name).all()}
            rows = make_pending(centres, max(1, int(args.pending or 0)), args.seed, taken)
            if not args.dry_run:
                has_cid = hasattr(Booking, "center_id")
                for r in rows:
                    data = {k: v for k, v in r.items() if k not in ("city", "center_id")}
                    if has_cid:
                        data["center_id"] = r["center_id"]
                    db.add(Booking(**data))
                db.commit()
            overdue = sum(1 for r in rows if r["booking_date"] < date.today().isoformat())
            verb = "Would add" if args.dry_run else "Added"
            print(f"{verb} {len(rows)} vehicles waiting for service ({overdue} overdue, {len(rows) - overdue} upcoming) "
                  f"across {len({r['center_id'] for r in rows})} service centres. Mark them Serviced on the Bookings page.")
            return 0

        existing = db.query(Booking).filter(Booking.bill_notes.like(f"{TAG}%")).count()
        if args.remove or args.reset:
            if existing and not args.dry_run:
                db.query(Booking).filter(Booking.bill_notes.like(f"{TAG}%")).delete(synchronize_session=False)
                db.commit()
            print(f"Removed {existing} history booking(s).")
            existing = 0
            if args.remove:
                return 0
        if existing:
            print(f"{existing} history bookings are already in the database - nothing added. Use --reset to redo them.")
            return 0

        centres = db.query(ServiceCenter).order_by(ServiceCenter.city, ServiceCenter.name).all()
        if not centres:
            print("No service centres found. Add centres first (dashboard > Service centres), then run this again.")
            return 1
        taken = {str(n).lower() for (n,) in db.query(Customer.customer_name).all()}
        taken |= {str(n).lower() for (n,) in db.query(Booking.customer_name).all()}
        rows = make_records(centres, max(1, args.per_centre), max(1, args.months), args.seed, taken)

        has_center_id = hasattr(Booking, "center_id")
        if not args.dry_run:
            for r in rows:
                data = {k: v for k, v in r.items() if k not in ("city", "center_id")}
                if has_center_id:
                    data["center_id"] = r["center_id"]
                db.add(Booking(**data))
            db.commit()
    finally:
        db.close()

    # ---- summary + CSV
    totals = [bill_total(r) for r in rows]
    revenue = sum(t["total"] for t in totals)
    by_city: Dict[str, List[float]] = defaultdict(list)
    for r, t in zip(rows, totals):
        by_city[r["city"]].append(t["total"])
    verb = "Would add" if args.dry_run else "Added"
    print(f"{verb} {len(rows)} past service bookings for {len({r['center_id'] for r in rows})} service centres "
          f"({args.per_centre} each, last {args.months} months).")
    print(f"Total billed (incl. GST): Rs {revenue:,.2f}   average bill: Rs {revenue / max(1, len(rows)):,.2f}")
    print("City            bookings   billed (Rs)")
    for city in sorted(by_city):
        print(f"  {city:<14}{len(by_city[city]):>8}   {sum(by_city[city]):>12,.2f}")
    if not args.dry_run:
        path = Path(args.csv)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["Invoice", "Date", "Time", "Customer", "Phone", "Vehicle", "Service centre", "City", "Services",
                        "Labour", "Parts", "Discount", "GST %", "GST amount", "Total", "Serviced at"])
            for r, t in zip(rows, totals):
                w.writerow([r["bill_notes"].split("invoice ")[-1], r["booking_date"], r["booking_time"], r["customer_name"],
                            r["phone"], r["vehicle_model"], r["dealer_name"], r["city"], r["service_type"],
                            r["labour_charge"], r["parts_charge"], t["discount"], r["gst_percent"], t["gst_amount"],
                            t["total"], r["serviced_at"].strftime("%Y-%m-%d %H:%M")])
        print(f"CSV copy: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
