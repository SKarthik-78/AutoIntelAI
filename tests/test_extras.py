"""tests/test_extras.py - two-step login (MFA), live telemetry + WebSocket, model re-training."""
import json
import os

import pytest

from test_backend import H, admin_token, client, new_customer, no_real_messages, other_token, user_token, register_and_login  # noqa: F401
from backend import mfa


# ---------------- MFA (TOTP) ----------------
def test_totp_matches_the_rfc6238_test_vector():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"          # base32 of "12345678901234567890"
    assert mfa._code_at(secret, 59 // 30) == "287082"      # RFC 6238 appendix B, T=59, SHA-1, 6 digits
    assert mfa.verify_code(secret, "287082", window=0, at=59)
    assert not mfa.verify_code(secret, "000000", window=0, at=59)
    assert not mfa.verify_code(secret, "28708", window=0, at=59)     # wrong length


def test_two_step_login_flow():
    token = register_and_login("mfauser", "mfauser@example.com")
    assert client.get("/auth/mfa/status", headers=H(token)).json() == {"enabled": False}

    setup = client.post("/auth/mfa/setup", headers=H(token))
    assert setup.status_code == 200 and setup.json()["otpauth_uri"].startswith("otpauth://totp/")
    secret = setup.json()["secret"]

    # not on yet: a plain password login still works, and a wrong first code does not switch it on
    assert client.post("/login", json={"username": "mfauser", "password": "password123"}).status_code == 200
    assert client.post("/auth/mfa/enable", headers=H(token), json={"code": "000000"}).status_code == 400
    assert client.post("/auth/mfa/enable", headers=H(token), json={"code": mfa.totp(secret)}).status_code == 200

    # now the password alone is not enough, and being asked for the code is not a failed attempt
    for _ in range(5):
        r = client.post("/login", json={"username": "mfauser", "password": "password123"})
        assert r.status_code == 401 and r.json()["detail"] == "MFA_REQUIRED" and r.headers["X-MFA-Required"] == "1"
    assert client.post("/login", json={"username": "mfauser", "password": "password123", "otp": "123456"}).status_code == 401
    ok = client.post("/login", json={"username": "mfauser", "password": "password123", "otp": mfa.totp(secret)})
    assert ok.status_code == 200 and "token" in ok.json()
    assert client.post("/login", json={"username": "mfauser", "password": "wrong-password", "otp": mfa.totp(secret)}).status_code == 401

    # turning it off needs the password AND a code
    bad = client.post("/auth/mfa/disable", headers=H(token), json={"password": "nope", "code": mfa.totp(secret)})
    assert bad.status_code == 400
    off = client.post("/auth/mfa/disable", headers=H(token), json={"password": "password123", "code": mfa.totp(secret)})
    assert off.status_code == 200
    assert client.post("/login", json={"username": "mfauser", "password": "password123"}).status_code == 200


def test_mfa_secret_is_never_returned_by_login():
    r = client.post("/login", json={"username": "cust1", "password": "password123"})
    assert "mfa_secret" not in json.dumps(r.json())


# ---------------- telemetry ----------------
def _rule_prediction(monkeypatch):
    """The trained model's answer depends on the model file; these tests check the plumbing, so use fixed rules."""
    import backend.telemetry as tel

    def fake(data):
        high = float(data.get("battery_health") or 100) < 40 or float(data.get("brake_wear") or 0) > 80
        return {"predicted_issue": "Battery Failure" if high else "Normal", "risk_level": "High" if high else "Low",
                "recommended_action": "Replace battery." if high else "Continue regular maintenance.", "confidence": 0.0}
    monkeypatch.setattr(tel, "predict_vehicle_risk", fake)


def test_telemetry_updates_the_vehicle_and_its_risk(admin_token, user_token, monkeypatch):
    _rule_prediction(monkeypatch)
    c = new_customer(admin_token, battery_health=90, brake_wear=10, engine_temperature=80, tire_pressure=32,
                     risk_level="Low", predicted_issue="Normal")
    r = client.post("/telemetry", headers=H(admin_token), json={"customer_id": c["id"], "battery_health": 20, "brake_wear": 92})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["prediction"]["risk_level"] == "High" and body["risk_changed"] and body["alert_created"]
    saved = client.get(f"/customers/{c['id']}", headers=H(admin_token)).json()
    assert saved["battery_health"] == 20 and saved["risk_level"] == "High"
    history = client.get(f"/telemetry/{c['id']}", headers=H(admin_token)).json()
    assert len(history) == 1 and history[0]["battery_health"] == 20
    assert client.get("/telemetry", headers=H(admin_token)).json()[0]["customer_id"] == c["id"]
    notes = client.get(f"/notifications/{c['id']}", headers=H(admin_token)).json()
    assert any("HIGH risk" in n["message"] for n in notes)
    # a second reading that keeps it High does not create another alert
    again = client.post("/telemetry", headers=H(admin_token), json={"customer_id": c["id"], "battery_health": 15}).json()
    assert again["alert_created"] is False


def test_telemetry_rejects_bad_values_and_unknown_vehicles(admin_token):
    c = new_customer(admin_token)
    assert client.post("/telemetry", headers=H(admin_token), json={"customer_id": c["id"], "battery_health": 250}).status_code == 422
    assert client.post("/telemetry", headers=H(admin_token), json={"customer_id": c["id"]}).status_code == 422       # no readings
    assert client.post("/telemetry", headers=H(admin_token), json={"customer_id": 999999, "battery_health": 50}).status_code == 404


def test_telemetry_access_rules(admin_token, user_token, other_token, monkeypatch):
    c = new_customer(user_token, email="cust1@example.com")
    body = {"customer_id": c["id"], "battery_health": 60}
    assert client.post("/telemetry", json=body).status_code == 401                              # nobody
    assert client.post("/telemetry", headers=H(user_token), json=body).status_code == 403       # a customer cannot push readings
    monkeypatch.setenv("DEVICE_API_KEY", "device-secret")
    assert client.post("/telemetry", headers={"X-Device-Key": "wrong"}, json=body).status_code == 401
    assert client.post("/telemetry", headers={"X-Device-Key": "device-secret"}, json=body).status_code == 200
    monkeypatch.delenv("DEVICE_API_KEY")
    assert client.post("/telemetry", headers={"X-Device-Key": "device-secret"}, json=body).status_code == 401    # key switched off
    assert client.get(f"/telemetry/{c['id']}", headers=H(user_token)).status_code == 200          # the owner may read it
    assert client.get(f"/telemetry/{c['id']}", headers=H(other_token)).status_code == 404         # another customer may not
    assert client.get("/telemetry", headers=H(user_token)).status_code == 403


def test_websocket_pushes_new_readings_to_admins_only(admin_token, user_token):
    from starlette.websockets import WebSocketDisconnect
    c = new_customer(admin_token)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/telemetry?token={user_token}"):
            pass
    with client.websocket_connect(f"/ws/telemetry?token={admin_token}") as ws:
        client.post("/telemetry", headers=H(admin_token), json={"customer_id": c["id"], "engine_temperature": 118})
        event = ws.receive_json()
        assert event["type"] == "telemetry" and event["reading"]["engine_temperature"] == 118
        assert event["prediction"]["risk_level"] in ("High", "Medium", "Low")


# ---------------- model re-training (MLOps) ----------------
def _synthetic_frame(n=120):
    import random
    rnd = random.Random(1)
    rows = []
    for i in range(n):
        batt = rnd.choice([30, 60, 90]); temp = rnd.choice([85, 120]); brake = rnd.choice([20, 90])
        issue = "Battery Failure" if batt < 40 else "Engine Overheating" if temp > 110 else "Brake Wear" if brake > 80 else "Normal"
        rows.append({"Company": rnd.choice(["Tata", "Hyundai"]), "Vehicle Model": "X", "Service History": "Regular",
                     "Vehicle Age (Years)": rnd.randint(1, 9), "Mileage (km)": rnd.randint(5000, 90000),
                     "Battery Health (%)": batt, "Engine Temperature (°C)": temp, "Tire Pressure (PSI)": 32,
                     "Brake Wear (%)": brake, "Fuel Efficiency (km/L)": 15, "Predicted Issue": issue})
    import pandas as pd
    return pd.DataFrame(rows)


def test_retrain_dry_run_then_apply_with_backup(tmp_path):
    from backend import retrain
    df = _synthetic_frame()
    dry = retrain.retrain(apply=False, include_db=False, model_dir=tmp_path, df=df)
    assert dry["candidate"]["accuracy"] > 0.9 and not dry["applied"]
    assert not (tmp_path / "vehicle_model.pkl").exists()          # a dry run changes nothing

    first = retrain.retrain(apply=True, include_db=False, model_dir=tmp_path, df=df)
    assert first["promoted"] and (tmp_path / "vehicle_model.pkl").exists()
    second = retrain.retrain(apply=True, include_db=False, model_dir=tmp_path, df=df)
    assert second["promoted"] and (tmp_path / "versions").exists()   # the old files were backed up
    assert (tmp_path / "retrain_report.json").exists()


def test_retrain_skips_when_too_little_data(tmp_path):
    from backend import retrain
    rep = retrain.retrain(apply=True, include_db=False, model_dir=tmp_path, df=_synthetic_frame(10))
    assert rep["status"].startswith("skipped") and not rep["applied"]


def test_retrain_endpoint_is_admin_only(admin_token, user_token):
    assert client.post("/model/retrain", headers=H(user_token)).status_code == 403
    assert client.post("/model/retrain").status_code == 401
    assert client.get("/model/status", headers=H(admin_token)).status_code == 200


# ---------------- desktop login (role-based access) ----------------
def test_desktop_login_and_role_filtering():
    pytest.importorskip("PySide6")
    from frontend import pyside_dashboard as pd_
    register_and_login("deskuser", "deskuser@example.com")
    ok, user = pd_.desktop_login("deskuser", "password123")
    assert ok and user["username"] == "deskuser"
    assert pd_.desktop_login("deskuser", "wrong")[0] is False
    assert pd_.desktop_login("", "")[0] is False
    rows = [{"id": 1, "email": "deskuser@example.com"}, {"id": 2, "email": "someone@else.com"}]
    assert [r["id"] for r in pd_.backend_filter_customers(user, rows)] == [1]


def test_desktop_login_asks_for_mfa_code():
    pytest.importorskip("PySide6")
    from frontend import pyside_dashboard as pd_
    token = register_and_login("deskmfa", "deskmfa@example.com")
    secret = client.post("/auth/mfa/setup", headers=H(token)).json()["secret"]
    assert client.post("/auth/mfa/enable", headers=H(token), json={"code": mfa.totp(secret)}).status_code == 200
    assert pd_.desktop_login("deskmfa", "password123") == (False, "MFA_REQUIRED")
    ok, user = pd_.desktop_login("deskmfa", "password123", mfa.totp(secret))
    assert ok and user["username"] == "deskmfa"


# ---------------- voice: noise handling ----------------
def test_voice_recognizer_is_tuned_for_noise():
    from voice import speech_to_text as stt
    if stt.sr is None:
        pytest.skip("SpeechRecognition not installed")
    r = stt.make_recognizer()
    assert r.dynamic_energy_threshold is True and r.pause_threshold <= 0.6
    class Src: pass
    r.adjust_for_ambient_noise = lambda source, duration=1: setattr(r, "energy_threshold", 50)
    assert stt.calibrate(r, Src()) >= stt.MIN_ENERGY_THRESHOLD     # floor stops hiss triggering recording


def test_voice_streaming_returns_none_without_microphone(monkeypatch):
    from voice import speech_to_text as stt
    if stt.sr is None:
        assert stt.listen_streaming(lambda t: None) is None
    else:
        monkeypatch.setattr(stt.sr, "Microphone", lambda *a, **k: (_ for _ in ()).throw(OSError("no mic")))
        assert stt.listen_streaming(lambda t: None) is None


# ---------------- OAuth sign-in (Google / Microsoft) ----------------
def test_oauth_disabled_without_credentials(monkeypatch):
    for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "MICROSOFT_CLIENT_ID", "MICROSOFT_CLIENT_SECRET"):
        monkeypatch.delenv(k, raising=False)
    assert client.get("/auth/oauth/providers").json() == []
    assert client.get("/auth/oauth/google/login", follow_redirects=False).status_code == 404


