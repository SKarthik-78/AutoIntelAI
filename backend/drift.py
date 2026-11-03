"""
backend/drift.py - is the data the app sees now still like the data the model was trained on?

For every sensor reading the CURRENT vehicles (database) are compared with the TRAINING data (CSV):
  * PSI (population stability index, 10 bins cut on the training data): < 0.10 stable, 0.10-0.25 watch, > 0.25 drift
  * Kolmogorov-Smirnov test (scipy): a p-value below 0.01 means the two samples very probably differ
The share of Low / Medium / High vehicles is compared the same way. When two or more readings (or the risk mix) drift,
re-training is recommended. Pure functions - give them two tables and they answer; nothing is changed.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

READINGS = ["Vehicle Age (Years)", "Mileage (km)", "Battery Health (%)", "Engine Temperature (°C)",
            "Tire Pressure (PSI)", "Brake Wear (%)", "Fuel Efficiency (km/L)"]
RISK_COLUMN = "Risk Level"
MIN_ROWS = 20
PSI_WATCH, PSI_DRIFT = 0.10, 0.25
_EPS = 1e-4


def psi_numeric(reference: np.ndarray, current: np.ndarray, bins: int = 10) -> float:
    """Population stability index of a number column; bin edges are the training data's deciles."""
    ref = np.asarray(reference, dtype=float)
    cur = np.asarray(current, dtype=float)
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:                                   # (almost) constant column: use two bins around its value
        centre = float(np.median(ref))
        edges = np.array([-np.inf, centre, np.inf])
    else:
        edges[0], edges[-1] = -np.inf, np.inf
    p = np.histogram(ref, bins=edges)[0] / max(len(ref), 1)
    q = np.histogram(cur, bins=edges)[0] / max(len(cur), 1)
    p, q = np.clip(p, _EPS, None), np.clip(q, _EPS, None)
    return float(np.sum((q - p) * np.log(q / p)))


def psi_share(reference: Dict[str, float], current: Dict[str, float]) -> float:
    """PSI of a category mix, e.g. {"Low": .4, "Medium": .4, "High": .2}."""
    keys = sorted(set(reference) | set(current))
    p = np.clip(np.array([reference.get(k, 0.0) for k in keys], dtype=float), _EPS, None)
    q = np.clip(np.array([current.get(k, 0.0) for k in keys], dtype=float), _EPS, None)
    return float(np.sum((q - p) * np.log(q / p)))


def _status(psi: float) -> str:
    return "drift" if psi > PSI_DRIFT else "watch" if psi > PSI_WATCH else "stable"


def _clean(series: pd.Series) -> np.ndarray:
    return pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=float)


def check_drift(reference: pd.DataFrame, current: pd.DataFrame) -> Dict[str, Any]:
    """The drift report. `reference` = training rows, `current` = the vehicles in use now (same column names)."""
    out: Dict[str, Any] = {"reference_rows": int(len(reference)), "current_rows": int(len(current)), "features": [],
                           "risk_mix": None, "status": "unknown", "retrain_recommended": False}
    if len(reference) < MIN_ROWS or len(current) < MIN_ROWS:
        out["note"] = (f"Not enough rows to compare (training {len(reference)}, current {len(current)}; "
                       f"at least {MIN_ROWS} of each are needed).")
        return out
    from scipy import stats
    rows: List[Dict[str, Any]] = []
    for col in READINGS:
        if col not in reference.columns or col not in current.columns:
            continue
        ref, cur = _clean(reference[col]), _clean(current[col])
        if len(ref) < MIN_ROWS or len(cur) < MIN_ROWS:
            continue
        psi = psi_numeric(ref, cur)
        ks = stats.ks_2samp(ref, cur)
        rows.append({"feature": col, "psi": round(psi, 4), "ks_statistic": round(float(ks.statistic), 4),
                     "ks_p_value": round(float(ks.pvalue), 6), "reference_mean": round(float(ref.mean()), 2),
                     "current_mean": round(float(cur.mean()), 2), "status": _status(psi)})
    out["features"] = sorted(rows, key=lambda r: r["psi"], reverse=True)

    if RISK_COLUMN in reference.columns and RISK_COLUMN in current.columns:
        def mix(df: pd.DataFrame) -> Dict[str, float]:
            counts = df[RISK_COLUMN].astype(str).value_counts(normalize=True)
            return {k: round(float(v), 4) for k, v in counts.items()}
        ref_mix, cur_mix = mix(reference), mix(current)
        psi = psi_share(ref_mix, cur_mix)
        out["risk_mix"] = {"reference": ref_mix, "current": cur_mix, "psi": round(psi, 4), "status": _status(psi)}

    drifted = [r["feature"] for r in rows if r["status"] == "drift"]
    watch = [r["feature"] for r in rows if r["status"] == "watch"]
    mix_drift = bool(out["risk_mix"] and out["risk_mix"]["status"] == "drift")
    out["drifted"], out["watch"] = drifted, watch
    out["retrain_recommended"] = len(drifted) >= 2 or (mix_drift and bool(drifted))
    out["status"] = "drift" if (drifted or mix_drift) else "watch" if watch else "stable"
    out["advice"] = {
        "stable": "The vehicles in use still look like the training data. No action needed.",
        "watch": "Some readings are starting to move away from the training data. Keep an eye on them.",
        "drift": ("The vehicles in use differ clearly from the training data. "
                  + ("Re-train the model (Admin > model re-training, preview first)." if out["retrain_recommended"]
                     else "Check the data first; re-train if it stays this way.")),
    }[out["status"]]
    out["method"] = ("PSI per reading (training deciles as bins; <0.10 stable, 0.10-0.25 watch, >0.25 drift) and a "
                     "Kolmogorov-Smirnov test, comparing the vehicles in use with the training CSV.")
    return out


def current_frame() -> pd.DataFrame:
    """The vehicles in the database, with the training data's column names."""
    from backend.customer import get_customers
    from backend.retrain import _DB_TO_COLUMN
    rows = [{col: r.get(key) for key, col in _DB_TO_COLUMN.items()} for r in get_customers()]
    return pd.DataFrame(rows)


def drift_report(csv_path: Optional[Any] = None) -> Dict[str, Any]:
    """Training CSV vs the vehicles in the database (the call behind GET /model/drift)."""
    from backend.retrain import DEFAULT_CSV
    path = csv_path or DEFAULT_CSV
    try:
        reference = pd.read_csv(path, encoding="utf-8")
    except Exception as exc:
        return {"status": "unknown", "retrain_recommended": False, "features": [], "risk_mix": None,
                "note": f"The training data could not be read ({type(exc).__name__}); put dataset/vehicle_dataset.csv in place."}
    return check_drift(reference, current_frame())
