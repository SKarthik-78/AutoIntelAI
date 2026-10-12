import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from sklearn.metrics import accuracy_score, classification_report, confusion_matrix  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402

from backend.prediction import predict_vehicle  # noqa: E402

COLS = {"company": "Company", "vehicle_model": "Vehicle Model", "vehicle_age": "Vehicle Age (Years)",
        "mileage": "Mileage (km)", "battery_health": "Battery Health (%)",
        "engine_temperature": "Engine Temperature (°C)", "tire_pressure": "Tire Pressure (PSI)",
        "brake_wear": "Brake Wear (%)", "fuel_efficiency": "Fuel Efficiency (km/L)", "service_history": "Service History"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--test-size", type=float, default=0.0, help="evaluate only this fraction (stratified), e.g. 0.2")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    path = Path(a.dataset)
    df = pd.read_excel(path) if path.suffix.lower() in (".xlsx", ".xls") else pd.read_csv(path)
    if a.test_size > 0:
        _, df = train_test_split(df, test_size=a.test_size, random_state=a.seed, stratify=df["Risk Level"])
    print(f"Rows evaluated: {len(df)}")

    rows = []
    for _, r in df.iterrows():
        out = predict_vehicle({k: r.get(v) for k, v in COLS.items()})
        rows.append({"true_risk": r["Risk Level"], "pred_risk": out["risk_level"],
                     "true_issue": r.get("Predicted Issue"), "pred_issue": out["predicted_issue"],
                     "model": out["model_used"], "confidence": out["confidence"]})
    res = pd.DataFrame(rows)
    res.to_csv("evaluation_results.csv", index=False)
    print("Model used     :", ", ".join(sorted(res["model"].unique())))
    if (res["model"] == "Fallback Rules").any():
        print("WARNING: some rows used the rule-based fallback (model files missing or an error) - not the ML model.")

    labels = ["Low", "Medium", "High"]
    print(f"\nRISK LEVEL  accuracy = {accuracy_score(res.true_risk, res.pred_risk):.4f}")
    print(classification_report(res.true_risk, res.pred_risk, labels=labels, digits=3, zero_division=0))
    print("Confusion matrix (rows = true, columns = predicted; order Low, Medium, High):")
    print(pd.DataFrame(confusion_matrix(res.true_risk, res.pred_risk, labels=labels), index=labels, columns=labels))

    if set(res.true_issue.dropna().unique()) & set(res.pred_issue.unique()):
        print(f"\nISSUE TYPE  accuracy = {accuracy_score(res.true_issue.astype(str), res.pred_issue.astype(str)):.4f}")
        print(classification_report(res.true_issue.astype(str), res.pred_issue.astype(str), digits=3, zero_division=0))
    else:
        print("\n(Issue-type accuracy skipped: the dataset's 'Predicted Issue' names differ from the model's classes.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())