def test_oauth_flow_with_mocked_provider(monkeypatch):
    from backend import oauth
    from backend.security import verify_token
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("FRONTEND_URL", "http://ui.test")
    assert client.get("/auth/oauth/providers").json() == [{"id": "google", "label": "Google"}]

    go = client.get("/auth/oauth/google/login", follow_redirects=False)
    assert go.status_code in (302, 307) and go.headers["location"].startswith("https://accounts.google.com/")
    state = go.headers["location"].split("state=")[1].split("&")[0]

    monkeypatch.setattr(oauth, "fetch_profile", lambda provider, code: {"email": "Social.User@Example.com", "name": "Social User"})
    bad = client.get("/auth/oauth/google/callback?code=abc&state=forged", follow_redirects=False)
    assert "oauth_error" in bad.headers["location"] and "oauth_token" not in bad.headers["location"]

    ok = client.get(f"/auth/oauth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert ok.headers["location"].startswith("http://ui.test/?oauth_token=")
    token = ok.headers["location"].split("oauth_token=")[1]
    assert verify_token(token)["username"] == "social.user"
    me = client.get("/auth/me", headers=H(token)).json()
    assert me["email"] == "social.user@example.com" and me["role"] == "customer"
    # the same e-mail signs in to the same account the second time
    again = client.get(f"/auth/oauth/google/callback?code=abc&state={oauth.make_state('google')}", follow_redirects=False)
    assert verify_token(again.headers["location"].split("oauth_token=")[1])["username"] == "social.user"


def test_oauth_state_expires_and_is_provider_bound():
    from backend import oauth
    s = oauth.make_state("google", now=1000)
    assert oauth.check_state(s, "google", now=1100)
    assert not oauth.check_state(s, "microsoft", now=1100)
    assert not oauth.check_state(s, "google", now=1000 + oauth.STATE_TTL + 5)


# ---------------- RAG persistent vector store ----------------
def test_rag_vector_store_is_persisted_and_reported():
    from rag.AutoIntel_RAG_Files import rag_pipeline as rp
    assert rp.rebuild_index() >= 9
    info = rp.store_info()
    assert info["vectors"] >= 9 and info["backend"] in ("faiss", "numpy")
    assert (rp.VECTOR_DIR / "vectors.npy").exists()
    assert "coolant" in rp.ask_question("why is my engine overheating").lower()
    assert rp.ask_question("what is the capital of france") == ""


# ---------------- phone layout ----------------
def test_dashboard_has_phone_layout_rules():
    from frontend import dashboard
    assert "@media (max-width: 768px)" in dashboard.UI_CSS and "stHorizontalBlock" in dashboard.UI_CSS
    assert callable(dashboard._close_sidebar_on_phone)


def test_retrain_risk_model_is_usable_by_the_app(tmp_path, monkeypatch):
    import random
    import pandas as pd
    from backend import prediction, retrain
    rnd = random.Random(5)
    rows = []
    for _ in range(250):
        b, br, t, tp = rnd.randint(20, 100), rnd.randint(10, 95), rnd.randint(70, 125), rnd.randint(24, 40)
        score = (b < 50) + (br > 70) + (t > 105) + (tp < 28)
        rows.append({"Company": "Tata", "Vehicle Model": "X", "Service History": "Regular", "Vehicle Age (Years)": 3,
                     "Mileage (km)": 40000, "Battery Health (%)": b, "Engine Temperature (°C)": t, "Tire Pressure (PSI)": tp,
                     "Brake Wear (%)": br, "Fuel Efficiency (km/L)": 15,
                     "Risk Level": "High" if score >= 2 else "Medium" if score == 1 else "Low"})
    report = retrain.retrain(df=pd.DataFrame(rows), model_dir=tmp_path, apply=True)
    assert report["target"] == "Risk Level" and report["promoted"]
    assert "majority_baseline" in report and report["cross_validation"]["folds"] >= 2
    monkeypatch.setattr(prediction, "MODEL_PATH", tmp_path / "vehicle_model.pkl")
    monkeypatch.setattr(prediction, "LABEL_ENCODER_PATH", tmp_path / "label_encoders.pkl")
    monkeypatch.setattr(prediction, "TARGET_ENCODER_PATH", tmp_path / "target_encoder.pkl")
    try:
        assert prediction.reload_model()
        bad = prediction.predict_vehicle({"battery_health": 25, "brake_wear": 90, "engine_temperature": 112, "tire_pressure": 32})
        assert bad["risk_level"] == "High" and bad["model_used"] == "RandomForestClassifier"
    finally:
        monkeypatch.undo()
        prediction.reload_model()


def test_reset_mfa_recovery_tool():
    from backend import reset_mfa
    token = register_and_login("lockedout", "lockedout@example.com")
    secret = client.post("/auth/mfa/setup", headers=H(token)).json()["secret"]
    assert client.post("/auth/mfa/enable", headers=H(token), json={"code": mfa.totp(secret)}).status_code == 200
    assert client.post("/login", json={"username": "lockedout", "password": "password123"}).status_code == 401
    assert reset_mfa.status("lockedout")["mfa_enabled"] is True
    assert reset_mfa.reset("lockedout") and reset_mfa.status("lockedout")["mfa_enabled"] is False
    assert client.post("/login", json={"username": "lockedout", "password": "password123"}).status_code == 200
    assert reset_mfa.status("nobody-here") is None


# ---------------- DB indexes, model tuning, wake word ----------------
def test_database_indexes_are_created(tmp_path):
    import sqlite3
    from backend import database
    db = tmp_path / "idx.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, email TEXT, risk_level TEXT, company TEXT, created_at TEXT)")
    con.execute("CREATE TABLE bookings (id INTEGER PRIMARY KEY, booking_date TEXT, customer_name TEXT)")
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, role TEXT, mfa_secret TEXT, mfa_enabled INTEGER)")
    con.commit(); con.close()
    database._migrate_sqlite(str(db))
    database._migrate_sqlite(str(db))          # running twice is harmless
    con = sqlite3.connect(db)
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    con.close()
    assert {"ix_customers_risk_level", "ix_customers_email_lower", "ix_bookings_booking_date", "ix_users_role"} <= names


