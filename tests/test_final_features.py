"""tests/test_final_features.py - WhatsApp reminder links (free SMS replacement) and the 12-month cost forecast."""
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from test_backend import H, admin_token, client, new_customer, no_real_messages, other_token, user_token  # noqa: F401
from backend import service_extras as ex


@pytest.mark.parametrize("raw,expected", [
    ("98765 43210", "919876543210"), ("+91 98765 43210", "919876543210"), ("09876543210", "919876543210"),
    ("+44 20 7946 0958", "442079460958"), ("12345", ""), ("", ""), (None, ""), ("abc", ""),
])
def test_whatsapp_number(raw, expected):
    assert ex.whatsapp_number(raw) == expected


def test_whatsapp_link_has_the_encoded_text():
    link = ex.whatsapp_link("9876543210", "Hi & bye? 100%")
    u = urlparse(link)
    assert u.netloc == "wa.me" and u.path == "/919876543210"
    assert parse_qs(u.query)["text"] == ["Hi & bye? 100%"]
    assert ex.whatsapp_link("12", "x") == ""


def test_whatsapp_reminders_only_for_due_pending_bookings():
    today = date(2026, 11, 10)
    rows = [
        {"id": 1, "booking_date": "2026-11-11", "booking_time": "10:00 AM", "status": "Booked", "phone": "9876543210",
         "customer_name": "Asha", "vehicle_model": "X5", "service_type": "Oil & filter change"},
        {"id": 2, "booking_date": "2026-11-11", "booking_time": "11:00 AM", "status": "Serviced", "phone": "9876543210"},
        {"id": 3, "booking_date": "2026-12-30", "booking_time": "11:00 AM", "status": "Booked", "phone": "9876543210"},
        {"id": 4, "booking_date": "2026-11-10", "booking_time": "09:00 AM", "status": "Booked", "phone": "1"},
    ]
    out = ex.whatsapp_reminders(rows, [], today=today)
    assert [r["booking_id"] for r in out] == [4, 1]            # today first, then tomorrow
    assert out[1]["link"].startswith("https://wa.me/919876543210?text=") and "Booking #1" in out[1]["text"]
    assert out[0]["link"] == ""                                  # no usable number -> no link, still listed


def test_whatsapp_endpoint_is_admin_only_and_lists_tomorrows_booking(admin_token, user_token):
    new_customer(user_token, phone="9000003001")
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    r = client.post("/booking", json={"customer_name": "A", "phone": "9000003001", "vehicle_model": "X5", "service_type": "General service",
                                      "booking_date": tomorrow, "booking_time": "03:00 PM", "company": "BMW"})
    assert r.status_code == 200
    assert client.get("/reminders/whatsapp", headers=H(user_token)).status_code == 403
    assert client.get("/reminders/whatsapp").status_code in (401, 403)
    items = client.get("/reminders/whatsapp", headers=H(admin_token)).json()["items"]
    mine = next(i for i in items if i["booking_id"] == r.json()["result"]["id"])
    assert mine["link"].startswith("https://wa.me/919000003001?text=")


# ---------------- cost forecast ----------------
def _car(**over):
    base = {"mileage": 24000, "vehicle_age": 2, "battery_health": 90, "brake_wear": 20, "engine_temperature": 90, "tire_pressure": 32}
    base.update(over)
    return base


def test_forecast_uses_the_distance_driven_and_adds_gst():
    f = ex.cost_forecast(_car(), today=date(2026, 1, 15))
    assert f["km_per_month"] == 1000 and f["months"] == 12 and not f["urgent"]
    oil = [r for r in f["plan"] if "Oil & filter change" in r["services"]]
    assert [r["month"] for r in oil] == [6, 12]                  # every 6 months (10,000 km would be month 10)
    assert oil[0]["label"] == "Jun 2026" and oil[1]["label"] == "Dec 2026"   # month 1 = the current month
    assert f["total"] == pytest.approx(sum(r["cost"] for r in f["plan"]))
    assert f["monthly_average"] == pytest.approx(f["total"] / 12, abs=0.01)
    labour, parts = ex.SERVICE_PRICES["Oil & filter change"]
    assert f["by_service"]["Oil & filter change"] == pytest.approx(2 * (labour + parts) * 1.18)


