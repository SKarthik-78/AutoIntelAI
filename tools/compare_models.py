"""
tools/compare_models.py - which classifier is best for the maintenance-risk problem? (a results table with baselines for the report)

    python tools/compare_models.py                       # training CSV from dataset/, 5-fold cross-validation
    python tools/compare_models.py --csv data.csv --folds 5 --target issue

Models: Decision tree, Logistic regression, k-nearest neighbours, Random forest, Extra trees, Gradient boosting,
HistGradientBoosting, a small neural network (MLP) - and XGBoost / LightGBM when they are installed.
Baselines: always the most common class, and the app's rule-based fallback.
Every model sees the same stratified folds. Written to reports/model_comparison.csv / .md / .json
(the admin dashboard shows the .json). Mean and standard deviation over the folds; times are per fold.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "reports"


def candidate_models(seed: int = 42) -> Dict[str, Any]:
    from sklearn.ensemble import ExtraTreesClassifier, GradientBoostingClassifier, HistGradientBoostingClassifier, RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.neighbors import KNeighborsClassifier
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.tree import DecisionTreeClassifier
    models: Dict[str, Any] = {
        "Decision tree": DecisionTreeClassifier(random_state=seed, class_weight="balanced"),
        "Logistic regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced")),
        "k-nearest neighbours": make_pipeline(StandardScaler(), KNeighborsClassifier(n_neighbors=7)),
        "Random forest": RandomForestClassifier(n_estimators=200, random_state=seed, class_weight="balanced", n_jobs=1),
        "Extra trees": ExtraTreesClassifier(n_estimators=200, random_state=seed, class_weight="balanced", n_jobs=1),
        "Gradient boosting": GradientBoostingClassifier(random_state=seed),
        "HistGradientBoosting": HistGradientBoostingClassifier(random_state=seed),
        "Neural network (MLP)": make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(32, 16), max_iter=800, random_state=seed)),
    }
    try:
        from xgboost import XGBClassifier
        models["XGBoost"] = XGBClassifier(n_estimators=200, max_depth=4, learning_rate=0.1, random_state=seed, verbosity=0)
    except Exception:
        pass
    try:
        from lightgbm import LGBMClassifier
        models["LightGBM"] = LGBMClassifier(n_estimators=200, random_state=seed, verbose=-1)
    except Exception:
        pass
    return models


def _rules_accuracy(x_raw: pd.DataFrame, y: pd.Series) -> Optional[float]:
    """Accuracy of the app's rule-based fallback on the same rows (only meaningful for the risk-level target)."""
    try:
        import backend.prediction as pred
        hits = 0
        for idx, row in x_raw.iterrows():
            data = {api: row[col] for api, col in pred.FEATURE_MAP.items() if col in row}
            hits += int(pred._fallback_prediction(data)["risk_level"] == y.loc[idx])
        return hits / max(len(x_raw), 1)
    except Exception:
        return None


def run(df: pd.DataFrame, target: str, features: List[str], folds: int = 5, seed: int = 42) -> pd.DataFrame:
    """One row per model (plus the baselines): accuracy, macro precision / recall / F1 (mean and std over the folds), times."""
    from sklearn.dummy import DummyClassifier
    from sklearn.metrics import accuracy_score, precision_recall_fscore_support
    from sklearn.model_selection import StratifiedKFold
    from sklearn.preprocessing import LabelEncoder

    x = df[features].reset_index(drop=True)
    y_raw = df[target].astype(str).reset_index(drop=True)
    y = LabelEncoder().fit_transform(y_raw)
    folds = int(max(2, min(folds, np.bincount(y).min())))
    splitter = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
    models = {"Baseline: most common class": DummyClassifier(strategy="most_frequent"), **candidate_models(seed)}

    results = []
    for name, model in models.items():
        acc, prec, rec, f1, fit_t, pred_t = [], [], [], [], [], []
        for train_idx, test_idx in splitter.split(x, y):
            t0 = time.perf_counter()
            model.fit(x.iloc[train_idx], y[train_idx])
            t1 = time.perf_counter()
            pred = model.predict(x.iloc[test_idx])
            t2 = time.perf_counter()
            p, r, f, _ = precision_recall_fscore_support(y[test_idx], pred, average="macro", zero_division=0)
            acc.append(accuracy_score(y[test_idx], pred))
            prec.append(p), rec.append(r), f1.append(f)
            fit_t.append(t1 - t0), pred_t.append((t2 - t1) / max(len(test_idx), 1))
        results.append({"model": name, "accuracy": np.mean(acc), "accuracy_std": np.std(acc), "precision_macro": np.mean(prec),
                        "recall_macro": np.mean(rec), "f1_macro": np.mean(f1), "f1_std": np.std(f1),
                        "fit_seconds": np.mean(fit_t), "predict_ms_per_row": 1000 * np.mean(pred_t)})
    if target == "Risk Level":
        rules = _rules_accuracy(df.reset_index(drop=True), y_raw)
        if rules is not None:
            results.append({"model": "Baseline: app's rule-based fallback", "accuracy": rules, "accuracy_std": 0.0,
                            "precision_macro": np.nan, "recall_macro": np.nan, "f1_macro": np.nan, "f1_std": np.nan,
                            "fit_seconds": 0.0, "predict_ms_per_row": np.nan})
    table = pd.DataFrame(results).sort_values("f1_macro", ascending=False, na_position="last").reset_index(drop=True)
    table.attrs["folds"], table.attrs["rows"] = folds, int(len(df))
    return table


