"""
tests/test_backend.py - run from the project root:  pytest -q
Uses a throw-away SQLite database, so your real autointel.db is untouched.
"""
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp) / 'test.db'}"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["MAX_LOGIN_ATTEMPTS"] = "3"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.create_admin import promote_user
from backend.prediction import predict_vehicle_risk

client = TestClient(app)


@pytest.fixture(autouse=True)
def no_real_messages(monkeypatch):
    """A developer's .env may hold real Gmail credentials: tests must never
    use them. Every test gets fakes that record the call and report 'not delivered'."""
    import backend.main as main_module
    sent = {"email": []}
    # .env redirects alerts to the owner's own addresses; tests must start from "no redirect"
    # (tests that need a redirect set it themselves with monkeypatch.setenv).
    for name in ("NOTIFY_EMAIL_TO",):   # a developer's .env must not change the tests
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(main_module, "send_email_detailed",
                        lambda to_email=None, subject="", message="", html_message=None:
                        sent["email"].append(to_email) or (False, "disabled in tests"))
    return sent


def H(token):
    return {"Authorization": f"Bearer {token}"}


def register_and_login(username, email, password="password123"):
    client.post("/register", json={"username": username, "email": email, "password": password})
    r = client.post("/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def admin_token():
    register_and_login("admin1", "admin1@example.com")
    assert promote_user("admin1")
    return client.post("/login", json={"username": "admin1", "password": "password123"}).json()["token"]


@pytest.fixture(scope="module")
def user_token():
    return register_and_login("cust1", "cust1@example.com")


@pytest.fixture(scope="module")
def other_token():
    return register_and_login("cust2", "cust2@example.com")


def new_customer(token, **over):
    body = {"customer_name": "A", "email": "a@x.com", "phone": "9999999999", "city": "X",
            "company": "BMW", "vehicle_model": "X5", "battery_health": 20, "brake_wear": 90,
            "risk_level": "High", "predicted_issue": "Battery Failure"}
    body.update(over)
    r = client.post("/customers", headers=H(token), json=body)
    assert r.status_code == 200, r.text
    return r.json()["customer"]


# ---------------- auth ----------------
def test_register_ignores_client_role():
    client.post("/register", json={"username": "sneaky", "email": "s@x.com",
                                   "password": "password123", "role": "admin"})
    token = register_and_login("sneaky", "s@x.com")
    assert client.delete("/customers/1", headers=H(token)).status_code == 403


def test_weak_password_rejected():
    r = client.post("/register", json={"username": "weak", "email": "w@x.com", "password": "abc"})
    assert r.status_code == 400


def test_duplicate_email_no_sql_leak():
    register_and_login("dupe1", "dupe@x.com")
    r = client.post("/register", json={"username": "dupe2", "email": "DUPE@x.com", "password": "password123"})
    assert r.status_code == 400
    assert "SQL" not in r.text and "$2b$" not in r.text


def test_login_errors_are_generic_and_long_password_safe():
    a = client.post("/login", json={"username": "nobody", "password": "x"}).json()["detail"]
    register_and_login("gen1", "gen1@x.com")
    b = client.post("/login", json={"username": "gen1", "password": "wrong"}).json()["detail"]
    assert a == b
    assert client.post("/login", json={"username": "gen1", "password": "x" * 200}).status_code in (401, 429)


def test_login_rate_limit():
    register_and_login("rl1", "rl1@x.com")
    codes = [client.post("/login", json={"username": "rl1", "password": "bad"}).status_code for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[-1] == 429


def test_endpoints_require_token_and_reject_tampering(user_token):
    assert client.get("/customers").status_code == 401
    assert client.get("/customers", headers=H(user_token[:-2] + "xx")).status_code == 401
    assert client.get("/customers", headers=H(user_token)).status_code == 200


# ---------------- customers ----------------
def test_partial_update_keeps_other_fields(user_token):
    c = new_customer(user_token)
    r = client.put(f"/customers/{c['id']}", headers=H(user_token), json={"phone": "1111111111"})
    got = r.json()["customer"]
    assert got["phone"] == "1111111111"
    assert (got["battery_health"], got["brake_wear"], got["risk_level"], got["company"]) == (20.0, 90.0, "High", "BMW")


def test_validation(user_token):
    assert client.post("/customers", headers=H(user_token),
                       json={"customer_name": "B", "email": "nope", "phone": "9999999999"}).status_code == 422
    c = new_customer(user_token)
    assert client.put(f"/customers/{c['id']}", headers=H(user_token), json={"phone": "12"}).status_code == 422


def test_delete_admin_only(admin_token, user_token):
    c = new_customer(user_token)
    assert client.delete(f"/customers/{c['id']}", headers=H(user_token)).status_code == 403
    assert client.delete(f"/customers/{c['id']}", headers=H(admin_token)).status_code == 200


# ---------------- report / booking ----------------
def test_report_download_and_traversal(user_token):
    c = new_customer(user_token)
    r = client.post("/report", headers=H(user_token), json={"customer_id": c["id"]}).json()
    assert "/" not in r["filename"] and "pdf_path" not in r
    assert client.get(r["download_url"], headers=H(user_token)).status_code == 200
    assert client.get("/report/download/..%2Fsecrets.txt", headers=H(user_token)).status_code in (400, 404)


def test_booking_public_list_protected(user_token):
    r = client.post("/booking", json={"customer_name": "A", "phone": "1", "vehicle_model": "X5",
                                      "service_type": "Oil", "booking_date": "2026-10-01",
                                      "booking_time": "10:00", "company": "BMW"})
    assert r.status_code == 200 and r.json()["result"]["company"] == "BMW"
    assert client.get("/bookings").status_code == 401
    assert client.get("/bookings", headers=H(user_token)).status_code == 200


def test_admin_can_mark_a_booking_serviced_and_undo(admin_token, user_token, other_token):
    new_customer(user_token, phone="9000000021")
    r = client.post("/booking", json={"customer_name": "A", "phone": "9000000021", "vehicle_model": "X5",
                                      "service_type": "Oil", "booking_date": "2026-10-01",
                                      "booking_time": "10:00", "company": "BMW"})
    assert r.status_code == 200 and r.json()["result"]["status"] == "Booked"      # new bookings start as pending
    bid = r.json()["result"]["id"]
    url = f"/bookings/{bid}/status"

    assert client.put(url, json={"status": "Serviced"}).status_code == 401              # not signed in
    assert client.put(url, headers=H(user_token), json={"status": "Serviced"}).status_code == 403   # customers can't
    assert client.put(url, headers=H(admin_token), json={"status": "Done"}).status_code == 422      # unknown status
    assert client.put("/bookings/999999/status", headers=H(admin_token), json={"status": "Serviced"}).status_code == 404

    r = client.put(url, headers=H(admin_token), json={"status": "serviced"})        # case-insensitive
    assert r.status_code == 200 and r.json()["booking"]["status"] == "Serviced"
    mine = {b["id"]: b["status"] for b in client.get("/bookings", headers=H(user_token)).json()}
    assert mine[bid] == "Serviced"                                                 # the customer sees it too
    assert bid not in {b["id"] for b in client.get("/bookings", headers=H(other_token)).json()}

    r = client.put(url, headers=H(admin_token), json={"status": "Booked"})          # "Undo"
    assert r.status_code == 200 and r.json()["booking"]["status"] == "Booked"


def test_serviced_booking_gets_a_bill_that_only_admin_sets_and_only_its_owner_reads(admin_token, user_token, other_token):
    new_customer(user_token, phone="9000000031")
    r = client.post("/booking", json={"customer_name": "A", "phone": "9000000031", "vehicle_model": "X5",
                                      "service_type": "Brake inspection / repair", "booking_date": "2026-10-01",
                                      "booking_time": "10:00", "company": "BMW"})
    b = r.json()["result"]
    assert not any(k in b for k in ("labour_charge", "parts_charge", "discount", "gst_percent", "bill_notes"))   # public endpoint: no bill data
    url = f"/bookings/{b['id']}/status"
    bill = {"status": "Serviced", "labour_charge": 1500, "parts_charge": 2350.5, "discount": 100,
            "gst_percent": 18, "notes": "  Front pads replaced  "}

    assert client.put(url, headers=H(user_token), json=bill).status_code == 403          # a customer cannot bill
    for bad in ({"labour_charge": -1}, {"parts_charge": 99_999_999}, {"gst_percent": 101},
                {"discount": 5000}, {"notes": "x" * 501}):                                   # discount > labour + parts, etc.
        assert client.put(url, headers=H(admin_token), json={**bill, **bad}).status_code == 422, bad

    r = client.put(url, headers=H(admin_token), json=bill)
    assert r.status_code == 200
    got = r.json()["booking"]
    assert got["status"] == "Serviced" and got["serviced_at"]
    assert (got["labour_charge"], got["parts_charge"], got["discount"], got["gst_percent"]) == (1500.0, 2350.5, 100.0, 18.0)
    assert got["bill_notes"] == "Front pads replaced"

    mine = {x["id"]: x for x in client.get("/bookings", headers=H(user_token)).json()}      # the owner can read the bill...
    assert mine[b["id"]]["status"] == "Serviced" and mine[b["id"]]["parts_charge"] == 2350.5
    assert mine[b["id"]]["bill_notes"] == "Front pads replaced"
    assert b["id"] not in {x["id"] for x in client.get("/bookings", headers=H(other_token)).json()}   # ...nobody else can
    admin_view = {x["id"]: x for x in client.get("/bookings", headers=H(admin_token)).json()}
    assert admin_view[b["id"]]["parts_charge"] == 2350.5 and admin_view[b["id"]]["bill_notes"] == "Front pads replaced"

    # editing the bill later keeps the original service time and changes only what was sent
    first_time = got["serviced_at"]
    r = client.put(url, headers=H(admin_token), json={"status": "Serviced", "labour_charge": 1600})
    assert r.json()["booking"]["labour_charge"] == 1600.0 and r.json()["booking"]["parts_charge"] == 2350.5
    assert r.json()["booking"]["serviced_at"] == first_time and r.json()["booking"]["bill_notes"] == "Front pads replaced"

    # "Undo" makes it pending again (and clears the service time); the amounts are kept for next time
    r = client.put(url, headers=H(admin_token), json={"status": "Booked"})
    assert r.json()["booking"]["status"] == "Booked" and r.json()["booking"]["serviced_at"] is None
    assert r.json()["booking"]["labour_charge"] == 1600.0


# ---------------- prediction ----------------
def test_dead_battery_is_not_low_risk():
    out = predict_vehicle_risk({"battery_health": 0, "brake_wear": 0,
                                "engine_temperature": 90, "tire_pressure": 32})
    assert out["risk_level"] == "High"


def test_healthy_vehicle_is_low_risk():
    out = predict_vehicle_risk({"battery_health": 95, "brake_wear": 10,
                                "engine_temperature": 85, "tire_pressure": 32})
    assert out["risk_level"] == "Low"


# ---------------- record-level access control ----------------
def test_customer_sees_only_own_records(admin_token, user_token, other_token):
    mine = new_customer(user_token, phone="9000000001")
    theirs = new_customer(other_token, phone="9000000002")
    seen = {c["id"] for c in client.get("/customers", headers=H(user_token)).json()}
    assert mine["id"] in seen and theirs["id"] not in seen
    everyone = {c["id"] for c in client.get("/customers", headers=H(admin_token)).json()}
    assert {mine["id"], theirs["id"]} <= everyone


def test_non_admin_new_record_is_forced_to_own_email(user_token):
    c = new_customer(user_token, email="someone-else@x.com")
    assert c["email"] == "cust1@example.com"


def test_cannot_read_edit_or_report_someone_elses_record(user_token, other_token):
    cid = new_customer(other_token)["id"]
    assert client.get(f"/customers/{cid}", headers=H(user_token)).status_code == 404
    assert client.put(f"/customers/{cid}", headers=H(user_token), json={"phone": "1111111111"}).status_code == 404
    assert client.post("/report", headers=H(user_token), json={"customer_id": cid}).status_code == 404
    # the owner can get the report; someone else cannot fetch the same file
    rep = client.post("/report", headers=H(other_token), json={"customer_id": cid}).json()
    assert client.get(rep["download_url"], headers=H(other_token)).status_code == 200
    assert client.get(rep["download_url"], headers=H(user_token)).status_code == 404


def test_non_admin_cannot_relink_a_record_but_admin_can(admin_token, user_token):
    c = new_customer(user_token)
    url = f"/customers/{c['id']}"
    assert client.put(url, headers=H(user_token), json={"email": "other@x.com"}).status_code == 403
    assert client.put(url, headers=H(user_token), json={"email": "CUST1@example.com"}).status_code == 200
    assert client.put(url, headers=H(admin_token), json={"email": "other@x.com"}).status_code == 200


def test_bookings_are_scoped_to_own_records(admin_token, user_token, other_token):
    new_customer(user_token, phone="9000000011")
    new_customer(other_token, phone="9000000012")
    for phone in ("9000000011", "9000000012"):
        r = client.post("/booking", json={"customer_name": "A", "phone": phone, "vehicle_model": "X5",
                                          "service_type": "Oil", "booking_date": "2026-10-01",
                                          "booking_time": "10:00", "company": "BMW"})
        assert r.status_code == 200
    mine = {b["phone"] for b in client.get("/bookings", headers=H(user_token)).json()}
    assert "9000000011" in mine and "9000000012" not in mine
    all_phones = {b["phone"] for b in client.get("/bookings", headers=H(admin_token)).json()}
    assert {"9000000011", "9000000012"} <= all_phones


def test_role_is_read_from_database_not_token():
    token = register_and_login("late_admin", "late@x.com")
    cid = new_customer(token)["id"]
    assert client.delete(f"/customers/{cid}", headers=H(token)).status_code == 403
    assert promote_user("late_admin")
    # same token, now an admin according to the database
    assert client.delete(f"/customers/{cid}", headers=H(token)).status_code == 200


def test_offline_login_fallback_is_rate_limited():
    from backend.auth import LOCKED_OUT_MESSAGE, login_user_limited
    register_and_login("offl", "offl@x.com")
    for _ in range(3):
        assert login_user_limited("offl", "bad")[0] is False
    ok, msg = login_user_limited("offl", "password123")  # even the right password is refused while locked
    assert ok is False and msg == LOCKED_OUT_MESSAGE


# ---------------- old database files ----------------
def test_legacy_database_is_migrated_to_the_current_models(tmp_path):
    """An autointel.db from an older version lacks columns the ORM selects; the
    bookings table used to be left without company/dealer_name/status/created_at,
    so /booking and /bookings failed with 'no such column'."""
    import sqlite3

    import backend.models  # noqa: F401  (registers the tables)
    from backend.database import Base, _migrate_sqlite

    db = tmp_path / "legacy.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE customers (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_name TEXT NOT NULL, email TEXT,
            phone TEXT, city TEXT, company TEXT, vehicle_model TEXT, vehicle_age INTEGER, mileage REAL,
            battery_health REAL, engine_temperature REAL, tire_pressure REAL, brake_wear REAL,
            fuel_efficiency REAL, service_history TEXT, insurance TEXT, warranty TEXT);
        CREATE TABLE bookings (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_name TEXT NOT NULL, phone TEXT,
            vehicle_model TEXT, service_type TEXT, booking_date TEXT, booking_time TEXT);
        INSERT INTO bookings (customer_name, vehicle_model, service_type, booking_date)
            VALUES ('A', 'X5', 'Oil', '2026-01-01');
    """)
    conn.commit()
    conn.close()

    _migrate_sqlite(str(db))
    _migrate_sqlite(str(db))  # running it again must be harmless

    conn = sqlite3.connect(db)
    for name in ("customers", "bookings"):
        have = {row[1] for row in conn.execute(f"PRAGMA table_info({name})")}
        assert set(Base.metadata.tables[name].columns.keys()) <= have, name
    assert conn.execute("SELECT status FROM bookings").fetchone()[0] == "Booked"  # old row keeps working
    conn.close()


# ---------------- Alerts page: "Mark reviewed" and "Notify customer" ----------------
def test_mark_reviewed_flag_is_stored_and_can_be_undone(admin_token, user_token):
    c = new_customer(user_token)
    assert c["reviewed"] is False
    url = f"/customers/{c['id']}"
    r = client.put(url, headers=H(admin_token), json={"reviewed": True})
    assert r.status_code == 200 and r.json()["customer"]["reviewed"] is True
    r = client.put(url, headers=H(admin_token), json={"reviewed": False})  # "Undo"
    assert r.status_code == 200 and r.json()["customer"]["reviewed"] is False


def test_notify_customer_flow(admin_token, user_token, other_token):
    cid = new_customer(user_token)["id"]
    body = {"customer_id": cid, "message": "Your brake pads need service."}

    # only an admin may send one
    assert client.post("/notifications", headers=H(user_token), json=body).status_code == 403
    assert client.post("/notifications", headers=H(admin_token),
                       json={"customer_id": 999999, "message": "x"}).status_code == 404
    assert client.post("/notifications", headers=H(admin_token),
                       json={"customer_id": cid, "message": "   "}).status_code == 422
    assert client.post("/notifications", headers=H(admin_token), json=body).status_code == 200

    # the owner sees it (unread), someone else does not
    notes = client.get(f"/notifications/{cid}", headers=H(user_token)).json()
    assert notes[0]["message"] == body["message"] and notes[0]["is_read"] is False
    assert client.get(f"/notifications/{cid}", headers=H(other_token)).status_code == 404
    assert client.get(f"/notifications/{cid}", headers=H(admin_token)).status_code == 200

    # dismissing: not by a stranger, yes by the owner
    nid = notes[0]["id"]
    assert client.put(f"/notifications/{nid}/read", headers=H(other_token)).status_code == 404
    assert client.put(f"/notifications/{nid}/read", headers=H(user_token)).status_code == 200
    assert client.get(f"/notifications/{cid}", headers=H(user_token)).json()[0]["is_read"] is True
    assert client.put("/notifications/999999/read", headers=H(admin_token)).status_code == 404


def test_deleting_a_customer_removes_their_notifications(admin_token, user_token):
    cid = new_customer(user_token)["id"]
    client.post("/notifications", headers=H(admin_token), json={"customer_id": cid, "message": "hello"})
    assert client.delete(f"/customers/{cid}", headers=H(admin_token)).status_code == 200
    from backend.notifications import get_notifications
    assert get_notifications(cid) == []


def test_admin_can_list_all_sent_notifications_customers_cannot(admin_token, user_token, other_token):
    cid = new_customer(user_token)["id"]
    client.post("/notifications", headers=H(admin_token), json={"customer_id": cid, "message": "Overview test message"})
    assert client.get("/notifications", headers=H(user_token)).status_code == 403
    assert client.get("/notifications", headers=H(other_token)).status_code == 403
    assert client.get("/notifications").status_code == 401
    rows = client.get("/notifications", headers=H(admin_token)).json()
    mine = [n for n in rows if n["customer_id"] == cid]
    assert mine and mine[0]["message"] == "Overview test message" and mine[0]["is_read"] is False
    assert rows == sorted(rows, key=lambda n: -n["id"])        # newest first
    assert len(client.get("/notifications?limit=1", headers=H(admin_token)).json()) == 1


# ---------------- "saved" is not "delivered": the real e-mail result is reported ----------------
def test_notify_reports_real_delivery_result(admin_token, user_token, no_real_messages):
    c = new_customer(user_token, phone="9876543210")
    r = client.post("/notifications", headers=H(admin_token), json={"customer_id": c["id"], "message": "Hello"})
    assert r.status_code == 200
    body = r.json()
    assert body["notification"]["message"] == "Hello"                      # saved in the app...
    assert body["email"] == {"to": "cust1@example.com", "sent": False,
                             "reason": "cust1@example.com: disabled in tests"}                    # ...but NOT delivered
    assert "sms" not in body                                               # no SMS channel any more
    assert no_real_messages["email"] == ["cust1@example.com"]


def test_delivery_failures_are_explained_in_plain_english():
    import smtplib
    import socket
    from backend.email_service import explain_smtp_error

    assert "rejected the e-mail address / password" in explain_smtp_error(smtplib.SMTPAuthenticationError(535, b"bad"))
    assert "could not find the mail server" in explain_smtp_error(socket.gaierror())
    assert "timed out" in explain_smtp_error(socket.timeout())
    assert "refused" in explain_smtp_error(smtplib.SMTPRecipientsRefused({"x@y.com": (550, b"no")}))
    assert "could not reach" in explain_smtp_error(OSError(101, "Network is unreachable"))


# ---------------- alerts can be redirected to YOUR OWN e-mail / phone (NOTIFY_EMAIL_TO) ----------------
def test_alerts_go_to_the_configured_addresses_not_the_customers(admin_token, user_token, monkeypatch, no_real_messages):
    monkeypatch.setenv("NOTIFY_EMAIL_TO", "owner@example.com; second@example.com")
    c = new_customer(user_token, phone="9876543210", customer_name="Asha Rao")
    r = client.post("/notifications", headers=H(admin_token),
                    json={"customer_id": c["id"], "message": "Brake pads need service."})
    assert r.status_code == 200
    body = r.json()
    assert no_real_messages["email"] == ["owner@example.com", "second@example.com"]     # NOT cust1@example.com
    assert body["email"]["to"] == "owner@example.com, second@example.com"
    # the customer still gets the in-app notification
    notes = client.get(f"/notifications/{c['id']}", headers=H(user_token)).json()
    assert notes and notes[0]["message"] == "Brake pads need service."


def test_without_overrides_the_customers_own_contact_details_are_used(admin_token, user_token, monkeypatch, no_real_messages):
    monkeypatch.delenv("NOTIFY_EMAIL_TO", raising=False)
    c = new_customer(user_token, phone="9876543210")
    client.post("/notifications", headers=H(admin_token), json={"customer_id": c["id"], "message": "x"})
    assert no_real_messages["email"] == ["cust1@example.com"]


def test_notify_target_helpers():
    import os
    from backend import notify_targets as nt
    os.environ.pop("NOTIFY_EMAIL_TO", None)
    cust = {"id": 4, "customer_name": "Asha", "email": "a@x.com", "phone": "9876543210", "company": "BMW", "vehicle_model": "X5"}
    assert nt.email_recipients(cust) == ["a@x.com"] and nt.email_recipients({"email": " "}) == []
    assert nt.build_email(cust, "msg") == ("AutoIntel AI - Vehicle Alert", "msg")             # unchanged when not redirected
    os.environ["NOTIFY_EMAIL_TO"] = " one@x.com ,two@x.com;; "
    try:
        assert nt.email_recipients(cust) == ["one@x.com", "two@x.com"]
        subject, body = nt.build_email(cust, "msg")
        assert "Asha" in subject and "BMW X5" in subject and "a@x.com" in body and "msg" in body   # says who it is about
    finally:
        os.environ.pop("NOTIFY_EMAIL_TO", None)
    assert nt.summarise([]) ["sent"] is False
    s = nt.summarise([("a@x.com", True, "delivered"), ("b@x.com", False, "rejected")])
    assert s == {"to": "a@x.com, b@x.com", "sent": False, "reason": "b@x.com: rejected"}
    assert nt.summarise([("a@x.com", True, "delivered")]) == {"to": "a@x.com", "sent": True, "reason": "delivered"}


# ---------------- forgot password ----------------
def test_forgot_password_flow(monkeypatch):
    import re
    import backend.auth as auth_module
    mails = []
    monkeypatch.setattr(auth_module, "send_email_detailed",
                        lambda to, subject, text, page=None: mails.append((to, text)) or (True, "delivered"))
    client.post("/register", json={"username": "forgetful", "email": "forget@example.com", "password": "oldpassword1"})

    # unknown account: same answer, nothing sent (can't be used to find out who has an account)
    r = client.post("/forgot-password", json={"identifier": "nobody-here"})
    assert r.status_code == 200 and not mails
    known = client.post("/forgot-password", json={"identifier": "forgetful"})
    assert known.status_code == 200 and known.json() == r.json()
    assert len(mails) == 1 and mails[0][0] == "forget@example.com"
    code = re.search(r"code is: (\d{6})", mails[0][1]).group(1)

    # asking again straight away does not send a second e-mail
    client.post("/forgot-password", json={"identifier": "forget@example.com"})
    assert len(mails) == 1

    body = {"identifier": "forgetful", "code": code, "new_password": "brandnewpass1"}
    assert client.post("/reset-password", json={**body, "code": "000000" if code != "000000" else "111111"}).status_code == 400
    assert client.post("/reset-password", json={**body, "new_password": "short"}).status_code == 400
    assert client.post("/reset-password", json=body).status_code == 200
    assert client.post("/login", json={"username": "forgetful", "password": "oldpassword1"}).status_code == 401
    assert client.post("/login", json={"username": "forgetful", "password": "brandnewpass1"}).status_code == 200
    assert client.post("/reset-password", json=body).status_code == 400  # a code works only once


def test_reset_code_locks_after_wrong_guesses_and_expires(monkeypatch):
    import re
    from datetime import timedelta
    import backend.auth as auth_module
    from backend.database import SessionLocal
    from backend.models import PasswordReset
    mails = []
    monkeypatch.setattr(auth_module, "send_email_detailed",
                        lambda to, subject, text, page=None: mails.append(text) or (True, "delivered"))
    client.post("/register", json={"username": "guesser", "email": "guess@example.com", "password": "oldpassword1"})
    client.post("/forgot-password", json={"identifier": "guesser"})
    code = re.search(r"code is: (\d{6})", mails[0]).group(1)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(auth_module.RESET_MAX_ATTEMPTS):
        assert client.post("/reset-password", json={"identifier": "guesser", "code": wrong,
                                                    "new_password": "brandnewpass1"}).status_code == 400
    # even the right code is refused once the guesses are used up
    assert client.post("/reset-password", json={"identifier": "guesser", "code": code,
                                                "new_password": "brandnewpass1"}).status_code == 400

    db = SessionLocal()
    try:
        rec = db.query(PasswordReset).order_by(PasswordReset.id.desc()).first()
        rec.attempts = 0
        rec.expires_at = rec.expires_at - timedelta(hours=1)
        db.commit()
    finally:
        db.close()
    assert client.post("/reset-password", json={"identifier": "guesser", "code": code,
                                                "new_password": "brandnewpass1"}).status_code == 400


# ---------------- demo sign-in ----------------
def test_demo_login_is_off_by_default_and_never_opens_an_admin(monkeypatch, admin_token, user_token):
    monkeypatch.delenv("DEMO_LOGIN", raising=False)
    assert client.get("/demo-customers").json() == []
    assert client.post("/demo-login", json={"username": "admin1"}).status_code == 403

    monkeypatch.setenv("DEMO_LOGIN", "1")
    new_customer(user_token)                                   # gives the "user1" account a vehicle record
    names = [c["username"] for c in client.get("/demo-customers").json()]
    assert names and "admin1" not in names
    pick = names[0]
    r = client.post("/demo-login", json={"username": pick})
    assert r.status_code == 200 and r.json()["user"]["role"] == "customer"
    assert client.get("/bookings", headers=H(r.json()["token"])).status_code == 200      # the token really works
    assert client.post("/demo-login", json={"username": "admin1"}).status_code == 403    # admins are never opened
    assert client.post("/demo-login", json={"username": "no-such-user"}).status_code == 403
    monkeypatch.setenv("DEMO_LOGIN", "0")
    assert client.post("/demo-login", json={"username": pick}).status_code == 403        # switched off again


# ---------------- customer feedback ----------------
def test_customer_feedback_about_vehicle_and_service(admin_token, user_token, other_token):
    cust = new_customer(user_token, phone="9000000077")
    cid = cust["id"]

    r = client.post("/feedback", headers=H(user_token), json={"customer_id": cid, "kind": "vehicle", "rating": 4,
                                                                "comment": "  Runs smoothly, battery feels weak <b>sometimes</b>  "})
    assert r.status_code == 200
    saved = r.json()["feedback"]
    assert saved["rating"] == 4 and saved["comment"].startswith("Runs smoothly") and saved["customer_id"] == cid
    assert saved["customer_name"] and saved["author"]

    for bad in ({"rating": 0}, {"rating": 6}, {"kind": "other"}, {"comment": "x" * 1001}):
        body = {"customer_id": cid, "kind": "vehicle", "rating": 3, "comment": "ok", **bad}
        assert client.post("/feedback", headers=H(user_token), json=body).status_code == 400, bad

    # nobody else can write about, or read, this customer's vehicle
    assert client.post("/feedback", headers=H(other_token),
                       json={"customer_id": cid, "kind": "vehicle", "rating": 1, "comment": "x"}).status_code == 404
    assert saved["id"] in {f["id"] for f in client.get("/feedback", headers=H(user_token)).json()}
    assert saved["id"] not in {f["id"] for f in client.get("/feedback", headers=H(other_token)).json()}
    assert saved["id"] in {f["id"] for f in client.get("/feedback", headers=H(admin_token)).json()}
    assert client.get("/feedback").status_code in (401, 403)

    # service feedback: only for a COMPLETED service of your own
    b = client.post("/booking", json={"customer_name": "A", "phone": "9000000077", "vehicle_model": "X5",
                                      "service_type": "General service", "booking_date": "2026-10-01",
                                      "booking_time": "10:00", "company": "BMW"}).json()["result"]
    svc = {"customer_id": cid, "kind": "service", "rating": 5, "comment": "Quick and clean", "booking_id": b["id"]}
    assert client.post("/feedback", headers=H(user_token), json=svc).status_code == 400       # not serviced yet
    assert client.put(f"/bookings/{b['id']}/status", headers=H(admin_token), json={"status": "Serviced"}).status_code == 200
    assert client.post("/feedback", headers=H(other_token), json=svc).status_code == 404      # not their booking
    ok = client.post("/feedback", headers=H(user_token), json=svc)
    assert ok.status_code == 200 and ok.json()["feedback"]["service_type"] == "General service"
    assert client.post("/feedback", headers=H(user_token), json=svc).status_code == 400       # only once per service
    assert client.post("/feedback", headers=H(user_token),
                       json={**svc, "booking_id": None}).status_code in (400, 404)


# ---------------- one booking, several services ----------------
def test_one_booking_can_cover_several_services(admin_token, user_token):
    new_customer(user_token, phone="9000000088")
    body = {"customer_name": "A", "phone": "9000000088", "vehicle_model": "X5", "company": "BMW",
            "booking_date": "2026-10-06", "booking_time": "10:00",
            "service_type": "Battery check / replacement + Engine / cooling system check + AC service"}
    r = client.post("/booking", json=body)
    assert r.status_code == 200 and r.json()["result"]["service_type"].count(" + ") == 2
    assert client.post("/booking", json={**body, "service_type": "   "}).status_code == 422          # nothing chosen
    assert client.post("/booking", json={**body, "service_type": "x" * 401}).status_code == 422      # absurdly long
    bid = r.json()["result"]["id"]
    done = client.put(f"/bookings/{bid}/status", headers=H(admin_token),
                      json={"status": "Serviced", "labour_charge": 3200, "parts_charge": 0})
    assert done.status_code == 200 and done.json()["booking"]["service_type"] == body["service_type"]


def test_condition_alert_lists_the_real_readings(admin_token, no_real_messages, monkeypatch):
    from backend import notify_targets as nt
    monkeypatch.setenv("NOTIFY_EMAIL_TO", "autointelai.project@gmail.com")
    cust = {"id": 9, "customer_name": "Asha", "email": "a@x.com", "phone": "1", "company": "BMW", "vehicle_model": "X5",
            "battery_health": 35, "engine_temperature": 92, "tire_pressure": 24, "brake_wear": 85, "fuel_efficiency": 12,
            "risk_level": "High", "predicted_issue": "Battery failure", "recommended_action": "Service now"}
    levels = {r["label"]: r["level"] for r in nt.condition_readings(cust)}
    assert levels == {"Battery health": "Critical", "Engine temperature": "OK", "Tyre pressure": "Watch",
                      "Brake wear": "Critical", "Fuel efficiency": "OK"}
    msg = nt.condition_message(cust)
    assert "High" in msg and "Battery health 35 %" in msg and "Engine temperature" not in msg
    html = nt.build_email_html(cust, msg)
    assert "High risk" in html and "Brake wear" in html and "<script" not in html
    assert nt.build_email_html({"customer_name": "<b>x</b>"}, "m").count("<b>x</b>") == 0   # escaped


def test_refresh_customers_gives_unique_names_and_keeps_linked_ones(user_token):
    from backend import refresh_customers as rc
    from backend.database import SessionLocal
    from backend.models import Customer
    for _ in range(3):
        new_customer(user_token)
    db = SessionLocal()
    try:
        keep = rc.protected_ids(db)
        changes = rc.plan(db, seed=5)
        assert changes and not ({ch["id"] for ch in changes} & keep)          # linked customers are never touched
        names = [ch["customer_name"].lower() for ch in changes]
        assert len(names) == len(set(names))                                    # no repeated name
        kept = {c.customer_name.lower() for c in db.query(Customer).all() if c.id in keep}
        assert not (set(names) & kept)
        assert all(ch["email"].endswith(("example.com", "example.org", "example.net")) for ch in changes)
    finally:
        db.close()


def test_demo_accounts_all_gives_every_customer_a_login(user_token, monkeypatch):
    from backend import demo_accounts as da
    from backend.auth import demo_customers
    from backend.database import SessionLocal
    from backend.models import Customer
    monkeypatch.setenv("DEMO_LOGIN", "1")
    for _ in range(3):
        new_customer(user_token)
    assert da.main(["--all"]) == 0                       # preview changes nothing
    assert da.main(["--all", "--apply", "--password", "DemoPass123"]) == 0
    db = SessionLocal()
    try:
        with_email = {c.email.strip().lower() for c in db.query(Customer).all() if (c.email or "").strip()}
    finally:
        db.close()
    listed = demo_customers()
    assert len(listed) >= len(with_email) - 1             # every customer is listed (limit no longer 300)
    assert da.main(["--all", "--apply", "--password", "DemoPass123"]) == 0   # re-run creates nothing more
    assert len(demo_customers()) == len(listed)


def test_renumber_puts_named_customer_first_and_list_is_ascending(user_token):
    from backend import renumber_customers as rn
    from backend.customer import get_customers
    for _ in range(3):
        new_customer(user_token)
    last = max(get_customers(), key=lambda c: c["id"])
    assert rn.main(["--first", last["customer_name"], "--apply", "--keep-reports"]) == 0
    rows = get_customers()
    assert [r["id"] for r in rows] == list(range(1, len(rows) + 1))      # 1, 2, 3 ... in order
    assert rows[0]["id"] == 1 and rows[0]["customer_name"] == last["customer_name"]


def test_renumber_bookings_closes_gaps_and_keeps_feedback_links(user_token):
    from backend import renumber_customers as rn
    from backend.booking import book_service, get_bookings
    from backend.database import SessionLocal
    from backend.models import Booking
    ids = [book_service(f"Gap Test {i}", f"90000000{i:02d}", "X5", "BMW", "2026-12-01", "10:00 AM", "Inspection", "Dealer")["id"]
           for i in range(3)]
    db = SessionLocal()
    try:
        db.query(Booking).filter(Booking.id == ids[1]).delete()          # leave a hole
        db.commit()
    finally:
        db.close()
    assert rn.main(["--bookings", "--apply", "--keep-reports"]) == 0
    got = sorted(b["id"] for b in get_bookings())
    assert got == list(range(1, len(got) + 1))