def test_heavy_driver_gets_services_sooner():
    light = ex.cost_forecast(_car(mileage=6000), today=date(2026, 1, 1))
    heavy = ex.cost_forecast(_car(mileage=96000), today=date(2026, 1, 1))
    assert heavy["km_per_month"] == 4000 and light["km_per_month"] == 300
    assert heavy["total"] > light["total"]


def test_worn_parts_are_planned_for_month_one():
    f = ex.cost_forecast(_car(brake_wear=88, battery_health=30, tire_pressure=20, engine_temperature=120))
    first = f["plan"][0]
    assert first["month"] == 1
    assert {"Brake inspection / repair", "Tire service & alignment", "Engine / cooling system check"} <= set(first["services"])
    assert {u["service"] for u in f["urgent"]} >= {"Brake inspection / repair", "Battery check / replacement"}


def test_forecast_handles_missing_data_and_limits_months():
    f = ex.cost_forecast({}, months=99)
    assert f["months"] == 24 and f["km_per_month"] == 1000
    assert ex.cost_forecast({"mileage": "bad", "vehicle_age": None}, months=0)["months"] == 12   # 0 = "not given" -> default
    assert ex.cost_forecast({}, months=-5)["months"] == 1


def test_forecast_endpoint_is_private_to_the_owner(user_token, other_token, admin_token):
    c = new_customer(user_token, phone="9000003002", mileage=30000, vehicle_age=3)
    r = client.get(f"/customers/{c['id']}/cost-forecast", headers=H(user_token))
    assert r.status_code == 200 and r.json()["total"] > 0 and r.json()["plan"]
    assert client.get(f"/customers/{c['id']}/cost-forecast", headers=H(other_token)).status_code == 404
    assert client.get(f"/customers/{c['id']}/cost-forecast?months=6", headers=H(admin_token)).json()["months"] == 6


# ---------------- desktop booking window ----------------
def _qt():
    import os
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_desktop_booking_window_lists_centres_slots_and_cost():
    _qt()
    from frontend.desktop_booking import BookingDialog, service_names
    user = {"Owner Name": "Asha", "Phone": "9876543210", "Vehicle Model": "X5", "Company": "BMW", "City": "Hyderabad", "Risk Level": "High"}
    d = BookingDialog(None, user)
    assert d.centre_box.count() >= 100 and "Hyderabad" in d.centre_box.itemText(0)      # the customer's city comes first
    assert d.slot_box.count() == 8 and "left" in d.slot_box.itemText(0)
    assert "Estimated cost" in d.info.text() and "Other" not in service_names()
    v = d.values()
    assert v["center_id"] and v["booking_time"] and v["service_type"]


def test_desktop_booking_saves_and_a_full_slot_is_refused():
    _qt()
    from backend.booking import SlotFullError
    from frontend.desktop_booking import BookingDialog, first_free_day, make_booking
    user = {"Owner Name": "Desk", "Phone": "9000004001", "Vehicle Model": "X5", "Company": "BMW", "City": "Pune"}
    d = BookingDialog(None, user)
    cid = d.centre_box.currentData()
    day = first_free_day(cid)
    v = {"center_id": cid, "center_name": "Hub", "service_type": "General service", "booking_date": day, "booking_time": "10:00 AM"}
    ids = []
    try:
        for _ in range(3):
            ids.append(make_booking(user, v)["id"])               # capacity of a centre is 3 by default
        with pytest.raises(SlotFullError):
            make_booking(user, v)
        from PySide6.QtCore import QDate
        d.date_edit.setDate(QDate.fromString(day, "yyyy-MM-dd"))
        d.refresh_slots()                                          # (setDate does not fire when the day is unchanged)
        assert "FULL" in d.slot_box.itemText(d.slot_box.findData("10:00 AM"))
    finally:
        from backend.database import SessionLocal
        from backend.models import Booking
        db = SessionLocal()
        db.query(Booking).filter(Booking.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
        db.close()
