"""tests/test_service_features.py - nearest centre, slot capacity, cost estimate, ratings, reminders, history,
CSV export / import and "book a service now" suggestions."""
from datetime import date, timedelta

import pytest

from test_backend import H, admin_token, client, new_customer, no_real_messages, other_token, user_token  # noqa: F401
from backend import service_extras as ex


def _book(phone, **over):
    body = {"customer_name": "A", "phone": phone, "vehicle_model": "X5", "service_type": "Oil & filter change",
            "booking_date": "2026-11-01", "booking_time": "10:00 AM", "company": "BMW"}
    body.update(over)
    return client.post("/booking", json=body)


def _centre(city="Pune"):
    return client.get("/service-centers", params={"city": city}).json()[0]


# ---------------- nearest centre ----------------
def test_haversine_known_distance():
    assert 1130 < ex.haversine_km(28.6139, 77.2090, 19.0760, 72.8777) < 1180      # Delhi - Mumbai is about 1150 km
    assert ex.haversine_km(12.9, 77.6, 12.9, 77.6) == 0


def test_nearest_by_city_and_by_point():
    r = client.get("/service-centers/nearest", params={"city": "Pune", "limit": 3})
    assert r.status_code == 200 and len(r.json()["centers"]) == 3
    near = r.json()["centers"]
    assert near[0]["city"] == "Pune" and near[0]["distance_km"] < 30
    assert [c["distance_km"] for c in near] == sorted(c["distance_km"] for c in near)
    far = client.get("/service-centers/nearest", params={"lat": 12.97, "lon": 77.59}).json()["centers"]   # Bengaluru
    assert far[0]["city"] == "Bengaluru"
    assert client.get("/service-centers/nearest").status_code == 400                       # nothing to measure from
    assert client.get("/service-centers/nearest", params={"city": "Atlantis"}).status_code == 400
    assert client.get("/service-centers/nearest", params={"lat": 200, "lon": 10}).status_code == 400


# ---------------- slots and capacity ----------------
def test_a_full_slot_is_refused_and_shown_as_full(admin_token):
    cid = client.post("/service-centers", headers=H(admin_token),
                      json={"name": "Tiny Garage", "city": "Pune", "capacity": 2}).json()["center"]["id"]
    assert client.get("/service-centers", params={"city": "Pune"}).json()
    day = "2026-12-05"
    left = lambda: next(s for s in client.get(f"/service-centers/{cid}/slots", params={"date": day}).json()["slots"]
                        if s["time"] == "10:00 AM")["left"]
    assert left() == 2
    assert _book("9000001001", center_id=cid, booking_date=day).status_code == 200
    assert left() == 1
    assert _book("9000001002", center_id=cid, booking_date=day).status_code == 200
    assert left() == 0
    full = _book("9000001003", center_id=cid, booking_date=day)
    assert full.status_code == 409 and "full" in full.json()["detail"].lower()
    assert _book("9000001003", center_id=cid, booking_date=day, booking_time="11:00 AM").status_code == 200   # other time is fine
    assert _book("9000001003", center_id=cid, booking_date="2026-12-06").status_code == 200                   # other day is fine


def test_a_serviced_booking_frees_its_place(admin_token):
    cid = client.post("/service-centers", headers=H(admin_token), json={"name": "One Bay", "city": "Pune", "capacity": 1}).json()["center"]["id"]
    first = _book("9000001011", center_id=cid, booking_date="2026-12-07").json()["result"]["id"]
    assert _book("9000001012", center_id=cid, booking_date="2026-12-07").status_code == 409
    assert client.put(f"/bookings/{first}/status", headers=H(admin_token), json={"status": "Serviced"}).status_code == 200
    assert _book("9000001012", center_id=cid, booking_date="2026-12-07").status_code == 200


def test_slot_endpoint_validates_input():
    assert client.get("/service-centers/1/slots", params={"date": "not-a-date"}).status_code == 400
    assert client.get("/service-centers/999999/slots", params={"date": "2026-12-05"}).status_code == 404


