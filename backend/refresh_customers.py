"""
backend/refresh_customers.py
AutoIntel AI - give the demo customers brand-new, UNIQUE names and details.

Every customer that is NOT linked to something real gets a new name, e-mail,
phone, city and vehicle readings (risk / predicted issue / recommended action
are recalculated from the new readings with the project's own predictor).
No name is used twice, and none matches a name that is kept.

Customers that are linked to something are left exactly as they are:
  * their e-mail is a login account's e-mail (so their dashboard keeps working)
  * their phone matches a booking (so their bookings and bills keep matching)
  * they have written feedback
The old notifications of changed customers are removed (they mention the old name).

Run from the project root:
    python -m backend.refresh_customers                  # preview only, nothing is changed
    python -m backend.refresh_customers --apply          # do it (a backup copy of the database is made first)
    python -m backend.refresh_customers --apply --seed 7 # different (but repeatable) set of names
New e-mails use example.com / example.org / example.net: reserved domains that can never receive mail.
"""

import argparse
import random
import re
import shutil
import sys
from datetime import datetime
from typing import Any, Dict, List, Set

from backend.database import SessionLocal, init_db
from backend.models import Customer, Feedback, Booking, Notification, User

FIRST = """Aarav Aditya Arjun Ayaan Vivaan Vihaan Reyansh Rohan Rahul Rishi Karthik Kiran Kabir Krish Dev Dhruv Nikhil Naveen
Pranav Pradeep Prakash Raghav Rajesh Ramesh Ravi Rohit Sachin Sameer Sandeep Sanjay Siddharth Suresh Tarun Uday Varun Vikas Vikram
Vinay Vishal Yash Harsh Gaurav Manoj Mohan Mukesh Nitin Omkar Parth Rakesh Sagar Shiva Srinivas Venkat Ajay Akash Amit Anil Arun
Ananya Aadhya Aanya Diya Isha Ishita Kavya Kiara Meera Myra Navya Nisha Pooja Priya Riya Saanvi Sanya Sara Shreya Sneha Tanvi
Trisha Vaishnavi Anjali Aparna Bhavana Deepa Divya Gayatri Harini Jyothi Kalyani Lakshmi Madhavi Mamta Neha Nandini Padma
Pallavi Radhika Rekha Sandhya Savitri Shruti Sowmya Swathi Uma Usha Vidya Yamini Zoya Farhan Imran Irfan Salman Zaid Ayesha Fatima
Gurpreet Harpreet Jaspreet Manpreet Simran Tejas Jayant Lokesh Mahesh Naresh Satish Hemant Chetan Girish Bharat Dinesh""".split()
LAST = """Sharma Verma Gupta Singh Kumar Patel Reddy Rao Nair Iyer Iyengar Menon Pillai Joshi Kulkarni Deshmukh Patil Shinde Jadhav Pawar
More Chavan Naidu Chowdhury Banerjee Mukherjee Chatterjee Ghosh Das Bose Sen Dutta Roy Mishra Tiwari Pandey Dubey Shukla Yadav
Chauhan Rathore Thakur Bhatt Mehta Shah Desai Modi Trivedi Kapoor Malhotra Khanna Arora Bhatia Sethi Chopra Bajaj Agarwal Jain Goyal
Mittal Singhal Saxena Srivastava Kaur Gill Sandhu Dhillon Bhatti Khan Ansari Siddiqui Qureshi Sheikh Hegde Shetty Kamath Bhat Prabhu
Gowda Murthy Swamy Varma Raju Babu Prasad Chandra Krishnan Subramanian Narayanan Raman Venkatesh Natarajan Balaji Ganesan
Sundaram Chettiar Mudaliar Gounder Thomas George Mathew Joseph Kurian Varghese Fernandes Dsouza Pereira Menezes Lobo Bhattacharya
Sarkar Mondal Biswas Mahapatra Pattnaik Mohanty Dash Nayak Behera Kashyap Borah Hazarika Thapa Lama Rawat Negi Bisht Joshi""".split()
CITIES = ["Hyderabad", "Bengaluru", "Chennai", "Mumbai", "Pune", "Delhi", "Kolkata", "Ahmedabad", "Jaipur", "Lucknow", "Kochi",
          "Visakhapatnam", "Vijayawada", "Coimbatore", "Indore", "Bhopal", "Nagpur", "Surat", "Chandigarh", "Mysuru",
          "Thiruvananthapuram", "Bhubaneswar", "Patna", "Guwahati", "Dehradun", "Nashik", "Madurai", "Warangal", "Tirupati", "Goa"]
DOMAINS = ["example.com", "example.org", "example.net"]


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _last10(value: Any) -> str:
    d = _digits(value)
    return d[-10:] if len(d) >= 10 else ""


def _norm_email(value: Any) -> str:
    return str(value or "").strip().lower()


def protected_ids(db) -> Set[int]:
    """Customers that must not change: linked to a login, a booking or feedback."""
    user_emails = {_norm_email(u.email) for u in db.query(User).all() if u.email}
    booking_phones = {_last10(b.phone) for b in db.query(Booking).all()} - {""}
    feedback_ids = {f.customer_id for f in db.query(Feedback).all()}
    keep: Set[int] = set()
    for c in db.query(Customer).all():
        if _norm_email(c.email) in user_emails or _last10(c.phone) in booking_phones or c.id in feedback_ids:
            keep.add(c.id)
    return keep


def _span(values: List[float], low: float, high: float):
    vals = [v for v in values if v not in (None, 0)]
    if len(vals) >= 5 and max(vals) > min(vals):
        return float(min(vals)), float(max(vals))
    return low, high


