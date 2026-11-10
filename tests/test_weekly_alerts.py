from datetime import date, datetime, timedelta

from backend import weekly_alerts as w

NOW = datetime(2026, 11, 5, 12, 0)


def cust(i, risk="High", **kw):
    d = {"id": i, "customer_name": f"Cust {i}", "company": "Tata", "vehicle_model": "Nexon", "vehicle_age": 3, "mileage": 41000,
         "battery_health": 71, "engine_temperature": 98, "tire_pressure": 30, "brake_wear": 60, "fuel_efficiency": 15,
         "risk_level": risk, "predicted_issue": "Brake wear", "recommended_action": "Replace pads"}
    d.update(kw)
    return d


def run(customers, notes=(), result=(True, "delivered"), **kw):
    sent, notes_made = [], []
    def send(to_email, subject, message):
        sent.append(to_email)
        return result
    out = w.send_weekly_alerts(customers, [], list(notes), send, lambda cid, t: notes_made.append((cid, t)),
                               lambda c: [f"c{c['id']}@x.com"], today=date(2026, 11, 5), now=NOW, **kw)
    return out, sent, notes_made


def test_text_has_vehicle_details_and_booking():
    b = [{"customer_name": "Cust 1", "status": "Booked", "booking_date": "2026-11-09", "booking_time": "10:00"}]
    t = w.weekly_alert_text(cust(1), b, date(2026, 11, 5))
    assert t.startswith("Weekly alert") and "Tata Nexon" in t and "41000 km" in t and "Brake wear" in t and "09 Nov 2026" in t
    assert "none yet" in w.weekly_alert_text(cust(1), [], date(2026, 11, 5))


def test_default_levels_skip_low():
    out, sent, _ = run([cust(1, "High"), cust(2, "Low"), cust(3, "Medium")])
    assert out["alerted"] == 2 and "c2@x.com" not in sent


def test_not_resent_within_a_week_but_after():
    recent = [{"customer_id": 1, "message": "Weekly alert x", "created_at": (NOW - timedelta(days=3)).isoformat()}]
    old = [{"customer_id": 1, "message": "Weekly alert x", "created_at": (NOW - timedelta(days=8)).isoformat()}]
    assert run([cust(1)], recent)[0]["alerted"] == 0
    assert run([cust(1)], old)[0]["alerted"] == 1


def test_other_notices_do_not_block():
    other = [{"customer_id": 1, "message": "Reminder: ...", "created_at": NOW.isoformat()}]
    assert run([cust(1)], other)[0]["alerted"] == 1


def test_cap_and_remaining():
    out, _, made = run([cust(i) for i in range(1, 11)], limit=4)
    assert out["alerted"] == 4 and out["remaining"] == 6 and len(made) == 4


def test_email_failures_stop_email_not_notices():
    out, sent, made = run([cust(i) for i in range(1, 9)], result=(False, "network"))
    assert len(made) == 8 and len(sent) == 3 and out["emails_failed"] == 3 and out["problems"]


def test_all_levels_env(monkeypatch):
    monkeypatch.setenv("WEEKLY_ALERT_LEVELS", "all")
    assert run([cust(1, "Low")])[0]["alerted"] == 1


def test_loop_off_by_default(monkeypatch):
    monkeypatch.delenv("WEEKLY_ALERT_AUTO", raising=False)
    assert w.start(lambda: {}) is False