def test_retrain_tune_reports_best_params(tmp_path):
    import pandas as pd
    from backend import retrain
    import random
    random.seed(1)
    rows = []
    for _ in range(120):
        b = random.uniform(40, 100); t = random.uniform(70, 120)
        rows.append({"Company": "Tata", "Vehicle Model": "X", "Service History": "Regular", "Vehicle Age (Years)": random.randint(1, 15),
                     "Mileage (km)": random.randint(5000, 150000), "Battery Health (%)": b, "Engine Temperature (°C)": t,
                     "Tire Pressure (PSI)": random.uniform(25, 40), "Brake Wear (%)": random.uniform(5, 90),
                     "Fuel Efficiency (km/L)": random.uniform(8, 25),
                     "Risk Level": "High" if (b < 60 or t > 105) else ("Medium" if b < 75 else "Low")})
    df = pd.DataFrame(rows)
    rep = retrain.retrain(df=df, model_dir=tmp_path, tune=True)
    assert rep["tuning"]["best_params"] and rep["tuning"]["combinations"] == 27
    assert rep["candidate"]["accuracy"] > 0.6


def test_wake_word_loop():
    from voice.wake_word import VoiceLoop, split_wake_word
    assert split_wake_word("Hey AutoIntel, check battery health") == (True, "check battery health")
    assert split_wake_word("what is the weather") == (False, "")

    heard = iter([("hey autointel show battery", "ok"), ("hey autointel", "ok"), ("why is it hot", "ok"),
                  ("random chatter", "ok"), ("hey autointel goodbye", "ok")])
    said, replies = [], []
    loop = VoiceLoop(listen_fn=lambda: next(heard), speak_fn=said.append, handler=lambda c: f"ok:{c}",
                     on_reply=lambda c, r: replies.append((c, r)), sleep_fn=lambda s: None)
    assert loop.run() == "stopped by voice"
    assert replies == [("show battery", "ok:show battery"), ("why is it hot", "ok:why is it hot")]
    assert "Yes?" in said


