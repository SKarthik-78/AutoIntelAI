"""
backend/telemetry.py
AutoIntel AI - live vehicle telemetry ingest

A vehicle (or the simulator in tools/simulate_telemetry.py) posts its sensor readings. Each reading is
  1. checked (impossible values are rejected),
  2. saved as history,
  3. copied onto the customer's record, and
  4. run through the prediction model again, so the risk level always follows the latest readings.
If the risk level rises to High, an in-app notification is created for the customer.
"""
from __future__ import annotations

from typing import Any, Dict, List

from backend.customer import get_customer, update_customer
from backend.database import SessionLocal
from backend.models import Telemetry
from backend.notifications import create_notification
from backend.prediction import predict_vehicle_risk

# field -> (lowest, highest) believable value
LIMITS = {
    "battery_health": (0.0, 100.0),
    "engine_temperature": (-40.0, 250.0),
    "tire_pressure": (0.0, 100.0),
    "brake_wear": (0.0, 100.0),
    "fuel_efficiency": (0.0, 100.0),
    "mileage": (0.0, 2_000_000.0),
}


def clean_readings(raw: Dict[str, Any]) -> Dict[str, float]:
    """Keep only known fields; raise ValueError for a value that is not a number or is out of range."""
    out: Dict[str, float] = {}
    for field, (low, high) in LIMITS.items():
        value = raw.get(field)
        if value is None or value == "":
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{field} must be a number.")
        if not (low <= number <= high) or number != number:
            raise ValueError(f"{field} must be between {low:g} and {high:g}.")
        out[field] = number
    if not out:
        raise ValueError("Send at least one reading: " + ", ".join(LIMITS) + ".")
    return out


# Anomaly detection: a new reading is flagged when it jumps away from the vehicle's own recent history.
ANOMALY_FIELDS = ("battery_health", "engine_temperature", "tire_pressure", "brake_wear", "fuel_efficiency")
ANOMALY_WINDOW = 30          # how many earlier readings form the baseline
ANOMALY_MIN_SAMPLES = 8      # below this there is not enough history to judge
ANOMALY_Z = 3.0              # standard deviations away from the baseline mean
ANOMALY_MIN_STD = {"battery_health": 1.0, "engine_temperature": 2.0, "tire_pressure": 0.5,
                   "brake_wear": 1.0, "fuel_efficiency": 0.5}      # stops tiny noise looking huge


def detect_anomalies(past: List[Dict[str, Any]], readings: Dict[str, float]) -> List[Dict[str, Any]]:
    """Compare `readings` with earlier readings (z-score). Pure function - no database needed."""
    found: List[Dict[str, Any]] = []
    for field in ANOMALY_FIELDS:
        if field not in readings:
            continue
        values = [float(r[field]) for r in past[:ANOMALY_WINDOW] if r.get(field) is not None]
        if len(values) < ANOMALY_MIN_SAMPLES:
            continue
        mean = sum(values) / len(values)
        std = max((sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5, ANOMALY_MIN_STD[field])
        z = (readings[field] - mean) / std
        if abs(z) >= ANOMALY_Z:
            found.append({"field": field, "value": readings[field], "expected": round(mean, 2),
                          "z_score": round(z, 2), "direction": "high" if z > 0 else "low"})
    return found


def _row_to_dict(row: Telemetry) -> Dict[str, Any]:
    return {
        "id": row.id,
        "customer_id": row.customer_id,
        **{f: getattr(row, f) for f in LIMITS},
        "risk_level": row.risk_level,
        "predicted_issue": row.predicted_issue,
        "source": row.source,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def ingest(customer_id: int, raw: Dict[str, Any], source: str = "device") -> Dict[str, Any]:
    readings = clean_readings(raw)
    customer = get_customer(customer_id)
    if customer is None:
        raise LookupError("Customer not found")

    anomalies = detect_anomalies(history(customer_id, ANOMALY_WINDOW), readings)
    previous_risk = str(customer.get("risk_level") or "Low")
    merged = {**customer, **readings}
    prediction = predict_vehicle_risk(merged)
    new_risk = str(prediction.get("risk_level") or previous_risk)

    update_customer(customer_id, {
        **readings,
        "predicted_issue": prediction.get("predicted_issue"),
        "risk_level": new_risk,
        "recommended_action": prediction.get("recommended_action"),
    })

    db = SessionLocal()
    try:
        row = Telemetry(customer_id=customer_id, risk_level=new_risk,
                        predicted_issue=str(prediction.get("predicted_issue") or ""),
                        source=(source or "device")[:50], **readings)
        db.add(row)
        db.commit()
        db.refresh(row)
        saved = _row_to_dict(row)
    finally:
        db.close()

    alerted = False
    if new_risk == "High" and previous_risk != "High":
        vehicle = f"{customer.get('company', '')} {customer.get('vehicle_model', '')}".strip() or "vehicle"
        create_notification(
            customer_id,
            f"Live alert: your {vehicle} has reached HIGH risk ({prediction.get('predicted_issue')}). "
            f"{prediction.get('recommended_action')} Please book a service.",
        )
        alerted = True

    return {
        "reading": saved,
        "prediction": prediction,
        "previous_risk": previous_risk,
        "risk_changed": new_risk != previous_risk,
        "anomalies": anomalies,
        "alert_created": alerted,
        "customer_name": customer.get("customer_name"),
        "vehicle": f"{customer.get('company', '')} {customer.get('vehicle_model', '')}".strip(),
    }


def history(customer_id: int, limit: int = 100) -> List[Dict[str, Any]]:
    """Newest first."""
    db = SessionLocal()
    try:
        rows = (db.query(Telemetry).filter(Telemetry.customer_id == customer_id)
                .order_by(Telemetry.id.desc()).limit(max(1, min(int(limit), 1000))).all())
        return [_row_to_dict(r) for r in rows]
    finally:
        db.close()


def anomalies_for(customer_id: int, limit: int = 200) -> List[Dict[str, Any]]:
    """Past readings that were unusual compared with the ones before them (newest first)."""
    rows = history(customer_id, limit)                     # newest first
    out = []
    for i, row in enumerate(rows):
        found = detect_anomalies(rows[i + 1:], {f: row[f] for f in ANOMALY_FIELDS if row.get(f) is not None})
        if found:
            out.append({"reading_id": row["id"], "created_at": row["created_at"], "anomalies": found})
    return out


def latest(limit: int = 50) -> List[Dict[str, Any]]:
    """The most recent readings across all vehicles, newest first (admin live view)."""
    db = SessionLocal()
    try:
        rows = db.query(Telemetry).order_by(Telemetry.id.desc()).limit(max(1, min(int(limit), 500))).all()
        names = {}
        out = []
        for r in rows:
            if r.customer_id not in names:
                c = get_customer(r.customer_id)
                names[r.customer_id] = (c.get("customer_name") if c else "?",
                                        f"{(c or {}).get('company', '')} {(c or {}).get('vehicle_model', '')}".strip())
            d = _row_to_dict(r)
            d["customer_name"], d["vehicle"] = names[r.customer_id]
            out.append(d)
        return out
    finally:
        db.close()
