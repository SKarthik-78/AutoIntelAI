"""tests/test_pending_features.py - calendar (.ics) export, centre-manager login, remaining-life estimate,
/metrics and the /api/v1 alias."""
from datetime import date, datetime, timedelta

import pytest

from test_backend import H, admin_token, client, new_customer, no_real_messages, other_token, user_token  # noqa: F401
from backend import service_extras as ex
from backend.models import _utcnow


def _book(phone, **over):
    body = {"customer_name": "A", "phone": phone, "vehicle_model": "X5", "service_type": "Oil & filter change",
            "booking_date": "2026-11-01", "booking_time": "10:00 AM", "company": "BMW"}
    body.update(over)
    return client.post("/booking", json=body)


# ---------------- calendar (.ics) ----------------
def test_ics_text_is_valid_escaped_and_folded():
    ics = ex.bookings_ics([{"id": 7, "booking_date": "2026-12-01", "booking_time": "02:30 PM", "status": "Booked",
                            "service_type": "Oil, filter; change " + "very long " * 12, "vehicle_model": "X5",
                            "center_name": "Hub", "center_address": "12 Main St, Pune"},
                           {"id": 8, "booking_date": "2026-12-02", "booking_time": "10:00 AM", "status": "Serviced",
                            "service_type": "Done", "vehicle_model": "X5"},
                           {"id": 9, "booking_date": "not a date", "status": "Booked", "service_type": "x"}])
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert ics.count("BEGIN:VEVENT") == 1                                             # serviced and undated ones are left out
    assert "DTSTART:20261201T143000" in ics and "DTEND:20261201T153000" in ics and "UID:booking-7@autointel.ai" in ics
    assert r"Oil\, filter\; change" in ics and "TRIGGER:-P1D" in ics
    assert all(len(line.encode("utf-8")) <= 75 for line in ics.split("\r\n"))
    assert "\n" not in ics.replace("\r\n", "")


def test_ics_never_splits_a_multibyte_character():
    ics = ex.bookings_ics([{"id": 1, "booking_date": "2026-12-01", "booking_time": "09:00", "status": "Booked",
                            "service_type": "सेवा " * 30, "vehicle_model": "X"}])
    unfolded = ics.replace("\r\n ", "")
    assert "सेवा सेवा" in unfolded and "�" not in unfolded


def test_calendar_endpoints_are_private(admin_token, user_token, other_token):
    new_customer(user_token, phone="9000002011")
    bid = _book("9000002011", booking_date="2026-12-10").json()["result"]["id"]
    one = client.get(f"/bookings/{bid}/calendar.ics", headers=H(user_token))
    assert one.status_code == 200 and one.headers["content-type"].startswith("text/calendar")
    assert "attachment" in one.headers["content-disposition"] and f"booking-{bid}@" in one.text
    assert client.get(f"/bookings/{bid}/calendar.ics", headers=H(other_token)).status_code == 404
    assert client.get(f"/bookings/{bid}/calendar.ics").status_code == 401
    assert client.get(f"/bookings/{bid}/calendar.ics", headers=H(admin_token)).status_code == 200
    mine = client.get("/bookings/calendar.ics", headers=H(user_token)).text
    other = client.get("/bookings/calendar.ics", headers=H(other_token)).text
    assert f"booking-{bid}@" in mine and f"booking-{bid}@" not in other


# ---------------- remaining useful life ----------------
def _readings(customer_id, values, start=None, step_hours=24, field="battery_health"):
    from backend.database import SessionLocal
    from backend.models import Telemetry
    start = start or _utcnow() - timedelta(hours=step_hours * len(values))
    db = SessionLocal()
    try:
        for i, v in enumerate(values):
            db.add(Telemetry(customer_id=customer_id, created_at=start + timedelta(hours=step_hours * i), **{field: v}))
        db.commit()
    finally:
        db.close()


