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

def reload_model() -> bool:
    """(Re)load model/*.pkl into this module. Called at import and after re-training. True if a model loaded."""
    global model, label_encoders, target_encoder
    try:
        model = joblib.load(str(MODEL_PATH)) if MODEL_PATH.exists() else None
        label_encoders = joblib.load(str(LABEL_ENCODER_PATH)) if LABEL_ENCODER_PATH.exists() else {}
        target_encoder = joblib.load(str(TARGET_ENCODER_PATH)) if TARGET_ENCODER_PATH.exists() else None
    except Exception as exc:
        print(f"Warning: ML model loading failed: {exc}")
        return False
    return model is not None


reload_model()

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


_ISSUE_ACTIONS = {
    "Battery Failure": "Replace battery.",
    "Engine Overheating": "Inspect cooling system.",
    "Brake Wear": "Inspect or replace brake pads.",
    "Low Tire Pressure": "Check and correct tire pressure.",
    "Vehicle maintenance required": "Schedule vehicle inspection.",
    "Normal": "Continue regular maintenance.",
}
RISK_LABELS = ("Low", "Medium", "High")


def _issue_from_readings(data: Dict[str, Any], risk: str) -> str:
    """For a model that predicts the RISK LEVEL: name the most likely cause from the sensor that is furthest
    past its limit (the same limits as the rule-based fallback)."""
    if risk == "Low":
        return "Normal"
    battery = _num(data, "battery_health", 100.0)
    brake = _num(data, "brake_wear", 0.0)
    temperature = _num(data, "engine_temperature", 0.0)
    tire = _num(data, "tire_pressure", 32.0)
    scores = {
        "Battery Failure": (70 - battery) / 70 if battery < 70 else 0,
        "Brake Wear": (brake - 50) / 50 if brake > 50 else 0,
        "Engine Overheating": (temperature - 100) / 20 if temperature > 100 else 0,
        "Low Tire Pressure": max(28 - tire, tire - 36, 0) / 10,
    }
    issue, score = max(scores.items(), key=lambda kv: kv[1])
    return issue if score > 0 else "Vehicle maintenance required"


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

        risk_from_model = issue if issue in RISK_LABELS else None
        if risk_from_model is not None:               # a model trained on the "Risk Level" column
            issue = _issue_from_readings(data, risk_from_model)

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
            "risk_level": risk_from_model or risk_map.get(issue, "Medium"),
            "recommended_action": _ISSUE_ACTIONS.get(issue) or action_map.get(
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