def test_wake_word_loop_gives_up_after_repeated_errors():
    from voice.wake_word import VoiceLoop
    delays = []
    loop = VoiceLoop(listen_fn=lambda: ("", "error"), speak_fn=lambda t: None, max_errors=3, sleep_fn=delays.append)
    assert "microphone" in loop.run().lower()
    assert delays == [1.0, 2.0]          # backoff grows, then it stops


def test_retrain_endpoint_works_for_admin(admin_token):
    res = client.post("/model/retrain", headers=H(admin_token))      # dry run: nothing is promoted
    assert res.status_code == 200, res.text
    assert "status" in res.json() or "candidate" in res.json()


# ---------------- anomaly detection, token refresh, desktop live telemetry ----------------
def test_anomaly_detection_flags_sudden_jumps_only():
    from backend.telemetry import detect_anomalies
    past = [{"engine_temperature": 90 + (i % 3), "battery_health": 85 - (i % 2)} for i in range(12)]
    assert detect_anomalies(past, {"engine_temperature": 91, "battery_health": 84}) == []        # normal wobble
    found = detect_anomalies(past, {"engine_temperature": 140, "battery_health": 84})
    assert [a["field"] for a in found] == ["engine_temperature"] and found[0]["direction"] == "high"
    assert detect_anomalies(past[:3], {"engine_temperature": 200}) == []                          # too little history


