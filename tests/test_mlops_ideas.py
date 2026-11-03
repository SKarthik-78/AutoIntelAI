"""tests/test_mlops_ideas.py - failure forecast range, data-drift monitor and the model-comparison tool."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from test_backend import H, admin_token, client, new_customer, no_real_messages, other_token, user_token  # noqa: F401
from test_pending_features import _readings
from backend import drift

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# ---------------- failure forecast with a range ----------------
def test_forecast_has_an_earliest_to_latest_range(user_token):
    c = new_customer(user_token, phone="9000006001", vehicle_model="Range Car")
    _readings(c["id"], [90, 84, 81, 74, 71, 64, 60])                     # about -5 a day, with some noise
    m = client.get(f"/customers/{c['id']}/rul", headers=H(user_token)).json()["metrics"]["battery_health"]
    assert m["days_left_earliest"] is not None and m["days_left_earliest"] <= m["days_left"]
    assert m["days_left_latest"] is None or m["days_left_latest"] >= m["days_left"]
    assert 0.9 < m["fit_quality"] <= 1.0


def test_a_perfect_line_has_no_spread(user_token):
    c = new_customer(user_token, phone="9000006002", vehicle_model="Line Car")
    _readings(c["id"], [90, 85, 80, 75, 70])
    m = client.get(f"/customers/{c['id']}/rul", headers=H(user_token)).json()["metrics"]["battery_health"]
    assert m["days_left_earliest"] == pytest.approx(m["days_left"], abs=0.2) == pytest.approx(m["days_left_latest"], abs=0.2)


def test_stable_and_past_limit_readings_keep_working(user_token):
    c = new_customer(user_token, phone="9000006003", vehicle_model="Flat Car")
    _readings(c["id"], [80, 80, 81, 80])
    m = client.get(f"/customers/{c['id']}/rul", headers=H(user_token)).json()["metrics"]["battery_health"]
    assert m["days_left"] is None and m["days_left_earliest"] is None and m["days_left_latest"] is None
    g = new_customer(user_token, phone="9000006004", vehicle_model="Gone Car")
    _readings(g["id"], [92, 88, 84, 90], field="brake_wear")
    m = client.get(f"/customers/{g['id']}/rul", headers=H(user_token)).json()["metrics"]["brake_wear"]
    assert m["days_left"] == 0 and m["days_left_earliest"] == 0


# ---------------- drift monitor ----------------
def _frame(n=300, seed=0, battery=80, brake=30, temp=90, mix=(0.5, 0.3, 0.2)):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "Vehicle Age (Years)": rng.integers(0, 12, n), "Mileage (km)": rng.normal(60000, 20000, n),
        "Battery Health (%)": rng.normal(battery, 8, n), "Engine Temperature (°C)": rng.normal(temp, 6, n),
        "Tire Pressure (PSI)": rng.normal(32, 2, n), "Brake Wear (%)": rng.normal(brake, 12, n),
        "Fuel Efficiency (km/L)": rng.normal(14, 2, n),
        "Risk Level": rng.choice(["Low", "Medium", "High"], n, p=list(mix))})


def test_same_distribution_is_stable():
    out = drift.check_drift(_frame(seed=1), _frame(seed=2))
    assert out["status"] == "stable" and out["retrain_recommended"] is False and not out["drifted"]
    assert all(f["psi"] < 0.1 for f in out["features"])


def test_shifted_readings_are_flagged_and_retraining_recommended():
    now = _frame(seed=3, battery=55, brake=60, temp=104, mix=(0.1, 0.3, 0.6))
    out = drift.check_drift(_frame(seed=1), now)
    assert out["status"] == "drift" and out["retrain_recommended"] is True
    assert {"Battery Health (%)", "Brake Wear (%)", "Engine Temperature (°C)"} <= set(out["drifted"])
    assert out["features"][0]["psi"] >= out["features"][-1]["psi"]               # worst first
    assert out["risk_mix"]["status"] == "drift" and "Re-train" in out["advice"]
    assert next(f for f in out["features"] if f["feature"] == "Battery Health (%)")["ks_p_value"] < 0.01


def test_one_shifted_reading_never_triggers_retraining_alone():
    mild = drift.check_drift(_frame(seed=1), _frame(seed=4, battery=82))
    assert mild["status"] == "watch" and mild["retrain_recommended"] is False
    one = drift.check_drift(_frame(seed=1), _frame(seed=4, battery=84))      # half a standard deviation
    assert one["status"] == "drift" and one["drifted"] == ["Battery Health (%)"]
    assert one["retrain_recommended"] is False                               # needs two readings (or the risk mix) to drift


def test_too_few_rows_and_constant_columns_do_not_crash():
    assert "Not enough rows" in drift.check_drift(_frame(5), _frame(300))["note"]
    flat = _frame(300, seed=1)
    flat["Mileage (km)"] = 50000
    out = drift.check_drift(flat, flat.copy())
    assert next(f for f in out["features"] if f["feature"] == "Mileage (km)")["psi"] == pytest.approx(0, abs=1e-6)


def test_psi_helpers():
    a = np.random.default_rng(0).normal(0, 1, 1000)
    assert drift.psi_numeric(a, a) == pytest.approx(0, abs=1e-6)
    assert drift.psi_numeric(a, a + 3) > 0.25
    assert drift.psi_share({"Low": .5, "High": .5}, {"Low": .5, "High": .5}) == pytest.approx(0, abs=1e-6)
    assert drift.psi_share({"Low": .9, "High": .1}, {"Low": .1, "High": .9}) > 0.25


def test_drift_endpoint_is_admin_only(admin_token, user_token, tmp_path, monkeypatch):
    assert client.get("/model/drift", headers=H(user_token)).status_code == 403
    assert client.get("/model/drift").status_code in (401, 403)
    csv = tmp_path / "train.csv"
    _frame(120, seed=5).to_csv(csv, index=False)
    monkeypatch.setattr("backend.retrain.DEFAULT_CSV", csv)
    r = client.get("/model/drift", headers=H(admin_token))
    assert r.status_code == 200 and r.json()["status"] in ("stable", "watch", "drift", "unknown")
    monkeypatch.setattr("backend.retrain.DEFAULT_CSV", tmp_path / "missing.csv")
    assert "could not be read" in client.get("/model/drift", headers=H(admin_token)).json()["note"]


# ---------------- model comparison tool ----------------
def _labelled(n=240, seed=0):
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({"Vehicle Age (Years)": rng.integers(0, 12, n), "Mileage (km)": rng.integers(1000, 200000, n),
                       "Battery Health (%)": rng.integers(20, 100, n), "Engine Temperature (°C)": rng.integers(70, 125, n),
                       "Tire Pressure (PSI)": rng.integers(22, 40, n), "Brake Wear (%)": rng.integers(0, 100, n),
                       "Fuel Efficiency (km/L)": rng.integers(8, 20, n)})
    bad = (df["Battery Health (%)"] < 40).astype(int) + (df["Brake Wear (%)"] > 80).astype(int) + (df["Engine Temperature (°C)"] > 110).astype(int)
    df["Risk Level"] = np.where(bad >= 2, "High", np.where(bad == 1, "Medium", "Low"))
    return df


def test_compare_models_ranks_models_and_beats_the_baseline(tmp_path):
    from tools import compare_models as cm
    df = _labelled()
    table = cm.run(df, "Risk Level", [c for c in df.columns if c != "Risk Level"], folds=3)
    names = list(table["model"])
    assert "Random forest" in names and "Baseline: most common class" in names and "Baseline: app's rule-based fallback" in names
    base = table.loc[table["model"] == "Baseline: most common class", "accuracy"].iloc[0]
    rf = table.loc[table["model"] == "Random forest", "accuracy"].iloc[0]
    assert rf > base + 0.1 and table["f1_macro"].dropna().is_monotonic_decreasing
    assert table.attrs["folds"] == 3 and table.attrs["rows"] == 240
    paths = cm.save(table, "Risk Level", tmp_path)
    assert "| Random forest |" in paths["md"].read_text(encoding="utf-8") and paths["csv"].exists()
    import json
    saved = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert saved["best"] and not saved["best"].startswith("Baseline") and len(saved["table"]) == len(table)


def test_compare_models_cli_needs_enough_rows(tmp_path, capsys):
    from tools import compare_models as cm
    csv = tmp_path / "tiny.csv"
    _labelled(10).to_csv(csv, index=False)
    assert cm.main(["--csv", str(csv)]) == 1
    assert "at least" in capsys.readouterr().out


def test_comparison_endpoint(admin_token, user_token, tmp_path, monkeypatch):
    assert client.get("/model/comparison", headers=H(user_token)).status_code == 403
    monkeypatch.setattr("backend.retrain.ROOT", tmp_path)
    assert client.get("/model/comparison", headers=H(admin_token)).json()["available"] is False
    from tools import compare_models as cm
    df = _labelled(120)
    cm.save(cm.run(df, "Risk Level", [c for c in df.columns if c != "Risk Level"], folds=3), "Risk Level", tmp_path / "reports")
    out = client.get("/model/comparison", headers=H(admin_token)).json()
    assert out["available"] and out["best"] and out["table"]
