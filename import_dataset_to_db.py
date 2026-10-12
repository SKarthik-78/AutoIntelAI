"""
import_dataset_to_db.py
AutoIntel AI - Bulk-import a vehicle dataset into the live database.
==============================================================
The dashboard reads the Excel/CSV dataset directly, but the API, the
Customer Management page and the Profile page read the `customers`
table. Until you run this importer that table is EMPTY, so those pages
show nothing (an unused autointel.db really does have 0 customers).

Usage (run from the project root):

    python import_dataset_to_db.py                     # uses dataset/ from backend/config.py
    python import_dataset_to_db.py "AutoIntelAI_250_User_Vehicle_Details.xlsx"
    python import_dataset_to_db.py data.csv --dry-run
    python import_dataset_to_db.py data.csv --limit 20

Flags:
    --limit N           only import the first N rows
    --dry-run           show what would happen, write nothing
    --allow-duplicates  import rows even if that e-mail is already a customer

What changed from the old version:
- It is now SAFE TO RE-RUN. Rows whose e-mail already exists (in the
  database, or earlier in the same file) are skipped by default. Before,
  running it twice silently inserted every row twice, and even
  --skip-existing didn't catch duplicates inside one file.
  (--skip-existing is still accepted and now simply the default.)
- The dataset path is optional (falls back to backend/config.py's dataset).
- It prints which database file it wrote to and the row count before/after.

How this connects to who can see what: customers only see records whose
e-mail equals THEIR account's e-mail, so to see an imported vehicle a
customer must register with that same e-mail (admins see everything).
Rows with no e-mail are visible to admins only.

Columns with no equivalent on the `customers` table (Manufacturing Year,
Fuel Type, Transmission, Vehicle Number, User ID) are dropped, and
insurance/warranty - which the dataset does not contain - get the
model's default placeholders ("Active" / "Available").
"""

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set, Tuple

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Maps the dataset's Capitalized column names -> the DB's snake_case fields.
COLUMN_MAP = {
    "Owner Name": "customer_name",
    "Email": "email",
    "Phone": "phone",
    "City": "city",
    "Company": "company",
    "Vehicle Model": "vehicle_model",
    "Vehicle Age (Years)": "vehicle_age",
    "Mileage (km)": "mileage",
    "Battery Health (%)": "battery_health",
    "Engine Temperature (°C)": "engine_temperature",
    "Tire Pressure (PSI)": "tire_pressure",
    "Brake Wear (%)": "brake_wear",
    "Fuel Efficiency (km/L)": "fuel_efficiency",
    "Service History": "service_history",
    "Predicted Issue": "predicted_issue",
    "Risk Level": "risk_level",
    "Recommended Action": "recommended_action",
}

NUMERIC_FIELDS = {
    "vehicle_age", "mileage", "battery_health", "engine_temperature",
    "tire_pressure", "brake_wear", "fuel_efficiency",
}


def _load_dataframe(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in (".xlsx", ".xls"):
        return pd.read_excel(path)
    return pd.read_csv(path)


def row_to_customer_kwargs(row: "pd.Series") -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {}
    for src_col, db_field in COLUMN_MAP.items():
        value = row.get(src_col)
        if pd.isna(value):
            value = 0 if db_field in NUMERIC_FIELDS else ""
        if db_field in NUMERIC_FIELDS:
            try:
                value = float(value)
            except (TypeError, ValueError):
                value = 0.0
        else:
            value = str(value).strip()
        kwargs[db_field] = value

    if not kwargs.get("predicted_issue"):
        kwargs["predicted_issue"] = "Not Predicted"
    if not kwargs.get("risk_level"):
        kwargs["risk_level"] = "Low"
    kwargs["insurance"] = "Active"
    kwargs["warranty"] = "Available"
    return kwargs


def plan_import(
    rows: Iterable[Dict[str, Any]], existing_emails: Set[str], allow_duplicates: bool = False
) -> Tuple[List[Dict[str, Any]], int]:
    """Decide which rows to insert. Returns (rows_to_insert, skipped_duplicates).
    A row is a duplicate if its (case-insensitive) e-mail is already in
    `existing_emails` or appeared earlier in `rows`. Rows with no e-mail are
    never treated as duplicates of each other."""
    seen = set(existing_emails)
    out: List[Dict[str, Any]] = []
    skipped = 0
    for kw in rows:
        key = str(kw.get("email", "")).strip().lower()
        if key and not allow_duplicates:
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
        out.append(kw)
    return out, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset_path", nargs="?", help="Path to the .xlsx or .csv dataset (default: from backend/config.py)")
    parser.add_argument("--limit", type=int, default=None, help="Only import the first N rows")
    parser.add_argument("--dry-run", action="store_true", help="Preview only, no DB writes")
    parser.add_argument("--allow-duplicates", action="store_true", help="Import rows even if the e-mail already exists")
    parser.add_argument("--skip-existing", action="store_true", help=argparse.SUPPRESS)  # old flag; now the default
    args = parser.parse_args()

    try:
        from backend.config import CSV_DATASET, EXCEL_DATASET
        from backend.database import DATABASE_PATH, SessionLocal, init_db
        from backend.models import Customer
    except Exception as exc:
        print(f"ERROR: could not import backend modules: {type(exc).__name__}: {exc}")
        print("Run this script from the AutoIntelAI project root.")
        return 1

    if args.dataset_path:
        dataset_path = Path(args.dataset_path)
    else:
        dataset_path = next((p for p in (CSV_DATASET, EXCEL_DATASET) if p.exists()), CSV_DATASET)
    if not dataset_path.exists():
        print(f"ERROR: file not found: {dataset_path}")
        return 1

    print(f"Loading dataset: {dataset_path}")
    df = _load_dataframe(dataset_path)
    if args.limit:
        df = df.head(args.limit)
    print(f"Rows in file: {len(df)}")

    missing_cols = [c for c in COLUMN_MAP if c not in df.columns]
    if missing_cols:
        print(f"WARNING: dataset is missing expected columns (they default to blank/0): {missing_cols}")

    init_db()  # make sure tables/columns exist (also migrates an older database file)
    db = SessionLocal()
    inserted = skipped = 0
    try:
        before = db.query(Customer).count()
        existing = {str(e[0]).strip().lower() for e in db.query(Customer.email).all() if e[0]}

        all_rows = [row_to_customer_kwargs(row) for _, row in df.iterrows()]
        to_insert, skipped = plan_import(all_rows, existing, args.allow_duplicates)
        no_email = sum(1 for r in to_insert if not r.get("email"))

        if args.dry_run:
            for kw in to_insert[:20]:
                print(f"  [dry-run] would insert: {kw['customer_name']} | {kw['vehicle_model']} | {kw['email']}")
            if len(to_insert) > 20:
                print(f"  [dry-run] ... and {len(to_insert) - 20} more")
        else:
            db.add_all(Customer(**kw) for kw in to_insert)
            db.commit()
        inserted = len(to_insert)
        after = before if args.dry_run else db.query(Customer).count()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print("=" * 60)
    print(f"Database file : {DATABASE_PATH}")
    print(f"Customers     : {before} -> {after}")
    print(f"Inserted: {inserted}   Skipped (e-mail already exists): {skipped}")
    if no_email:
        print(f"Note: {no_email} imported row(s) have no e-mail - only admins can see those.")
    if args.dry_run:
        print("(dry run - nothing was written)")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