def test_anomaly_endpoint_and_ingest(admin_token, user_token, other_token, monkeypatch):
    _rule_prediction(monkeypatch)
    c = new_customer(user_token, email="anom@example.com", engine_temperature=90)
    for i in range(10):
        client.post("/telemetry", headers=H(admin_token), json={"customer_id": c["id"], "engine_temperature": 90 + i % 3})
    spike = client.post("/telemetry", headers=H(admin_token), json={"customer_id": c["id"], "engine_temperature": 150}).json()
    assert spike["anomalies"] and spike["anomalies"][0]["field"] == "engine_temperature"
    listed = client.get(f"/telemetry/{c['id']}/anomalies", headers=H(admin_token))
    assert listed.status_code == 200 and len(listed.json()) >= 1
    assert client.get(f"/telemetry/{c['id']}/anomalies", headers=H(user_token)).status_code == 200      # the owner
    assert client.get(f"/telemetry/{c['id']}/anomalies", headers=H(other_token)).status_code == 404     # someone else
    assert client.get(f"/telemetry/{c['id']}/anomalies").status_code == 401


def test_token_refresh(admin_token):
    assert client.post("/auth/refresh").status_code == 401
    res = client.post("/auth/refresh", headers=H(admin_token))
    assert res.status_code == 200 and res.json()["token"]
    assert client.get("/auth/me", headers=H(res.json()["token"])).status_code == 200