def test_capacity_must_be_sensible(admin_token):
    for bad in (0, 51, -1):
        assert client.post("/service-centers", headers=H(admin_token), json={"name": "Bad", "city": "Pune", "capacity": bad}).status_code == 422
    assert client.put(f"/service-centers/{_centre()['id']}", headers=H(admin_token), json={"capacity": 4}).json()["center"]["capacity"] == 4


# ---------------- cost estimate ----------------
def test_cost_estimate_range_and_risk():
    low = client.post("/booking/estimate", json={"service_type": "Brake inspection / repair + AC service", "risk_level": "Low"}).json()
    high = client.post("/booking/estimate", json={"service_type": "Brake inspection / repair + AC service", "risk_level": "High"}).json()
    assert low["labour"] == 2400 and low["parts"] == 3300 and len(low["items"]) == 2
    assert low["subtotal_low"] == 2400 + round(3300 * 0.6)
    assert low["total_low"] <= low["total_high"] < high["total_high"]           # a high-risk vehicle costs more
    assert low["total_high"] == round((2400 + 3300) * 1.18, 2)
    assert client.post("/booking/estimate", json={"service_type": "  "}).status_code == 400
    odd = client.post("/booking/estimate", json={"service_type": "Wash"}).json()   # unknown service: zero, flagged
    assert odd["items"][0]["known"] is False and odd["total_high"] == 0


# ---------------- ratings ----------------
def test_centre_rating_comes_from_service_feedback(admin_token, user_token):
    c = new_customer(user_token, phone="9000001021")
    cid = client.post("/service-centers", headers=H(admin_token), json={"name": "Rated Garage", "city": "Pune"}).json()["center"]["id"]
    assert next(x for x in client.get("/service-centers", params={"city": "Pune"}).json() if x["id"] == cid)["rating"] is None
    bid = _book("9000001021", center_id=cid, booking_date="2026-12-08").json()["result"]["id"]
    client.put(f"/bookings/{bid}/status", headers=H(admin_token), json={"status": "Serviced"})
    r = client.post("/feedback", headers=H(user_token), json={"customer_id": c["id"], "kind": "service", "rating": 4, "booking_id": bid})
    assert r.status_code == 200, r.text
    row = next(x for x in client.get("/service-centers", params={"city": "Pune"}).json() if x["id"] == cid)
    assert row["rating"] == 4.0 and row["rating_count"] == 1


# ---------------- reminders ----------------
def test_reminders_split_due_and_overdue():
    t = date(2026, 6, 10)
    rows = [{"id": 1, "booking_date": "2026-06-10", "status": "Booked"}, {"id": 2, "booking_date": "2026-06-12", "status": "Booked"},
            {"id": 3, "booking_date": "2026-06-20", "status": "Booked"}, {"id": 4, "booking_date": "2026-06-01", "status": "Booked"},
            {"id": 5, "booking_date": "2026-06-11", "status": "Serviced"}, {"id": 6, "booking_date": "garbage", "status": "Booked"}]
    out = ex.reminders_for(rows, today=t, days=2)
    assert [r["id"] for r in out["due"]] == [1, 2] and [r["id"] for r in out["overdue"]] == [4]
    assert out["due"][0]["days_until"] == 0 and out["overdue"][0]["days_until"] == -9


def test_reminders_endpoint_is_scoped_to_the_user(admin_token, user_token, other_token):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    new_customer(user_token, phone="9000001031")
    bid = _book("9000001031", booking_date=tomorrow).json()["result"]["id"]
    mine = client.get("/reminders", headers=H(user_token)).json()
    assert bid in [b["id"] for b in mine["due"]] and all("labour_charge" not in b for b in mine["due"])
    assert bid not in [b["id"] for b in client.get("/reminders", headers=H(other_token)).json()["due"]]
    assert bid in [b["id"] for b in client.get("/reminders", headers=H(admin_token)).json()["due"]]
    assert client.get("/reminders").status_code == 401