def _predict(row: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from backend.prediction import predict_vehicle
        out = predict_vehicle(row)
        if out.get("risk_level"):
            return out
    except Exception:
        pass
    from backend.prediction import _fallback_prediction
    return _fallback_prediction(row)


def plan(db, seed: int = 1) -> List[Dict[str, Any]]:
    rnd = random.Random(seed)
    customers = db.query(Customer).order_by(Customer.id).all()
    keep = protected_ids(db)
    used_names = {str(c.customer_name).strip().lower() for c in customers if c.id in keep}
    used_emails = {_norm_email(c.email) for c in customers if c.id in keep}
    used_phones = {_last10(c.phone) for c in customers if c.id in keep}

    names = [f"{f} {l}" for f in FIRST for l in LAST]
    rnd.shuffle(names)
    names = [n for n in names if n.lower() not in used_names]
    todo = [c for c in customers if c.id not in keep]
    if len(todo) > len(names):
        raise SystemExit("Not enough unique names to generate.")

    pairs = sorted({(c.company, c.vehicle_model) for c in customers if c.company and c.vehicle_model}) or [("BMW", "BMW X5"), ("Mercedes-Benz", "Mercedes C-Class")]
    histories = sorted({c.service_history for c in customers if c.service_history}) or ["Regular", "Needs Service"]
    insurances = sorted({c.insurance for c in customers if c.insurance}) or ["Active"]
    warranties = sorted({c.warranty for c in customers if c.warranty}) or ["Available"]
    plus91 = any(str(c.phone or "").startswith("+91") for c in customers)
    batt = _span([c.battery_health for c in customers], 30, 100)
    temp = _span([c.engine_temperature for c in customers], 80, 118)
    tyre = _span([c.tire_pressure for c in customers], 24, 38)
    brake = _span([c.brake_wear for c in customers], 8, 92)
    fuel = _span([c.fuel_efficiency for c in customers], 6, 20)

    changes: List[Dict[str, Any]] = []
    for c, name in zip(todo, names):
        first, last = name.split(" ", 1)
        email = f"{first}.{last}".lower().replace(" ", "") + "@" + rnd.choice(DOMAINS)
        n = 2
        while email in used_emails:
            email = f"{first}.{last}{n}".lower().replace(" ", "") + "@" + rnd.choice(DOMAINS)
            n += 1
        used_emails.add(email)
        while True:
            phone = str(rnd.choice("6789")) + "".join(rnd.choice("0123456789") for _ in range(9))
            if phone not in used_phones:
                used_phones.add(phone)
                break
        company, model = rnd.choice(pairs)
        age = rnd.randint(0, 12)
        row = {
            "vehicle_age": float(age),
            "mileage": float(max(1000, int(age * rnd.uniform(7000, 17000) + rnd.uniform(500, 6000)))),
            "battery_health": round(rnd.uniform(*batt), 1),
            "engine_temperature": round(rnd.uniform(*temp), 1),
            "tire_pressure": round(rnd.uniform(*tyre), 1),
            "brake_wear": round(rnd.uniform(*brake), 1),
            "fuel_efficiency": round(rnd.uniform(*fuel), 1),
        }
        pred = _predict(row)
        changes.append({
            "id": c.id, "old_name": c.customer_name,
            "customer_name": name, "email": email,
            "phone": f"+91{phone}" if plus91 else phone,
            "city": rnd.choice(CITIES), "company": company, "vehicle_model": model,
            **row,
            "service_history": rnd.choice(histories), "insurance": rnd.choice(insurances), "warranty": rnd.choice(warranties),
            "predicted_issue": pred.get("predicted_issue", "Not Predicted"),
            "risk_level": pred.get("risk_level", "Low"),
            "recommended_action": pred.get("recommended_action", "Regular maintenance recommended."),
            "reviewed": False,
        })
    return changes


def apply(db, changes: List[Dict[str, Any]]) -> int:
    ids = [ch["id"] for ch in changes]
    for ch in changes:
        c = db.query(Customer).filter(Customer.id == ch["id"]).first()
        for key, value in ch.items():
            if key not in ("id", "old_name"):
                setattr(c, key, value)
    if ids:
        for i in range(0, len(ids), 500):
            db.query(Notification).filter(Notification.customer_id.in_(ids[i:i + 500])).delete(synchronize_session=False)
    db.commit()
    return len(ids)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="really change the database (default: preview only)")
    ap.add_argument("--seed", type=int, default=1, help="a different number gives a different (repeatable) set of names")
    args = ap.parse_args(argv)

    init_db()
    db = SessionLocal()
    try:
        total = db.query(Customer).count()
        keep = protected_ids(db)
        changes = plan(db, args.seed)
        print(f"Customers in database : {total}")
        print(f"Kept unchanged (linked to a login, booking or feedback): {len(keep)}")
        print(f"Will get new unique names/details: {len(changes)}")
        for ch in changes[:8]:
            print(f"  #{ch['id']:<4} {ch['old_name']:<26} -> {ch['customer_name']:<24} {ch['company']} {ch['vehicle_model']:<22} {ch['risk_level']}")
        if not args.apply:
            print("\nPreview only - nothing was changed. Add --apply to do it.")
            return 0
        from backend.database import DATABASE_PATH
        if DATABASE_PATH and str(DATABASE_PATH) not in ("", ":memory:"):
            backup = f"{DATABASE_PATH}.backup-{datetime.now():%Y%m%d-%H%M%S}"
            shutil.copy2(str(DATABASE_PATH), backup)
            print(f"\nBackup saved: {backup}")
        done = apply(db, changes)
        names = [r[0].strip().lower() for r in db.query(Customer.customer_name).all()]
        print(f"Updated {done} customers. Duplicate names now: {len(names) - len(set(names))}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