def test_desktop_live_telemetry_label():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from frontend import pyside_dashboard as pd
    QApplication.instance() or QApplication([])
    win = pd.AutoIntelWindow(user={"username": "admin", "role": "admin"})
    win.refresh_live_telemetry()
    assert win.live_label.text().startswith("Live")


# ---------------- data quality + model rollback ----------------
def _dirty_frame():
    import pandas as pd
    base = {"Email": "a@x.com", "Phone": "9876543210", "Company": "Tata", "Vehicle Model": "Nexon", "Service History": "Regular",
            "Vehicle Age (Years)": 3, "Mileage (km)": 40000, "Battery Health (%)": 80, "Engine Temperature (°C)": 90,
            "Tire Pressure (PSI)": 32, "Brake Wear (%)": 30, "Fuel Efficiency (km/L)": 15, "Risk Level": "Low"}
    rows = [dict(base, Email=f"u{i}@x.com") for i in range(5)]
    rows.append(dict(rows[0]))                                                    # exact duplicate
    rows.append(dict(base, Email="u7@x.com", Company="tata ", **{"Battery Health (%)": 180}))   # spelling + impossible value
    rows.append(dict(base, Email="bad-email", Phone="12"))
    return pd.DataFrame(rows)


def test_data_quality_finds_and_fixes_problems():
    from backend import data_quality as dq
    df = _dirty_frame()
    report = dq.check_frame(df)
    assert report["exact_duplicate_rows"] == 1 and report["bad_emails"] == 1 and report["bad_phones"] == 1
    assert report["out_of_range_or_not_numeric"] == {"Battery Health (%)": 1} and "Company" in report["inconsistent_spelling"]
    assert report["clean"] is False
    cleaned, done = dq.clean_frame(df)
    assert done["duplicates_dropped"] == 1 and done["impossible_numbers_blanked"] == 1
    assert set(cleaned["Company"]) == {"Tata"}
    assert done["rows_dropped_missing_values"] == 1 and len(cleaned) == 6     # the row whose battery value was impossible
    after = dq.check_frame(cleaned)
    assert after["exact_duplicate_rows"] == 0 and after["out_of_range_or_not_numeric"] == {} and after["missing_values"] == {}
    assert after["inconsistent_spelling"] == {}


