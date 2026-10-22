"""
backend/prediction.py
AutoIntel AI - Vehicle Predictive Maintenance
"""

from pathlib import Path
from typing import Any, Dict

import joblib
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent

MODEL_FOLDER = PROJECT_ROOT / "model"

MODEL_PATH = MODEL_FOLDER / "vehicle_model.pkl"
LABEL_ENCODER_PATH = MODEL_FOLDER / "label_encoders.pkl"
TARGET_ENCODER_PATH = MODEL_FOLDER / "target_encoder.pkl"

model = None
label_encoders: Dict[str, Any] = {}
target_encoder = None

try:
    if MODEL_PATH.exists():
        model = joblib.load(str(MODEL_PATH))

    if LABEL_ENCODER_PATH.exists():
        label_encoders = joblib.load(str(LABEL_ENCODER_PATH))

    if TARGET_ENCODER_PATH.exists():
        target_encoder = joblib.load(str(TARGET_ENCODER_PATH))

except Exception as exc:
    print(f"Warning: ML model loading failed: {exc}")

FEATURE_MAP = {
    "company": "Company",
    "vehicle_model": "Vehicle Model",
    "vehicle_age": "Vehicle Age (Years)",
    "mileage": "Mileage (km)",
    "battery_health": "Battery Health (%)",
    "engine_temperature": "Engine Temperature (°C)",
    "tire_pressure": "Tire Pressure (PSI)",
    "brake_wear": "Brake Wear (%)",
    "fuel_efficiency": "Fuel Efficiency (km/L)",
    "service_history": "Service History",
}


def _num(data: Dict[str, Any], key: str, default: float) -> float:
    """Read a numeric field. Only a *missing/blank/invalid* value uses the
    default - a real 0 (e.g. a dead battery) is kept as 0."""
    value = data.get(key)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fallback_prediction(data: Dict[str, Any]) -> Dict[str, Any]:
    battery = _num(data, "battery_health", 100.0)
    brake = _num(data, "brake_wear", 0.0)
    temperature = _num(data, "engine_temperature", 0.0)
    tire_pressure = _num(data, "tire_pressure", 32.0)

    if battery < 40 or brake > 80 or temperature > 110:
        return {
            "predicted_issue": "Vehicle maintenance required",
            "risk_level": "High",
            "recommended_action": "Schedule service immediately.",
            "confidence": 0.0,
            "model_used": "Fallback Rules",
        }

    if (
        battery < 70
        or brake > 50
        or temperature > 100
        or tire_pressure < 28
        or tire_pressure > 36
    ):
        return {
            "predicted_issue": "Potential maintenance issue",
            "risk_level": "Medium",
            "recommended_action": "Schedule service soon.",
            "confidence": 0.0,
            "model_used": "Fallback Rules",
        }

    return {
        "predicted_issue": "No major issue detected",
        "risk_level": "Low",
        "recommended_action": "Continue regular maintenance.",
        "confidence": 0.0,
        "model_used": "Fallback Rules",
    }


def predict_vehicle(data: Dict[str, Any]) -> Dict[str, Any]:
    if model is None:
        return _fallback_prediction(data)

    try:
        if hasattr(model, "feature_names_in_"):
            feature_columns = list(model.feature_names_in_)
        else:
            feature_columns = [
                "Vehicle Age (Years)",
                "Mileage (km)",
                "Battery Health (%)",
                "Engine Temperature (°C)",
                "Tire Pressure (PSI)",
                "Brake Wear (%)",
                "Fuel Efficiency (km/L)",
            ]

        input_data: Dict[str, Any] = {}

        for api_name, dataset_name in FEATURE_MAP.items():
            if dataset_name in feature_columns:
                input_data[dataset_name] = data.get(api_name, 0)

        for column in feature_columns:
            if column not in input_data:
                if column in data:
                    input_data[column] = data[column]
                elif column == "Predicted Issue":
                    input_data[column] = "Unknown"
                elif column == "Recommended Action":
                    input_data[column] = "Regular maintenance"
                else:
                    input_data[column] = 0

        df = pd.DataFrame([input_data], columns=feature_columns)

        for column, encoder in label_encoders.items():
            if column not in df.columns:
                continue

            df[column] = df[column].astype(str)

            try:
                df[column] = encoder.transform(df[column])
            except Exception:
                # Unseen category: don't silently substitute the first known
                # class (that produces a confident but arbitrary answer).
                # Raise so the caller gets the rule-based fallback plus a
                # `model_error` explaining why.
                raise ValueError(
                    f"Unseen value {df[column].iloc[0]!r} for '{column}'"
                )

        prediction = model.predict(df)[0]

        if target_encoder is not None:
            try:
                prediction = target_encoder.inverse_transform([prediction])[0]
            except Exception:
                pass

        issue = str(prediction)

        risk_map = {
            "Battery Failure": "High",
            "Engine Overheating": "High",
            "Brake Wear": "Medium",
            "Low Tire Pressure": "Medium",
            "Normal": "Low",
        }

        action_map = {
            "Battery Failure": "Replace battery.",
            "Engine Overheating": "Inspect cooling system.",
            "Brake Wear": "Inspect or replace brake pads.",
            "Low Tire Pressure": "Check and correct tire pressure.",
            "Normal": "Continue regular maintenance.",
        }

        confidence = 0.0

        if hasattr(model, "predict_proba"):
            try:
                probabilities = model.predict_proba(df)[0]
                confidence = float(max(probabilities)) * 100
            except Exception:
                confidence = 0.0

        return {
            "predicted_issue": issue,
            "risk_level": risk_map.get(issue, "Medium"),
            "recommended_action": action_map.get(
                issue,
                "Schedule vehicle inspection.",
            ),
            "confidence": round(confidence, 2),
            "model_used": type(model).__name__,
        }

    except Exception as exc:
        fallback = _fallback_prediction(data)
        fallback["model_error"] = str(exc)
        return fallback


def predict_vehicle_risk(data: Dict[str, Any]) -> Dict[str, Any]:
    return predict_vehicle(data)