def test_rul_projects_a_falling_battery(user_token):
    c = new_customer(user_token, phone="9000002021", vehicle_model="Rul Car")
    _readings(c["id"], [90, 85, 80, 75, 70])                               # loses 5 points a day, limit 40 -> 6 days from 70
    out = client.get(f"/customers/{c['id']}/rul", headers=H(user_token)).json()
    m = out["metrics"]["battery_health"]
    assert m["state"] == "getting worse" and abs(m["change_per_day"] + 5) < 0.01 and abs(m["days_left"] - 6) < 0.2
    assert out["soonest"]["metric"] == "battery_health" and out["readings"] == 5


def test_rul_stable_past_limit_and_not_enough_data(user_token, other_token):
    stable = new_customer(user_token, phone="9000002022", vehicle_model="Stable Car")
    _readings(stable["id"], [80, 80, 81, 80])
    assert client.get(f"/customers/{stable['id']}/rul", headers=H(user_token)).json()["metrics"]["battery_health"]["days_left"] is None
    gone = new_customer(user_token, phone="9000002023", vehicle_model="Past Car")
    _readings(gone["id"], [92, 88, 84, 90], field="brake_wear")           # already above the 80 limit
    m = client.get(f"/customers/{gone['id']}/rul", headers=H(user_token)).json()["metrics"]["brake_wear"]
    assert m["days_left"] == 0 and m["state"] == "past the limit"
    few = new_customer(user_token, phone="9000002024", vehicle_model="Few Car")
    _readings(few["id"], [90, 80])
    assert "Not enough readings" in client.get(f"/customers/{few['id']}/rul", headers=H(user_token)).json()["note"]
    quick = new_customer(user_token, phone="9000002025", vehicle_model="Quick Car")
    _readings(quick["id"], [90, 80, 70], step_hours=0.001)                 # all within seconds
    assert "too close together" in client.get(f"/customers/{quick['id']}/rul", headers=H(user_token)).json()["note"]
    assert client.get(f"/customers/{stable['id']}/rul", headers=H(other_token)).status_code == 404
    assert client.get(f"/customers/{stable['id']}/rul").status_code == 401


# ---------------- centre manager ----------------
def _manager(admin_token, centre_name, username):
    cid = client.post("/service-centers", headers=H(admin_token), json={"name": centre_name, "city": "Pune"}).json()["center"]["id"]
    r = client.post(f"/service-centers/{cid}/manager", headers=H(admin_token),
                    json={"username": username, "email": f"{username}@example.com", "password": "password123", "full_name": "Mgr"})
    assert r.status_code == 200, r.text
    login = client.post("/login", json={"username": username, "password": "password123"}).json()
    assert login["user"]["role"] == "center_manager" and login["user"]["center_id"] == cid
    return cid, login["token"]


def test_manager_sees_and_services_only_their_own_centre(admin_token, user_token):
    a, ta = _manager(admin_token, "Mgr Garage A", "mgr_a")
    b, tb = _manager(admin_token, "Mgr Garage B", "mgr_b")
    new_customer(user_token, phone="9000002031")
    ba = _book("9000002031", center_id=a, booking_date="2027-01-05").json()["result"]["id"]
    bb = _book("9000002031", center_id=b, booking_date="2027-01-06").json()["result"]["id"]
    ids_a = {x["id"] for x in client.get("/bookings", headers=H(ta)).json()}
    assert ba in ids_a and bb not in ids_a
    assert client.put(f"/bookings/{bb}/status", headers=H(ta), json={"status": "Serviced"}).status_code == 404   # not their centre
    done = client.put(f"/bookings/{ba}/status", headers=H(ta),
                      json={"status": "Serviced", "labour_charge": 500, "parts_charge": 100})
    assert done.status_code == 200 and done.json()["booking"]["status"] == "Serviced"
    row = next(x for x in client.get("/bookings", headers=H(ta)).json() if x["id"] == ba)
    assert row["labour_charge"] == 500                                                     # they see the bill they made
    me = client.get("/centre/me", headers=H(ta)).json()
    assert me["center"]["id"] == a and me["bookings"] >= 1
    assert client.get("/centre/me", headers=H(user_token)).status_code == 403              # a customer is not a manager