def test_data_quality_cli_never_touches_the_original(tmp_path):
    from backend import data_quality as dq
    src = tmp_path / "d.csv"
    _dirty_frame().to_csv(src, index=False)
    before = src.read_bytes()
    assert dq.main(["--csv", str(src), "--fix", "--no-db"]) == 0
    assert src.read_bytes() == before and (tmp_path / "d_clean.csv").exists()


def test_model_versions_and_rollback(tmp_path, admin_token, user_token):
    from backend import retrain
    for name, text in (("vehicle_model.pkl", b"v2"), ("label_encoders.pkl", b"e2")):
        (tmp_path / name).write_bytes(text)
    old = tmp_path / "versions" / "20240101_000000"
    old.mkdir(parents=True)
    (old / "vehicle_model.pkl").write_bytes(b"v1")
    (old / "label_encoders.pkl").write_bytes(b"e1")
    assert retrain.list_versions(tmp_path) == ["20240101_000000"]
    res = retrain.rollback(tmp_path)
    assert res["restored"] == "20240101_000000" and (tmp_path / "vehicle_model.pkl").read_bytes() == b"v1"
    saved = tmp_path / "versions" / res["previous_saved_as"]
    assert (saved / "vehicle_model.pkl").read_bytes() == b"v2"                    # the replaced model can be restored
    with pytest.raises(LookupError):
        retrain.rollback(tmp_path, "nope")
    assert client.post("/model/rollback", headers=H(user_token)).status_code == 403
    assert client.get("/model/versions", headers=H(admin_token)).status_code == 200


# ---------------- service centres: the customer chooses where, the admin sees where ----------------
def _book(phone, **over):
    body = {"customer_name": "A", "phone": phone, "vehicle_model": "X5", "service_type": "Oil",
            "booking_date": "2026-10-01", "booking_time": "10:00", "company": "BMW"}
    body.update(over)
    return client.post("/booking", json=body)


def test_service_centres_are_listed_and_filtered_by_city():
    allc = client.get("/service-centers").json()
    assert len(allc) >= 20 and all(c["active"] for c in allc)
    pune = client.get("/service-centers", params={"city": "pune"}).json()           # case-insensitive
    assert pune and {c["city"] for c in pune} == {"Pune"}
    assert pune[0]["map_url"].startswith("https://www.openstreetmap.org/") and pune[0]["label"]
    assert client.get("/service-centers", params={"city": "Atlantis"}).json() == []


