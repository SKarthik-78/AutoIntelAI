"""
backend/retrain.py - automated MLOps re-training for the maintenance-risk model.

    python -m backend.retrain                      # dry run: train + evaluate, change nothing
    python -m backend.retrain --apply              # promote the new model if it is not worse
    python -m backend.retrain --csv dataset\\vehicle_dataset.csv --apply
    python -m backend.retrain --target issue       # predict the issue type instead of the risk level

Data = the CSV dataset's "Risk Level" column (Low / Medium / High - what the app displays and alerts on).
Database rows are added only with --include-db because their labels came from the rule engine. The current model/*.pkl files are backed up to
model/versions/<timestamp>/ before a better model replaces them, and a metrics report is written to
model/retrain_report.json. A candidate is promoted only when its hold-out accuracy is at least that of
the current model (or there is no current model). The running API picks up the new files via
backend.prediction.reload_model() (admin endpoint POST /model/retrain does both steps).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MODEL_DIR = ROOT / "model"
DEFAULT_CSV = ROOT / "dataset" / "vehicle_dataset.csv"
TARGET = "Risk Level"          # what the app shows and alerts on; --target issue trains on "Predicted Issue"
ISSUE_TARGET = "Predicted Issue"          # target when --target issue
RISK_TARGET = TARGET
RISK_LABELS = ["Low", "Medium", "High"]
NUMERIC = ["Vehicle Age (Years)", "Mileage (km)", "Battery Health (%)", "Engine Temperature (°C)",
           "Tire Pressure (PSI)", "Brake Wear (%)", "Fuel Efficiency (km/L)"]
CATEGORICAL = ["Company", "Vehicle Model", "Service History"]
FEATURES = CATEGORICAL + NUMERIC
MIN_ROWS = 30
ARTIFACTS = ("vehicle_model.pkl", "label_encoders.pkl", "target_encoder.pkl")

_DB_TO_COLUMN = {
    "risk_level": "Risk Level",
    "company": "Company", "vehicle_model": "Vehicle Model", "service_history": "Service History",
    "vehicle_age": "Vehicle Age (Years)", "mileage": "Mileage (km)", "battery_health": "Battery Health (%)",
    "engine_temperature": "Engine Temperature (°C)", "tire_pressure": "Tire Pressure (PSI)",
    "brake_wear": "Brake Wear (%)", "fuel_efficiency": "Fuel Efficiency (km/L)",
    "predicted_issue": ISSUE_TARGET,
}


def load_training_frame(csv_path: Optional[Path] = None, include_db: bool = False, target: str = TARGET) -> pd.DataFrame:
    """CSV rows + labelled database rows, normalised to the model's column names."""
    frames = []
    csv_path = Path(csv_path) if csv_path else DEFAULT_CSV
    if csv_path.exists():
        frames.append(pd.read_csv(csv_path, encoding="utf-8"))
    if include_db:
        try:
            from backend.customer import get_customers
            rows = [{col: r.get(key) for key, col in _DB_TO_COLUMN.items()} for r in get_customers()]
            if rows:
                frames.append(pd.DataFrame(rows))
        except Exception:
            pass
    if not frames:
        return pd.DataFrame(columns=FEATURES + [target])
    df = pd.concat([f.reindex(columns=FEATURES + [target]) for f in frames], ignore_index=True)
    df = df.dropna(subset=[target])
    df[target] = df[target].astype(str).str.strip()
    df = df[df[target].ne("") & ~df[target].isin(["Unknown", "nan", "Vehicle maintenance required"])]
    if target == TARGET:
        df = df[df[target].isin(RISK_LABELS)]
    for col in NUMERIC:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df[NUMERIC] = df[NUMERIC].fillna(df[NUMERIC].median(numeric_only=True)).fillna(0)
    for col in CATEGORICAL:
        df[col] = df[col].fillna("Unknown").astype(str)
    return df.reset_index(drop=True)


def features_for(target: str) -> list:
    """Risk level depends on the sensors, not on which brand/model the car is, so the risk model uses the
    numeric readings only (this also means a vehicle of any make can be scored - no 'unseen category' errors)."""
    return list(NUMERIC) if target == TARGET else list(FEATURES)


def _encode(df: pd.DataFrame, encoders: Dict[str, Any], feats: list) -> pd.DataFrame:
    from sklearn.preprocessing import LabelEncoder
    out = df[feats].copy()
    for col in [c for c in CATEGORICAL if c in feats]:
        enc = LabelEncoder().fit(out[col].astype(str))
        encoders[col] = enc
        out[col] = enc.transform(out[col].astype(str))
    return out