def test_manager_cannot_use_admin_features(admin_token):
    _, t = _manager(admin_token, "Mgr Garage C", "mgr_c")
    assert client.get("/customers", headers=H(t)).json() == []                             # no customer records
    for method, url, body in (("post", "/service-centers", {"name": "X", "city": "Y"}), ("get", "/service-centers/summary", None),
                              ("get", "/bookings/export.csv", None), ("post", "/reminders/send", {}),
                              ("get", "/service-centers/managers", None), ("get", "/metrics", None),
                              ("post", "/service-centers/1/manager", {"username": "evil", "email": "e@x.com", "password": "password123"})):
        r = getattr(client, method)(url, headers=H(t), **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (url, r.status_code)


def test_only_admin_creates_managers_and_input_is_checked(admin_token, user_token):
    cid = client.post("/service-centers", headers=H(admin_token), json={"name": "Mgr Garage D", "city": "Pune"}).json()["center"]["id"]
    good = {"username": "mgr_d", "email": "mgr_d@example.com", "password": "password123"}
    assert client.post(f"/service-centers/{cid}/manager", json=good).status_code == 401
    assert client.post(f"/service-centers/{cid}/manager", headers=H(user_token), json=good).status_code == 403
    assert client.post("/service-centers/999999/manager", headers=H(admin_token), json=good).status_code == 404
    assert client.post(f"/service-centers/{cid}/manager", headers=H(admin_token), json={**good, "password": "abc"}).status_code == 400
    assert client.post(f"/service-centers/{cid}/manager", headers=H(admin_token), json={**good, "email": "nope"}).status_code in (400, 422)
    assert client.post(f"/service-centers/{cid}/manager", headers=H(admin_token), json=good).status_code == 200
    assert client.post(f"/service-centers/{cid}/manager", headers=H(admin_token), json=good).status_code == 400   # name taken
    listed = client.get("/service-centers/managers", headers=H(admin_token)).json()
    assert any(m["username"] == "mgr_d" and m["center_name"] == "Mgr Garage D" for m in listed)
    assert "password" not in str(listed)


def test_register_cannot_create_a_manager():
    client.post("/register", json={"username": "sneaky_mgr", "email": "sm@x.com", "password": "password123", "role": "center_manager"})
    tok = client.post("/login", json={"username": "sneaky_mgr", "password": "password123"}).json()["token"]
    assert client.get("/centre/me", headers=H(tok)).status_code == 403


def test_a_manager_without_a_centre_has_no_powers():
    from backend.access import is_center_manager
    assert not is_center_manager({"role": "center_manager", "center_id": None})
    assert not is_center_manager({"role": "customer", "center_id": 3})
    assert is_center_manager({"role": "center_manager", "center_id": 3})


# ---------------- metrics and /api/v1 ----------------
def test_metrics_need_admin_or_token_and_count_requests(admin_token, user_token, monkeypatch):
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers=H(user_token)).status_code == 403
    client.get("/service-centers")
    text = client.get("/metrics", headers=H(admin_token)).text
    assert 'autointel_http_requests_total{method="GET",path="/service-centers",status="200"}' in text
    assert "autointel_bookings_total" in text and "autointel_uptime_seconds" in text
    monkeypatch.setenv("METRICS_TOKEN", "s3cret-token")
    assert client.get("/metrics", params={"token": "s3cret-token"}).status_code == 200
    assert client.get("/metrics", params={"token": "wrong"}).status_code == 401
    monkeypatch.delenv("METRICS_TOKEN")
    assert client.get("/metrics", params={"token": ""}).status_code == 401              # an empty token never matches


def test_metrics_use_route_templates_not_real_ids(admin_token, user_token):
    c = new_customer(user_token, phone="9000002041")
    client.get(f"/customers/{c['id']}", headers=H(user_token))
    text = client.get("/metrics", headers=H(admin_token)).text
    assert 'path="/customers/{customer_id}"' in text and f'path="/customers/{c["id"]}"' not in text