def test_booking_stores_the_chosen_centre_and_both_sides_can_see_it(admin_token, user_token):
    new_customer(user_token, phone="9000000071")
    centre = client.get("/service-centers", params={"city": "Hyderabad"}).json()[0]
    r = _book("9000000071", center_id=centre["id"])
    assert r.status_code == 200 and r.json()["result"]["center_id"] == centre["id"]
    assert centre["name"] in r.json()["result"]["dealer_name"]

    for token in (admin_token, user_token):                                         # admin and the owner both see where
        row = next(b for b in client.get("/bookings", headers=H(token)).json() if b["id"] == r.json()["result"]["id"])
        assert row["center_name"] == centre["name"] and row["center_city"] == "Hyderabad"
        assert row["center_map_url"] and row["center_address"]


def test_booking_with_an_unknown_or_switched_off_centre_is_refused(admin_token, user_token):
    assert _book("9000000072", center_id=999999).status_code == 400
    made = client.post("/service-centers", headers=H(admin_token), json={"name": "Temp Garage", "city": "Pune"})
    cid = made.json()["center"]["id"]
    assert _book("9000000072", center_id=cid).status_code == 200
    off = client.put(f"/service-centers/{cid}", headers=H(admin_token), json={"active": False})
    assert off.status_code == 200 and off.json()["center"]["active"] is False
    assert cid not in {c["id"] for c in client.get("/service-centers").json()}       # no longer offered
    assert _book("9000000072", center_id=cid).status_code == 400                    # and cannot be booked


def test_only_admin_manages_centres_and_sees_the_per_centre_summary(admin_token, user_token):
    body = {"name": "Nope", "city": "Pune"}
    assert client.post("/service-centers", json=body).status_code == 401
    assert client.post("/service-centers", headers=H(user_token), json=body).status_code == 403
    assert client.put("/service-centers/1", headers=H(user_token), json={"active": False}).status_code == 403
    assert client.get("/service-centers/summary", headers=H(user_token)).status_code == 403
    assert client.put("/service-centers/999999", headers=H(admin_token), json={"active": True}).status_code == 404

    new_customer(user_token, phone="9000000073")
    centre = client.get("/service-centers", params={"city": "Chennai"}).json()[0]
    assert _book("9000000073", center_id=centre["id"]).status_code == 200
    summary = {r["center_id"]: r for r in client.get("/service-centers/summary", headers=H(admin_token)).json()}
    assert summary[centre["id"]]["bookings"] >= 1 and summary[centre["id"]]["pending"] >= 1


def test_booking_without_a_centre_still_works_for_older_clients(admin_token):
    r = _book("9000000074")
    assert r.status_code == 200 and r.json()["result"]["dealer_name"] == "Authorized Service Center"
    assert r.json()["result"]["center_id"] is None


def test_centres_are_created_again_when_the_table_is_missing():
    """An older database file (or a dashboard that starts before the API) must not leave the booking form empty."""
    from backend.database import engine
    from backend.models import ServiceCenter
    from backend.service_centers import list_centers
    ServiceCenter.__table__.drop(engine)
    assert len(list_centers()) >= 20


def test_sample_centres_cover_many_cities_and_topping_up_adds_only_missing_ones():
    from backend.service_centers import _SAMPLE, list_centers, seed_default_centers
    assert len({c for c, *_ in _SAMPLE}) >= 60
    assert len(list_centers(include_inactive=True)) >= len(_SAMPLE)
    assert seed_default_centers() == 0  # nothing missing, nothing duplicated


def test_detect_script_language_picks_the_speech_language_from_the_writing_system():
    from frontend.i18n import detect_script_language
    assert detect_script_language("బ్యాటరీ ఎలా ఉంది?") == "te-IN"
    assert detect_script_language("मेरी गाड़ी की बैटरी कैसी है") == "hi-IN"
    assert detect_script_language("எனது பேட்டரி") == "ta-IN"
    assert detect_script_language("バッテリーの状態") == "ja-JP"
    assert detect_script_language("How is my battery?") == ""     # Latin letters: keep the sidebar language
    assert detect_script_language("") == "" and detect_script_language(None) == ""
