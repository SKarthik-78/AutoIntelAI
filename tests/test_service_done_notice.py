"""tests/test_service_done_notice.py - the customer is told once when their vehicle has been serviced."""
from datetime import date

from test_backend import H, admin_token, client, new_customer, no_real_messages, user_token  # noqa: F401
from backend import service_extras as ex


def _booking(phone, service="Oil & filter change"):
    r = client.post("/booking", json={"customer_name": "Asha", "phone": phone, "vehicle_model": "X5", "service_type": service,
                                      "booking_date": "2026-10-01", "booking_time": "10:00 AM", "company": "BMW"})
    assert r.status_code == 200
    return r.json()["result"]["id"]


def test_text_has_what_was_done_bill_and_next_date():
    b = {"id": 7, "vehicle_model": "Swift", "service_type": "Oil & filter change", "labour_charge": 500, "parts_charge": 500,
         "gst_percent": 18, "center_name": "City Motors"}
    t = ex.service_done_text(b, {"customer_name": "Asha", "mileage": 12000, "vehicle_age": 1}, today=date(2026, 11, 1))
    assert "Asha" in t and "Swift" in t and "ready for pickup" in t and "#7" in t and "City Motors" in t
    assert "Rs 1,180.00" in t and "Next service due around" in t and "10,000 km or 6 months" in t
    assert "Bill:" not in ex.service_done_text({"id": 1, "service_type": "AC service"}, None)      # no bill yet -> no amount


def test_next_service_uses_the_shorter_of_km_or_months():
    heavy = {"mileage": 120000, "vehicle_age": 2}                       # 5000 km/month -> clamped 4000 -> 3 months < 6
    d, _ = ex.next_service_date({"service_type": "Oil & filter change"}, heavy, date(2026, 1, 1))
    assert (d - date(2026, 1, 1)).days == round(3 * 30.44)
    d2, rule = ex.next_service_date({"service_type": "Unknown thing"}, None, date(2026, 1, 1))
    assert "15,000 km" in rule and d2 > date(2026, 1, 1)


def test_send_service_done_never_raises_and_handles_no_customer():
    out = ex.send_service_done({"id": 1, "phone": "9876543210", "service_type": "x"}, [], lambda **k: (True, ""), lambda *a: None, lambda c: [])
    assert out["notified"] is False and out["whatsapp"].startswith("https://wa.me/919876543210")
    bad = ex.send_service_done({"id": 1, "phone": "9876543210"}, [{"id": 1, "phone": "9876543210", "customer_name": "A"}],
                               lambda **k: (_ for _ in ()).throw(RuntimeError("smtp down")),
                               lambda *a: (_ for _ in ()).throw(RuntimeError("db")), lambda c: ["a@b.c"])
    assert bad["notified"] is False and bad["emails"][0]["sent"] is False and "problem" in bad


def test_marking_serviced_notifies_once(admin_token, user_token, no_real_messages):
    c = new_customer(user_token, phone="9000007001", vehicle_model="X5")
    bid = _booking("9000007001")
    url = f"/bookings/{bid}/status"
    r = client.put(url, headers=H(admin_token), json={"status": "Serviced", "labour_charge": 800, "parts_charge": 1200})
    assert r.status_code == 200
    n = r.json()["customer_notice"]
    assert n["notified"] is True and "ready for pickup" in n["text"] and "Rs 2,360.00" in n["text"] and n["whatsapp"].startswith("https://wa.me/")
    notes = client.get(f"/notifications/{c['id']}", headers=H(user_token)).json()
    assert any("ready for pickup" in x["message"] for x in notes)
    again = client.put(url, headers=H(admin_token), json={"status": "Serviced", "labour_charge": 800, "parts_charge": 1200, "discount": 100})   # bill edit: no second message
    assert again.status_code == 200 and "customer_notice" not in again.json()
    client.put(url, headers=H(admin_token), json={"status": "Booked"})                               # undo ...
    back = client.put(url, headers=H(admin_token), json={"status": "Serviced"})                      # ... and serviced again: told again
    assert "customer_notice" in back.json()


def test_booking_for_unknown_phone_still_saves(admin_token, no_real_messages):
    bid = _booking("9000007999")
    r = client.put(f"/bookings/{bid}/status", headers=H(admin_token), json={"status": "Serviced"})
    assert r.status_code == 200 and r.json()["booking"]["status"] == "Serviced" and r.json()["customer_notice"]["notified"] is False