def test_api_v1_prefix_is_an_alias(admin_token, user_token):
    assert client.get("/api/v1/service-centers").json() == client.get("/service-centers").json()
    assert client.get("/api/v1/customers", headers=H(admin_token)).status_code == 200
    assert client.get("/api/v1/customers").status_code == 401
    assert client.get("/api/v1/does-not-exist").status_code == 404


# ---------------- automatic reminders (scheduler) ----------------
def test_scheduler_is_off_by_default_and_reads_its_settings(monkeypatch):
    from backend import scheduler
    monkeypatch.delenv("REMINDER_AUTO", raising=False)
    assert scheduler.enabled() is False and scheduler.start(lambda: {}) is False
    monkeypatch.setenv("REMINDER_AUTO", "1")
    assert scheduler.enabled() is True
    for raw, expected in (("360", 360), ("1", 5), ("0", 5), ("junk", 360), ("90.5", 90)):
        monkeypatch.setenv("REMINDER_INTERVAL_MINUTES", raw)
        assert scheduler.interval_minutes() == expected


def test_scheduler_runs_the_job_in_the_background_and_stops(monkeypatch):
    import threading
    from backend import scheduler
    monkeypatch.setenv("REMINDER_AUTO", "1")
    ran = threading.Event()
    calls = []

    def job():
        calls.append(1)
        ran.set()
        return {"due": 2, "reminded": 2, "emails_sent": 1}
    assert scheduler.start(job, first_delay_seconds=0.01) is True
    try:
        assert ran.wait(5), "the automatic run never happened"
        assert scheduler.start(job, first_delay_seconds=0.01) is False             # already running: no second loop
        st = scheduler.status()
        assert st["enabled"] and st["running"] and st["last_result"]["reminded"] == 2 and st["last_error"] is None
    finally:
        scheduler.stop()
    assert scheduler.status()["running"] is False and len(calls) == 1             # then it waits the interval


def test_a_failing_run_is_recorded_and_does_not_kill_the_loop(monkeypatch):
    import threading
    from backend import scheduler
    monkeypatch.setenv("REMINDER_AUTO", "1")
    monkeypatch.setenv("REMINDER_INTERVAL_MINUTES", "5")
    ran = threading.Event()

    def bad():
        ran.set()
        raise RuntimeError("mail server exploded")
    assert scheduler.start(bad, first_delay_seconds=0.01)
    try:
        assert ran.wait(5)
        for _ in range(50):
            if scheduler.status()["last_error"]:
                break
            threading.Event().wait(0.05)
        assert "mail server exploded" in scheduler.status()["last_error"] and scheduler.status()["running"]
    finally:
        scheduler.stop()


def test_manual_and_automatic_runs_never_overlap():
    import threading
    import time as _t
    from backend import scheduler
    active, worst = [0], [0]

    def job():
        active[0] += 1
        worst[0] = max(worst[0], active[0])
        _t.sleep(0.05)
        active[0] -= 1
        return {}
    threads = [threading.Thread(target=scheduler.run_locked, args=(job,)) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert worst[0] == 1                                                              # one at a time, always


def test_schedule_status_endpoint_is_admin_only(admin_token, user_token):
    assert client.get("/reminders/schedule").status_code == 401
    assert client.get("/reminders/schedule", headers=H(user_token)).status_code == 403
    out = client.get("/reminders/schedule", headers=H(admin_token)).json()
    assert {"enabled", "running", "interval_minutes", "runs", "last_run"} <= set(out)


def test_the_api_starts_the_loop_only_when_asked(monkeypatch):
    from fastapi.testclient import TestClient
    import backend.main as m
    from backend import scheduler
    monkeypatch.delenv("REMINDER_AUTO", raising=False)
    with TestClient(m.app):
        assert scheduler.status()["running"] is False
    monkeypatch.setenv("REMINDER_AUTO", "1")
    monkeypatch.setattr(m, "_send_reminders_now", lambda: {})
    with TestClient(m.app):
        assert scheduler.status()["running"] is True
    assert scheduler.status()["running"] is False                                     # stopped with the API