def to_markdown(table: pd.DataFrame) -> str:
    cols = ["model", "accuracy", "precision_macro", "recall_macro", "f1_macro", "fit_seconds", "predict_ms_per_row"]
    head = "| Model | Accuracy | Precision | Recall | F1 (macro) | Fit time (s) | Predict (ms/row) |\n|---|---|---|---|---|---|---|\n"
    fmt = lambda v, d=3: "-" if pd.isna(v) else f"{v:.{d}f}"  # noqa: E731
    body = "".join(
        f"| {r.model} | {fmt(r.accuracy)} ± {fmt(r.accuracy_std)} | {fmt(r.precision_macro)} | {fmt(r.recall_macro)} | "
        f"{fmt(r.f1_macro)}{'' if pd.isna(r.f1_std) else ' ± ' + fmt(r.f1_std)} | {fmt(r.fit_seconds, 2)} | {fmt(r.predict_ms_per_row, 3)} |\n"
        for r in table[cols + ["accuracy_std", "f1_std"]].itertuples())
    return head + body


def save(table: pd.DataFrame, target: str, out_dir: Path = OUT_DIR) -> Dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"csv": out_dir / "model_comparison.csv", "md": out_dir / "model_comparison.md", "json": out_dir / "model_comparison.json"}
    table.to_csv(paths["csv"], index=False)
    paths["md"].write_text(
        f"# Model comparison ({target}, {table.attrs.get('folds')}-fold cross-validation, {table.attrs.get('rows')} rows)\n\n"
        + to_markdown(table), encoding="utf-8")
    best = table[~table["model"].str.startswith("Baseline")].head(1)
    paths["json"].write_text(json.dumps({
        "target": target, "folds": table.attrs.get("folds"), "rows": table.attrs.get("rows"),
        "best": None if best.empty else str(best.iloc[0]["model"]),
        "table": json.loads(table.replace({np.nan: None}).to_json(orient="records"))}, indent=1), encoding="utf-8")
    return paths


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Compare classifiers for the maintenance-risk model.")
    ap.add_argument("--csv", help="training CSV (default: dataset/vehicle_dataset.csv)")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--target", choices=["risk", "issue"], default="risk")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args(argv)
    from backend import retrain
    target = retrain.TARGET if a.target == "risk" else retrain.ISSUE_TARGET
    df = retrain.load_training_frame(Path(a.csv) if a.csv else None, False, target)
    if len(df) < retrain.MIN_ROWS or df[target].nunique() < 2:
        print(f"Need at least {retrain.MIN_ROWS} labelled rows and 2 classes (found {len(df)}). Check the CSV path.")
        return 1
    print(f"{len(df)} rows, target '{target}', {a.folds}-fold cross-validation ... (about a minute)")
    table = run(df, target, retrain.features_for(target), a.folds, a.seed)
    paths = save(table, target)
    print(to_markdown(table))
    print("\nSaved:", ", ".join(str(p) for p in paths.values()))
    best = table[~table["model"].str.startswith("Baseline")].iloc[0]
    print(f"Best by macro-F1: {best['model']} ({best['f1_macro']:.3f}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
