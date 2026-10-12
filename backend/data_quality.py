"""
backend/data_quality.py - check (and optionally clean) the vehicle data.

    python -m backend.data_quality                        # report on dataset/vehicle_dataset.csv + the database
    python -m backend.data_quality --fix                  # also write a cleaned COPY: dataset/vehicle_dataset_clean.csv
    python -m backend.data_quality --csv other.csv --no-db

It never changes your original CSV or the database. It reports:
  * exact duplicate rows and repeated vehicles (same e-mail + company + model)
  * missing values in required columns
  * numbers outside believable ranges (battery 0-100 %, brake wear 0-100 %, engine -40..250 C ...)
  * malformed e-mail addresses / phone numbers
  * labels written in different ways ("tata" / "Tata " / "TATA") and unknown Risk Level values
--fix repairs what can be repaired safely (trim spaces, unify spelling of a category to its most common
form, drop exact duplicates) and blanks impossible numbers; rows still missing a key value are dropped.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from backend.retrain import CATEGORICAL, DEFAULT_CSV, NUMERIC, RISK_LABELS, TARGET

RANGES: Dict[str, Tuple[float, float]] = {
    "Vehicle Age (Years)": (0, 40), "Mileage (km)": (0, 2_000_000), "Battery Health (%)": (0, 100),
    "Engine Temperature (°C)": (-40, 250), "Tire Pressure (PSI)": (5, 100), "Brake Wear (%)": (0, 100),
    "Fuel Efficiency (km/L)": (0, 100),
}
DB_RANGES = {"battery_health": (0, 100), "engine_temperature": (-40, 250), "tire_pressure": (5, 100),
             "brake_wear": (0, 100), "fuel_efficiency": (0, 100), "vehicle_age": (0, 40), "mileage": (0, 2_000_000)}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE = re.compile(r"^\+?[0-9][0-9 \-]{6,18}[0-9]$")


def _norm(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v)).strip().lower()


def check_frame(df: pd.DataFrame, ranges: Dict[str, Tuple[float, float]] = RANGES) -> Dict[str, Any]:
    """Quality report for a DataFrame. Pure function - nothing is modified."""
    issues: Dict[str, Any] = {"rows": int(len(df))}
    issues["exact_duplicate_rows"] = int(df.duplicated().sum())
    key_cols = [c for c in ("Email", "Company", "Vehicle Model") if c in df.columns]
    if len(key_cols) == 3:
        issues["repeated_vehicles"] = int(df.assign(_k=df[key_cols].astype(str).apply(lambda r: "|".join(map(_norm, r)), axis=1))
                                          .duplicated("_k").sum())
    missing = {c: int(df[c].isna().sum() + (df[c].astype(str).str.strip() == "").sum())
               for c in list(CATEGORICAL) + list(NUMERIC) if c in df.columns}
    issues["missing_values"] = {c: n for c, n in missing.items() if n}
    bad_range: Dict[str, int] = {}
    for col, (lo, hi) in ranges.items():
        if col in df.columns:
            nums = pd.to_numeric(df[col], errors="coerce")
            n = int(((nums < lo) | (nums > hi)).sum() + (nums.isna() & df[col].notna() & (df[col].astype(str).str.strip() != "")).sum())
            if n:
                bad_range[col] = n
    issues["out_of_range_or_not_numeric"] = bad_range
    if "Email" in df.columns:
        issues["bad_emails"] = int((~df["Email"].astype(str).str.strip().str.match(_EMAIL) & df["Email"].notna()).sum())
    if "Phone" in df.columns:
        issues["bad_phones"] = int((~df["Phone"].astype(str).str.strip().str.match(_PHONE) & df["Phone"].notna()).sum())
    spelling: Dict[str, List[List[str]]] = {}
    for col in CATEGORICAL:
        if col in df.columns:
            groups: Dict[str, set] = {}
            for v in df[col].dropna().astype(str):
                groups.setdefault(_norm(v), set()).add(v)
            clash = [sorted(g) for g in groups.values() if len(g) > 1]
            if clash:
                spelling[col] = clash[:10]
    issues["inconsistent_spelling"] = spelling
    if TARGET in df.columns:
        bad = df[TARGET].dropna().astype(str).str.strip()
        issues["unknown_risk_labels"] = sorted(set(bad) - set(RISK_LABELS))[:10]
    problems = (issues["exact_duplicate_rows"] + issues.get("repeated_vehicles", 0) + sum(issues["missing_values"].values())
                + sum(bad_range.values()) + issues.get("bad_emails", 0) + issues.get("bad_phones", 0)
                + len(spelling) + len(issues.get("unknown_risk_labels", [])))
    issues["clean"] = problems == 0
    return issues


def clean_frame(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """Return (cleaned copy, what was done)."""
    out = df.copy()
    done = {"trimmed_text_cells": 0, "spellings_unified": 0, "impossible_numbers_blanked": 0,
            "duplicates_dropped": 0, "rows_dropped_missing_values": 0}
    for col in out.columns:
        if out[col].dtype == object:
            before = out[col].copy()
            out[col] = out[col].apply(lambda v: re.sub(r"\s+", " ", v).strip() if isinstance(v, str) else v)
            done["trimmed_text_cells"] += int((before != out[col]).sum())
    for col in CATEGORICAL:
        if col in out.columns:
            common: Dict[str, str] = {}
            for key, grp in out[col].dropna().astype(str).groupby(out[col].dropna().astype(str).map(_norm)):
                common[key] = grp.value_counts().index[0]
            new = out[col].map(lambda v: common.get(_norm(v), v) if pd.notna(v) else v)
            done["spellings_unified"] += int((new.astype(str) != out[col].astype(str)).sum())
            out[col] = new
    for col, (lo, hi) in RANGES.items():
        if col in out.columns:
            nums = pd.to_numeric(out[col], errors="coerce")
            bad = (nums < lo) | (nums > hi)
            done["impossible_numbers_blanked"] += int(bad.sum())
            out[col] = nums.mask(bad)
    if TARGET in out.columns:
        out[TARGET] = out[TARGET].astype(str).str.strip().str.title().where(out[TARGET].notna())
    n = len(out)
    out = out.drop_duplicates()
    done["duplicates_dropped"] = n - len(out)
    required = [c for c in list(CATEGORICAL) + list(NUMERIC) if c in out.columns]
    n = len(out)
    out = out.dropna(subset=required)
    done["rows_dropped_missing_values"] = n - len(out)
    return out.reset_index(drop=True), done


def check_database() -> Dict[str, Any]:
    from backend.customer import get_customers
    rows = get_customers()
    df = pd.DataFrame(rows)
    if df.empty:
        return {"rows": 0, "clean": True}
    rename = {"email": "Email", "phone": "Phone", "company": "Company", "vehicle_model": "Vehicle Model"}
    report = check_frame(df.rename(columns=rename).drop(columns=[c for c in ("service_history",) if c in df.columns]), ranges={})
    bad = {k: int(((pd.to_numeric(df[k], errors="coerce") < lo) | (pd.to_numeric(df[k], errors="coerce") > hi)).sum())
           for k, (lo, hi) in DB_RANGES.items() if k in df.columns}
    report["out_of_range_or_not_numeric"] = {k: v for k, v in bad.items() if v}
    report["clean"] = report["clean"] and not report["out_of_range_or_not_numeric"]
    return report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default=str(DEFAULT_CSV))
    ap.add_argument("--fix", action="store_true", help="write a cleaned copy next to the CSV (<name>_clean.csv)")
    ap.add_argument("--no-db", action="store_true", help="skip the database check")
    args = ap.parse_args(argv)
    result: Dict[str, Any] = {}
    path = Path(args.csv)
    if path.exists():
        df = pd.read_csv(path, encoding="utf-8")
        result["csv"] = check_frame(df)
        if args.fix:
            cleaned, done = clean_frame(df)
            target = path.with_name(path.stem + "_clean.csv")
            cleaned.to_csv(target, index=False, encoding="utf-8")
            result["fix"] = {**done, "rows_after": int(len(cleaned)), "written_to": str(target),
                             "after_check": check_frame(cleaned)}
    else:
        result["csv"] = f"not found: {path}"
    if not args.no_db:
        try:
            result["database"] = check_database()
        except Exception as exc:
            result["database"] = f"could not check: {exc}"
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