def test_sending_reminders_is_admin_only_and_happens_once(admin_token, user_token, no_real_messages):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    c = new_customer(user_token, phone="9000001041")
    bid = _book("9000001041", booking_date=tomorrow, booking_time="03:00 PM").json()["result"]["id"]
    no_real_messages["email"].clear()
    assert client.post("/reminders/send", headers=H(user_token)).status_code == 403
    first = client.post("/reminders/send", headers=H(admin_token)).json()
    assert first["reminded"] >= 1 and any(d["booking_id"] == bid for d in first["details"])
    notes = client.get(f"/notifications/{c['id']}", headers=H(user_token)).json()
    assert any("Reminder" in n["message"] and f"#{bid}" in n["message"] for n in notes)
    assert no_real_messages["email"]                                                  # an e-mail was attempted
    second = client.post("/reminders/send", headers=H(admin_token)).json()
    assert all(d["booking_id"] != bid for d in second["details"])                     # never twice for one booking


# ---------------- booking confirmation e-mail ----------------
def test_booking_sends_a_confirmation_email_without_blocking_it(user_token, no_real_messages):
    new_customer(user_token, phone="9000001051")
    no_real_messages["email"].clear()
    r = _book("9000001051")
    assert r.status_code == 200 and r.json()["email"] == "queued"
    assert no_real_messages["email"]                                                  # sent in the background
    no_real_messages["email"].clear()
    assert _book("9000001999").status_code == 200                                     # nobody to write to: still books
    assert no_real_messages["email"] == []


def test_a_failing_mail_server_never_fails_the_booking(user_token, monkeypatch):
    import backend.main as m
    new_customer(user_token, phone="9000001061")

    def boom(**kw):
        raise RuntimeError("mail server exploded")
    monkeypatch.setattr(m, "send_email_detailed", boom)
    assert _book("9000001061").status_code == 200


# ---------------- vehicle history ----------------
def test_vehicle_history_totals_and_privacy(admin_token, user_token, other_token):
    c = new_customer(user_token, phone="9000001071", vehicle_model="History Car")
    a = _book("9000001071", vehicle_model="History Car", booking_date="2026-09-01").json()["result"]["id"]
    _book("9000001071", vehicle_model="History Car", booking_date="2026-09-20")
    client.put(f"/bookings/{a}/status", headers=H(admin_token),
               json={"status": "Serviced", "labour_charge": 1000, "parts_charge": 500, "discount": 100, "gst_percent": 10})
    h = client.get(f"/customers/{c['id']}/history", headers=H(user_token)).json()
    assert h["visits"] == 2 and h["serviced"] == 1 and h["pending"] == 1
    assert h["total_spent"] == round((1000 + 500 - 100) * 1.10, 2) and h["last_service_date"] == "2026-09-01"
    assert h["bookings"][0]["booking_date"] == "2026-09-20"                           # newest first
    assert client.get(f"/customers/{c['id']}/history", headers=H(other_token)).status_code == 404   # not their vehicle
    assert client.get(f"/customers/{c['id']}/history").status_code == 401
    assert client.get(f"/customers/{c['id']}/history", headers=H(admin_token)).status_code == 200
    assert client.get("/customers/999999/history", headers=H(admin_token)).status_code == 404


def test_history_includes_sensor_readings(admin_token, user_token):
    c = new_customer(user_token, phone="9000001081", vehicle_model="Sensor Car")
    client.post("/telemetry", headers=H(admin_token), json={"customer_id": c["id"], "battery_health": 55})
    h = client.get(f"/customers/{c['id']}/history", headers=H(user_token)).json()
    assert len(h["readings"]) == 1 and h["readings"][0]["battery_health"] == 55


# ---------------- CSV export ----------------
def test_bookings_export_is_admin_only_filtered_and_formula_safe(admin_token, user_token):
    cid = _centre("Chennai")["id"]
    _book("9000001091", customer_name="=cmd|' /C calc'!A0", center_id=cid, booking_date="2026-10-10")
    assert client.get("/bookings/export.csv").status_code == 401
    assert client.get("/bookings/export.csv", headers=H(user_token)).status_code == 403
    r = client.get("/bookings/export.csv", headers=H(admin_token), params={"center_id": cid})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert lines[0].startswith("id,booking_date,booking_time,customer_name")
    assert len(lines) >= 2 and "'=cmd" in text and ",=cmd" not in text               # a spreadsheet will not run it
    assert len(client.get("/bookings/export.csv", headers=H(admin_token), params={"center_id": 999999}).content.decode("utf-8-sig").strip().splitlines()) == 1
    assert client.get("/bookings/export.csv", headers=H(admin_token), params={"date_from": "oops"}).status_code == 400
    only = client.get("/bookings/export.csv", headers=H(admin_token), params={"status": "serviced"}).content.decode("utf-8-sig")
    assert "Booked" not in only