def _live_accuracy(x_test_raw: pd.DataFrame, y_test_raw: pd.Series, target: str, rules_only: bool = False) -> Optional[float]:
    """Accuracy, on the same hold-out rows, of the model currently in model/ (rules_only=True: of the
    rule-based fallback - the baseline). None when there is nothing to measure."""
    try:
        import backend.prediction as pred
        if not rules_only and pred.model is None:
            return None
        key = "risk_level" if target == TARGET else "predicted_issue"
        hits = 0
        for _, row in x_test_raw.iterrows():
            data = {api: row[col] for api, col in pred.FEATURE_MAP.items() if col in row}
            result = pred._fallback_prediction(data) if rules_only else pred.predict_vehicle(data)
            hits += int(result.get(key) == y_test_raw.loc[row.name])
        return hits / max(len(x_test_raw), 1)
    except Exception:
        return None


def retrain(csv_path: Optional[Path] = None, apply: bool = False, include_db: bool = False,
            model_dir: Path = MODEL_DIR, seed: int = 42, df: Optional[pd.DataFrame] = None,
            target: str = TARGET, tune: bool = False) -> Dict[str, Any]:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import accuracy_score, f1_score
    from sklearn.model_selection import train_test_split
    from sklearn.preprocessing import LabelEncoder

    data = df if df is not None else load_training_frame(csv_path, include_db, target)
    if target not in data.columns and ISSUE_TARGET in data.columns:
        target = ISSUE_TARGET
    feats = features_for(target)
    report: Dict[str, Any] = {"target": target, "timestamp": datetime.now().isoformat(timespec="seconds"), "rows": int(len(data)),
                              "applied": False, "promoted": False}
    if len(data) < MIN_ROWS or data[target].nunique() < 2:
        report["status"] = f"skipped: need at least {MIN_ROWS} labelled rows and 2 classes (have {len(data)})"
        return report

    counts = data[target].value_counts()
    stratify = data[target] if counts.min() >= 2 else None
    train_raw, test_raw = train_test_split(data, test_size=0.2, random_state=seed, stratify=stratify)

    encoders: Dict[str, Any] = {}
    x_train = _encode(train_raw, encoders, feats)
    x_test = test_raw[feats].copy()
    for col in [c for c in CATEGORICAL if c in feats]:
        known = set(encoders[col].classes_)
        x_test[col] = [encoders[col].transform([v])[0] if v in known else -1 for v in x_test[col].astype(str)]
    target_enc = LabelEncoder().fit(data[target].astype(str))
    y_train = target_enc.transform(train_raw[target].astype(str))
    y_test = target_enc.transform(test_raw[target].astype(str))

    params: Dict[str, Any] = {"n_estimators": 200}
    if tune:
        # small grid, 3-fold CV on the TRAINING rows only (the hold-out set stays untouched)
        from sklearn.model_selection import GridSearchCV
        grid = {"n_estimators": [100, 200, 400], "max_depth": [None, 6, 12], "min_samples_leaf": [1, 2, 4]}
        folds_t = int(min(3, pd.Series(y_train).value_counts().min()))
        if folds_t >= 2:
            gs = GridSearchCV(RandomForestClassifier(random_state=seed, class_weight="balanced", n_jobs=1),
                              grid, cv=folds_t, scoring="f1_macro", n_jobs=1)
            gs.fit(x_train, y_train)
            params = dict(gs.best_params_)
            report["tuning"] = {"best_params": params, "cv_f1_macro": round(float(gs.best_score_), 4),
                                "combinations": int(len(gs.cv_results_["params"]))}
    candidate = RandomForestClassifier(random_state=seed, class_weight="balanced", n_jobs=1, **params)
    candidate.fit(x_train, y_train)
    pred = candidate.predict(x_test)
    new_acc = float(accuracy_score(y_test, pred))
    report["candidate"] = {"accuracy": round(new_acc, 4),
                           "f1_macro": round(float(f1_score(y_test, pred, average="macro")), 4),
                           "train_rows": int(len(train_raw)), "test_rows": int(len(test_raw)),
                           "classes": [str(c) for c in target_enc.classes_]}
    # honest context for a small dataset: majority-class baseline and 5-fold cross-validation
    report["majority_baseline"] = round(float(counts.max() / counts.sum()), 4)
    try:
        from sklearn.model_selection import cross_val_score, StratifiedKFold
        full_enc: Dict[str, Any] = {}
        x_all = _encode(data, full_enc, feats)
        y_all = target_enc.transform(data[target].astype(str))
        folds = int(min(5, counts.min())) if counts.min() >= 2 else 0
        if folds >= 2:
            cv = cross_val_score(RandomForestClassifier(random_state=seed, class_weight="balanced", n_jobs=1, **params),
                                 x_all, y_all, cv=StratifiedKFold(folds, shuffle=True, random_state=seed))
            report["cross_validation"] = {"folds": folds, "mean_accuracy": round(float(cv.mean()), 4), "std": round(float(cv.std()), 4)}
    except Exception:
        pass
    report["feature_importance"] = {f: round(float(v), 4) for f, v in
                                    sorted(zip(feats, candidate.feature_importances_), key=lambda kv: -kv[1])}

    old_acc = _live_accuracy(test_raw, test_raw[target].astype(str), target)
    base_acc = _live_accuracy(test_raw, test_raw[target].astype(str), target, rules_only=True)
    report["current_accuracy"] = None if old_acc is None else round(old_acc, 4)
    report["rule_baseline_accuracy"] = None if base_acc is None else round(base_acc, 4)
    better = old_acc is None or new_acc >= old_acc
    report["status"] = "candidate is at least as good" if better else "candidate is worse - keeping current model"

    if apply and better and target != RISK_TARGET:
        known = {"Battery Failure", "Engine Overheating", "Brake Wear", "Low Tire Pressure", "Normal"}
        if not set(report["candidate"]["classes"]) <= known:
            better = False
            report["status"] = ("not applied: the issue labels in this data are not the ones the app maps to risk levels "
                                "- retrain with the default --target risk instead")
    if apply and better:
        model_dir = Path(model_dir)
        model_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = model_dir / "versions" / stamp
        existing = [model_dir / n for n in ARTIFACTS if (model_dir / n).exists()]
        if existing:
            backup.mkdir(parents=True, exist_ok=True)
            for f in existing:
                shutil.copy2(f, backup / f.name)
            report["backup"] = str(backup)
        joblib.dump(candidate, model_dir / "vehicle_model.pkl")
        joblib.dump(encoders, model_dir / "label_encoders.pkl")
        joblib.dump(target_enc, model_dir / "target_encoder.pkl")
        (model_dir / "model_meta.json").write_text(json.dumps({"target": target, "rows": report["rows"],
            "accuracy": report["candidate"]["accuracy"], "trained": report["timestamp"]}, indent=2), encoding="utf-8")
        report["applied"] = report["promoted"] = True
    (Path(model_dir) / "retrain_report.json").parent.mkdir(parents=True, exist_ok=True)
    (Path(model_dir) / "retrain_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def list_versions(model_dir: Path = MODEL_DIR) -> list:
    """Saved model versions, newest first (each retrain --apply backs the old model up here)."""
    root = Path(model_dir) / "versions"
    return sorted([d.name for d in root.iterdir() if d.is_dir()], reverse=True) if root.exists() else []


def rollback(model_dir: Path = MODEL_DIR, version: Optional[str] = None) -> Dict[str, Any]:
    """Put an older model back. Default = the newest saved version. The model being replaced is itself
    saved first (as <stamp>_before_rollback), so a rollback can be undone."""
    model_dir = Path(model_dir)
    versions = list_versions(model_dir)
    if not versions:
        raise LookupError("No saved model versions to roll back to.")
    version = version or versions[0]
    if version not in versions:
        raise LookupError(f"Unknown version '{version}'. Available: {', '.join(versions)}")
    source = model_dir / "versions" / version
    files = [source / n for n in ARTIFACTS if (source / n).exists()]
    if not (source / "vehicle_model.pkl").exists():
        raise LookupError(f"Version '{version}' has no vehicle_model.pkl.")
    keep = model_dir / "versions" / (datetime.now().strftime("%Y%m%d_%H%M%S") + "_before_rollback")
    current = [model_dir / n for n in ARTIFACTS if (model_dir / n).exists()]
    if current:
        keep.mkdir(parents=True, exist_ok=True)
        for f in current:
            shutil.copy2(f, keep / f.name)
    for f in files:
        shutil.copy2(f, model_dir / f.name)
    return {"restored": version, "files": [f.name for f in files], "previous_saved_as": keep.name if current else None}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default=str(DEFAULT_CSV))
    ap.add_argument("--target", choices=["risk", "issue"], default="risk",
                    help="risk = Low/Medium/High (default, what the app uses); issue = the 'Predicted Issue' column")
    ap.add_argument("--include-db", action="store_true",
                    help="also train on database rows (their labels came from the rules, so this is off by default)")
    ap.add_argument("--tune", action="store_true", help="grid-search the Random Forest settings first (slower)")
    ap.add_argument("--apply", action="store_true", help="promote the new model (default is a dry run)")
    ap.add_argument("--list-versions", action="store_true", help="show the saved model versions and exit")
    ap.add_argument("--rollback", nargs="?", const="latest", metavar="VERSION",
                    help="restore an older model (no value = the newest saved one) and exit")
    args = ap.parse_args()
    if args.list_versions:
        print("\n".join(list_versions()) or "No saved versions yet.")
        return 0
    if args.rollback:
        try:
            print(json.dumps(rollback(version=None if args.rollback == "latest" else args.rollback), indent=2))
            return 0
        except LookupError as exc:
            print(exc)
            return 1
    rep = retrain(Path(args.csv), apply=args.apply, include_db=args.include_db,
                  target=TARGET if args.target == "risk" else ISSUE_TARGET, tune=args.tune)
    print(json.dumps(rep, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
