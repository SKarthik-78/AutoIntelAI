"""tests/test_explain.py - explainable AI (Shapley effects of each reading) and the what-if endpoints."""
import pytest

from test_backend import H, admin_token, client, new_customer, no_real_messages, other_token, user_token  # noqa: F401
from backend import prediction as pred

HEALTHY = {"company": "BMW", "vehicle_model": "X5", "vehicle_age": 2, "mileage": 20000, "battery_health": 95, "engine_temperature": 88,
           "tire_pressure": 32, "brake_wear": 10, "fuel_efficiency": 14, "service_history": "Regular"}


@pytest.fixture
def trained_model(monkeypatch):
    """A small real Random Forest (risk levels) in place of model/*.pkl, so the test does not depend on your own model files."""
    import numpy as np
    import pandas as pd
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.preprocessing import LabelEncoder
    rng = np.random.default_rng(1)
    n = 600
    df = pd.DataFrame({
        "Company": rng.choice(["BMW", "Audi"], n), "Vehicle Model": rng.choice(["X5", "A4"], n),
        "Vehicle Age (Years)": rng.integers(0, 12, n), "Mileage (km)": rng.integers(1000, 200000, n),
        "Battery Health (%)": rng.integers(20, 100, n), "Engine Temperature (°C)": rng.integers(70, 125, n),
        "Tire Pressure (PSI)": rng.integers(22, 40, n), "Brake Wear (%)": rng.integers(0, 100, n),
        "Fuel Efficiency (km/L)": rng.integers(8, 20, n), "Service History": rng.choice(["Regular", "Irregular"], n)})
    bad = (df["Battery Health (%)"] < 40).astype(int) + (df["Brake Wear (%)"] > 80).astype(int) + (df["Engine Temperature (°C)"] > 110).astype(int)
    y = np.where(bad >= 2, "High", np.where(bad == 1, "Medium", "Low"))
    encoders = {}
    for col in ("Company", "Vehicle Model", "Service History"):
        encoders[col] = LabelEncoder().fit(df[col])
        df[col] = encoders[col].transform(df[col])
    target = LabelEncoder().fit(["Low", "Medium", "High"])
    clf = RandomForestClassifier(n_estimators=40, random_state=1).fit(df, target.transform(y))
    monkeypatch.setattr(pred, "model", clf)
    monkeypatch.setattr(pred, "label_encoders", encoders)
    monkeypatch.setattr(pred, "target_encoder", target)
    return clf


def test_effects_add_up_and_name_the_real_cause(trained_model):
    sick = dict(HEALTHY, battery_health=25, brake_wear=90)
    out = pred.explain_prediction(sick)
    assert out["model_used"] == "RandomForestClassifier" and out["risk_level"] in ("Medium", "High")
    total = sum(e["effect"] for e in out["effects"])
    assert total == pytest.approx(out["risk_score"] - out["healthy_score"], abs=1e-3)      # Shapley: effects add up exactly
    assert {e["label"] for e in out["effects"][:2]} == {"Battery health", "Brake wear"}   # the two real causes lead
    assert out["main_factor"] in ("Battery health", "Brake wear")
    assert sum(e["share"] for e in out["effects"]) == pytest.approx(100.0, abs=0.5)


def test_healthy_vehicle_has_nothing_pushing_the_risk(trained_model):
    out = pred.explain_prediction(HEALTHY)
    assert out["risk_level"] == "Low" and out["risk_score"] < 0.3
    assert all(e["share"] == 0 or e["effect"] < 0.15 for e in out["effects"])


def test_whatif_changing_a_reading_changes_the_score(trained_model):
    good = pred.risk_score(HEALTHY)
    worse = pred.risk_score(dict(HEALTHY, battery_health=20, brake_wear=95))
    assert worse > good + 0.4


def test_without_a_model_the_rules_still_explain_and_two_causes_share_the_blame(monkeypatch):
    monkeypatch.setattr(pred, "model", None)
    out = pred.explain_prediction(dict(HEALTHY, battery_health=35, engine_temperature=115))
    assert out["model_used"] == "Fallback Rules" and out["risk_level"] == "High"
    shown = {e["label"]: e["share"] for e in out["effects"]}
    assert shown["Battery health"] == pytest.approx(50.0, abs=1) and shown["Engine temperature"] == pytest.approx(50.0, abs=1)


def test_blank_readings_are_skipped(monkeypatch):
    monkeypatch.setattr(pred, "model", None)
    out = pred.explain_prediction({"battery_health": 30, "brake_wear": None})
    assert [e["feature"] for e in out["effects"]] == ["battery_health"] and out["effects"][0]["share"] == 100.0


def test_endpoints_need_login_and_respect_ownership(user_token, other_token, admin_token):
    body = dict(HEALTHY, battery_health=30)
    assert client.post("/predict/explain", json=body).status_code in (401, 403)
    ok = client.post("/predict/explain", json=body, headers=H(user_token))
    assert ok.status_code == 200 and ok.json()["effects"] and "method" in ok.json()
    c = new_customer(user_token, phone="9000005001", battery_health=30, brake_wear=85)
    mine = client.get(f"/customers/{c['id']}/explain", headers=H(user_token))
    assert mine.status_code == 200 and mine.json()["risk_level"] == "High"
    assert client.get(f"/customers/{c['id']}/explain", headers=H(other_token)).status_code == 404
    assert client.get(f"/customers/{c['id']}/explain", headers=H(admin_token)).status_code == 200