# ---------------- CSV import of centres ----------------
def test_centres_import(admin_token, user_token):
    csv_text = ("name,city,area,address,phone,brands,latitude,longitude,capacity\n"
                "Import Motors One,Testville,Old Town,1 High St,+91 11 2222 3333,BMW,12.5,77.5,5\n"
                "Import Motors Two,Testville,,,,,,,\n"
                "Import Motors One,Testville,,,,,,,\n"            # duplicate of the first
                ",Testville,,,,,,,\n"                              # no name
                "Bad Coords,Testville,,,,,95,10,\n"               # latitude out of range
                "Half Coords,Testville,,,,,12,,\n"                # latitude without longitude
                "Bad Cap,Testville,,,,,,,500\n")
    assert client.post("/service-centers/import", json={"csv": csv_text}).status_code == 401
    assert client.post("/service-centers/import", headers=H(user_token), json={"csv": csv_text}).status_code == 403
    r = client.post("/service-centers/import", headers=H(admin_token), json={"csv": csv_text})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["added"] == 2 and out["skipped"] == 1 and len(out["errors"]) == 4
    assert all(e.startswith("Line ") for e in out["errors"])
    got = {c["name"]: c for c in client.get("/service-centers", params={"city": "Testville"}).json()}
    assert got["Import Motors One"]["capacity"] == 5 and got["Import Motors One"]["latitude"] == 12.5
    assert got["Import Motors Two"]["capacity"] == 3
    again = client.post("/service-centers/import", headers=H(admin_token), json={"csv": csv_text}).json()
    assert again["added"] == 0                                                          # running it twice adds nothing


def test_centres_import_rejects_bad_files(admin_token):
    for bad in ("", "   \n", "title,town\nA,B\n"):
        assert client.post("/service-centers/import", headers=H(admin_token), json={"csv": bad}).status_code == 400
    assert "name,city" in client.get("/service-centers/import-template").json()["csv"]
    ok = client.post("/service-centers/import", headers=H(admin_token),
                     json={"csv": client.get("/service-centers/import-template").json()["csv"].replace("\r\n", "\n")})
    assert ok.status_code == 200 and ok.json()["errors"] == []                         # the template itself is valid


# ---------------- "book a service now" ----------------
def test_service_suggestions_only_for_vehicles_that_need_it(admin_token, user_token, other_token):
    ok = new_customer(user_token, phone="9000001101", vehicle_model="Healthy", battery_health=95, brake_wear=10,
                      risk_level="Low", predicted_issue="None")
    bad = new_customer(user_token, phone="9000001102", vehicle_model="Worn", battery_health=30, brake_wear=90, risk_level="High")
    booked = new_customer(user_token, phone="9000001103", vehicle_model="Already Booked", battery_health=30, risk_level="High")
    _book("9000001103", vehicle_model="Already Booked")
    mine = {s["customer_id"]: s for s in client.get("/service-suggestions", headers=H(user_token)).json()}
    assert ok["id"] not in mine and booked["id"] not in mine                          # healthy / already booked
    s = mine[bad["id"]]
    assert s["urgency"] == "Urgent" and "Battery check / replacement" in s["suggested_services"]
    assert "Brake inspection / repair" in s["suggested_services"] and len(s["reasons"]) >= 3
    assert bad["id"] not in {x["customer_id"] for x in client.get("/service-suggestions", headers=H(other_token)).json()}
    assert bad["id"] in {x["customer_id"] for x in client.get("/service-suggestions", headers=H(admin_token)).json()}
    assert client.get("/service-suggestions").status_code == 401


def test_suggestions_ignore_missing_readings():
    out = ex.service_suggestions([{"id": 1, "phone": "9000000000", "battery_health": 0, "tire_pressure": None,
                                   "engine_temperature": "", "brake_wear": "abc", "risk_level": "Low"}], [])
    assert out == []                                                                    # no readings = nothing to suggest
