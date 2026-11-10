"""AutoIntel AI - dashboard pieces for the extra booking features.

Used by frontend/dashboard.py. Every function here talks to the API, and every one of them fails QUIETLY (an empty
result, or one friendly line) when the API is unreachable, so these extras can never crash a page.

    api_get / api_post / api_bytes   small, safe wrappers around the API
    center_label                     "name . area, city . 3.2 km . * 4.5 (12)"
    sorted_by_distance               centres ordered by distance from a city, with distance_km added
    slot_status                      places left per time slot at a centre on a day
    cost_estimate_box                "Estimated cost" under the service picker
    reminders_panel                  coming-up / overdue bookings (admin: with a "send reminders" button)
    suggestions_panel                vehicles that should be serviced soon
    history_tab                      one vehicle's service history
    export_panel                     admin: bookings as a CSV download
    import_panel                     admin: add many service centres from a CSV file
"""
from __future__ import annotations

import os
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")


# ==========================================================
# API helpers (never raise)
# ==========================================================
def _headers() -> Dict[str, str]:
    token = st.session_state.get("auth_token") or (st.session_state.get("current_user") or {}).get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def api_get(path: str, params: Optional[Dict[str, Any]] = None, timeout: int = 5) -> Tuple[bool, Any]:
    """(ok, json or error text)."""
    try:
        res = requests.get(f"{API_URL}{path}", params=params, headers=_headers(), timeout=timeout)
    except requests.RequestException:
        return False, "The server could not be reached."
    if res.status_code == 200:
        try:
            return True, res.json()
        except ValueError:
            return False, "The server sent an unreadable answer."
    return False, _detail(res)


def api_post(path: str, payload: Dict[str, Any], timeout: int = 15) -> Tuple[bool, Any]:
    try:
        res = requests.post(f"{API_URL}{path}", json=payload, headers=_headers(), timeout=timeout)
    except requests.RequestException:
        return False, "The server could not be reached."
    if res.status_code == 200:
        try:
            return True, res.json()
        except ValueError:
            return False, "The server sent an unreadable answer."
    return False, _detail(res)


def api_bytes(path: str, params: Optional[Dict[str, Any]] = None, timeout: int = 20) -> Tuple[bool, Any]:
    try:
        res = requests.get(f"{API_URL}{path}", params=params, headers=_headers(), timeout=timeout)
    except requests.RequestException:
        return False, "The server could not be reached."
    return (True, res.content) if res.status_code == 200 else (False, _detail(res))


def _detail(res: "requests.Response") -> str:
    try:
        d = res.json().get("detail")
        if isinstance(d, str):
            return d
        if isinstance(d, list) and d:
            return str(d[0].get("msg", "Please check the details."))
    except Exception:
        pass
    return {401: "Please log in again.", 403: "You do not have access to this.", 404: "Not found."}.get(
        res.status_code, f"The server answered HTTP {res.status_code}.")


def inr(value: Any) -> str:
    try:
        return "₹{:,.0f}".format(float(value))
    except (TypeError, ValueError):
        return "-"


# ==========================================================
# Centre choice: distance, rating, slots
# ==========================================================
def center_label(c: Dict[str, Any]) -> str:
    text = f"{c['name']} · {c.get('area') or c.get('city')}, {c.get('city')}"
    if c.get("distance_km") is not None:
        text += f" · {c['distance_km']:g} km"
    if c.get("rating"):
        text += f" · ★ {c['rating']:g} ({c.get('rating_count', 0)})"
    return text


def sorted_by_distance(centers: List[Dict[str, Any]], city: str) -> List[Dict[str, Any]]:
    """Centres nearest-first from the middle of `city`, each with `distance_km`. Unchanged list if the city has no map point."""
    if not city or not centers:
        return list(centers)
    ok, data = api_get("/service-centers/nearest", {"city": city, "limit": 50})
    if not ok:
        return list(centers)
    dist = {c["id"]: c["distance_km"] for c in data.get("centers", [])}
    out = [dict(c, distance_km=dist.get(c["id"])) for c in centers]
    out.sort(key=lambda c: (c["distance_km"] is None, c["distance_km"] if c["distance_km"] is not None else 0, str(c.get("name", ""))))
    return out


def slot_status(center_id: Any, day: date) -> Dict[str, Dict[str, int]]:
    """{"10:00 AM": {"left": 2, "capacity": 3}, ...}; empty when unknown (then nothing is blocked client-side)."""
    if center_id is None:
        return {}
    ok, data = api_get(f"/service-centers/{center_id}/slots", {"date": day.isoformat()}, timeout=4)
    if not ok:
        return {}
    return {s["time"]: {"left": int(s["left"]), "capacity": int(s["capacity"])} for s in data.get("slots", [])}


def slots_caption(status: Dict[str, Dict[str, int]], day: date) -> None:
    if not status:
        return
    parts = [f"{t} ({'full' if v['left'] == 0 else str(v['left']) + ' left'})" for t, v in status.items()]
    st.caption(f"Places at this centre on {day.strftime('%d %b %Y')}: " + " · ".join(parts))


# ==========================================================
# Cost estimate
# ==========================================================
def cost_estimate_box(service: str, risk_level: Any) -> None:
    if not service:
        return
    ok, est = api_post("/booking/estimate", {"service_type": service, "risk_level": str(risk_level or "Low")}, timeout=5)
    if not ok:
        try:  # API down: the same calculation locally
            from backend.service_extras import estimate_cost
            est, ok = estimate_cost(service, str(risk_level or "Low")), True
        except Exception:
            return
    lo, hi = est["total_low"], est["total_high"]
    rng = inr(lo) if lo == hi else f"{inr(lo)} – {inr(hi)}"
    st.info(f"**Estimated cost: {rng}** (labour {inr(est['labour'])} + typical parts {inr(est['parts'])}, "
            f"plus {est['gst_percent']:g}% GST). {est['note']}", icon="\U0001f4b0")


# ==========================================================
# Reminders
# ==========================================================
def _when(b: Dict[str, Any]) -> str:
    try:
        d = datetime.strptime(str(b.get("booking_date", ""))[:10], "%Y-%m-%d").date()
        return f"{d.strftime('%a, %d %b')} at {b.get('booking_time', '')}"
    except ValueError:
        return str(b.get("booking_date", ""))


def reminders_panel(is_admin: bool) -> None:
    ok, data = api_get("/reminders", {"days": 2})
    if not ok or not isinstance(data, dict):
        return
    due, overdue = data.get("due", []), data.get("overdue", [])
    if not due and not overdue:
        if is_admin:
            st.caption("⏰ No bookings are due in the next 2 days.")
        return
    if is_admin:
        with st.expander(f"⏰ Reminders · {len(due)} coming up, {len(overdue)} overdue", expanded=bool(due)):
            for b in due:
                label = "today" if b["days_until"] == 0 else "tomorrow" if b["days_until"] == 1 else f"in {b['days_until']} days"
                st.markdown(f"- **#{b['id']} {b.get('customer_name', '')}** · {b.get('vehicle_model', '')} · "
                            f"{b.get('service_type', '')} · {_when(b)} ({label})"
                            + (" · _reminder sent_" if b.get("reminder_sent") else ""))
            for b in overdue:
                st.markdown(f"- ⚠️ **#{b['id']} {b.get('customer_name', '')}** · {b.get('vehicle_model', '')} · "
                            f"{_when(b)} · {-b['days_until']} day(s) overdue")
            ok_w, wa = api_get("/reminders/whatsapp", {"days": 2})
            links = [x for x in (wa.get("items", []) if ok_w and isinstance(wa, dict) else []) if x.get("link")]
            if links:
                st.caption("Free alternative to SMS: each button opens WhatsApp with the reminder already typed - just press send.")
                for x in links[:10]:
                    st.link_button(f"WhatsApp {x['customer'] or x['phone']} (#{x['booking_id']})", x["link"], icon=":material/chat:")
            if st.button("Send reminders now (today & tomorrow)", key="send_reminders_btn", icon=":material/notifications_active:"):
                ok2, out = api_post("/reminders/send", {})
                if ok2:
                    st.success(f"Reminded {out['reminded']} booking(s); {out['emails_sent']} e-mail(s) delivered. "
                               "In-app notifications were saved for the customers. A booking is reminded only once.")
                    if out["reminded"] and not out["emails_sent"]:
                        st.caption("No e-mail was delivered - check the e-mail settings in .env (the in-app notice was still saved).")
                else:
                    st.error(f"Could not send reminders: {out}")
        return
    for b in due:
        label = "today" if b["days_until"] == 0 else "tomorrow" if b["days_until"] == 1 else f"in {b['days_until']} days"
        st.info(f"**Your service is {label}:** {b.get('service_type', '')} for {b.get('vehicle_model', '')} · {_when(b)}"
                + (f" · {b['center_name']}" if b.get("center_name") else ""), icon="⏰")
    for b in overdue:
        st.warning(f"A booking for {b.get('vehicle_model', '')} on {_when(b)} was not serviced yet. "
                   "Please contact the service centre or book a new time.", icon="⚠️")


# ==========================================================
# "Book a service now" suggestions
# ==========================================================
def suggestions_panel(is_admin: bool = False) -> None:
    ok, rows = api_get("/service-suggestions")
    if not ok or not rows:
        return
    urgent = sum(1 for r in rows if r.get("urgency") == "Urgent")
    with st.expander(f"\U0001f52e Vehicles that should be serviced soon · {len(rows)}"
                     + (f" ({urgent} urgent)" if urgent else ""), expanded=bool(urgent) and not is_admin):
        shown = 10 if is_admin else 20
        st.caption("From the sensor readings and the AI risk level. Vehicles that already have an open booking are not listed.")
        for r in rows[:shown]:
            icon = "\U0001f534" if r.get("urgency") == "Urgent" else "\U0001f7e0"
            a, b = st.columns([5, 1.4], vertical_alignment="center")
            a.markdown(f"{icon} **{r.get('customer_name', '')}** · {r.get('vehicle', '')}  \n"
                       f"{'; '.join(r.get('reasons', []))}  \n"
                       f"_Suggested:_ {', '.join(r.get('suggested_services', []))}")
            if not is_admin and b.button("Book now", key=f"suggest_book_{r.get('customer_id')}", width="stretch"):
                st.session_state["book_customer_id"] = r.get("customer_id")
                st.session_state["_booking_flash"] = (
                    "Vehicle selected - open the **Book a service** tab and pick the date and centre.")
                st.rerun()
        if len(rows) > shown:
            st.caption(f"Showing the {shown} most urgent of {len(rows)}.")


# ==========================================================
# Vehicle history
# ==========================================================
def history_tab(vehicles: List[Dict[str, Any]]) -> None:
    if not vehicles:
        st.info("No vehicle is linked to this account yet.")
        return
    options = {f"{v.get('customer_name')} · {v.get('vehicle_model')}": v for v in vehicles}
    label = next(iter(options)) if len(options) == 1 else st.selectbox("Vehicle", list(options.keys()), key="history_vehicle")
    if len(options) == 1:
        st.caption(f"Vehicle: **{label}**")
    v = options[label]
    ok, h = api_get(f"/customers/{v['id']}/history")
    if not ok:
        st.info(f"The history could not be loaded: {h}")
        return
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Visits", h["visits"])
    k2.metric("Serviced", h["serviced"])
    k3.metric("Total spent", inr(h["total_spent"]))
    k4.metric("Last service", str(h["last_service_date"] or "-"))
    if not h["bookings"]:
        st.info("No service has been booked for this vehicle yet.")
    else:
        st.markdown("##### Timeline")
        for b in h["bookings"][:30]:
            done = str(b.get("status", "")).lower() == "serviced"
            amount = f" · **{inr(b['total'])}**" if b.get("total") else ""
            where = f" · {b['center_name']}" if b.get("center_name") else ""
            mark = "✅" if done else "🕓"
            state = "Serviced" if done else "Pending"
            st.markdown(f"{mark} **{b.get('booking_date', '')}** · {b.get('service_type', '')}{where} · {state}{amount}")
    rul_box(v["id"])
    forecast_box(v["id"])
    whatif_box(v)
    readings = h.get("readings") or []
    if len(readings) >= 2:
        st.markdown("##### Condition over time")
        df = pd.DataFrame(readings)
        df["at"] = pd.to_datetime(df["at"], errors="coerce")
        cols = [c for c in ("battery_health", "brake_wear", "engine_temperature", "tire_pressure") if df[c].notna().any()]
        if cols:
            st.line_chart(df.set_index("at")[cols])
    elif readings:
        st.caption("Only one sensor reading so far - the chart appears after the second one.")
    fb = [f for f in (h.get("feedback") or []) if f.get("kind") == "service"]
    if fb:
        st.markdown("##### Your service ratings")
        for f in fb[:10]:
            stars = "★" * int(f["rating"]) + "☆" * (5 - int(f["rating"]))
            st.markdown(f"{stars} · booking #{f.get('booking_id')} · {f.get('comment') or ''}")


# ==========================================================
# Admin: export and import
# ==========================================================
def export_panel(center_names: Dict[str, int]) -> None:
    with st.expander("⬇️ Export bookings (CSV for Excel)"):
        c1, c2, c3, c4 = st.columns(4)
        centre = c1.selectbox("Service centre", ["All centres"] + sorted(center_names), key="exp_centre")
        status = c2.selectbox("Status", ["All", "Booked", "Serviced"], key="exp_status")
        d_from = c3.date_input("From", value=None, key="exp_from")
        d_to = c4.date_input("To", value=None, key="exp_to")
        params: Dict[str, Any] = {}
        if centre != "All centres":
            params["center_id"] = center_names[centre]
        if status != "All":
            params["status"] = status.lower()
        if d_from:
            params["date_from"] = d_from.isoformat()
        if d_to:
            params["date_to"] = d_to.isoformat()
        ok, data = api_bytes("/bookings/export.csv", params)
        if ok:
            rows = max(0, data.decode("utf-8-sig").count("\r\n") - 1)
            st.download_button(f"Download bookings.csv ({rows} rows)", data=data, file_name="bookings.csv", mime="text/csv",
                               icon=":material/download:", key="exp_download")
        else:
            st.error(f"The export is not available: {data}")


def import_panel() -> None:
    with st.expander("⬆️ Import many service centres from a CSV file"):
        ok, tpl = api_get("/service-centers/import-template")
        if ok:
            st.download_button("Download the CSV template", data=tpl["csv"], file_name="service_centres_template.csv",
                               mime="text/csv", key="imp_template", icon=":material/download:")
        st.caption("Columns: name, city (required); area, address, phone, brands, latitude, longitude, capacity (optional). "
                   "A centre that already exists (same name in the same city) is skipped.")
        up = st.file_uploader("CSV file", type=["csv"], key="imp_file")
        if up is not None and st.button("Import", key="imp_go", type="primary"):
            try:
                text = up.getvalue().decode("utf-8-sig")
            except UnicodeDecodeError:
                st.error("The file must be saved as UTF-8 text (in Excel: 'CSV UTF-8').")
                return
            ok2, out = api_post("/service-centers/import", {"csv": text}, timeout=60)
            if not ok2:
                st.error(f"Import failed: {out}")
                return
            st.success(f"Added {out['added']} centre(s); skipped {out['skipped']} that already existed.")
            for e in out["errors"][:20]:
                st.warning(e)
            st.session_state["_centers_v"] = st.session_state.get("_centers_v", 0) + 1


# ==========================================================
# Calendar download, remaining-life estimate, centre managers
# ==========================================================
def calendar_panel() -> None:
    """A download button with the user's upcoming bookings as a .ics file (Google / Apple / Outlook calendar)."""
    ok, data = api_bytes("/bookings/calendar.ics")
    if not ok:
        return
    events = data.decode("utf-8", "replace").count("BEGIN:VEVENT")
    with st.expander(f"📆 Add my upcoming bookings to a calendar ({events})"):
        if events == 0:
            st.caption("You have no upcoming bookings to add.")
            return
        st.download_button("Download calendar file (.ics)", data=data, file_name="autointel-bookings.ics",
                           mime="text/calendar", icon=":material/event:", key="cal_download")
        st.caption("Open the downloaded file, or import it in Google Calendar (Settings > Import), Apple Calendar or Outlook. "
                   "Each booking gets a reminder one day before.")


def _range_text(m: Dict[str, Any]) -> str:
    """'earliest - latest' days from the fit's 90% range ('-' when there is no range)."""
    lo, hi = m.get("days_left_earliest"), m.get("days_left_latest")
    if m.get("days_left") is None or lo is None:
        return "-"
    if m["days_left"] == 0:
        return "now"
    return f"{lo:g} - {hi:g}" if hi is not None else f"{lo:g} or more"


def rul_box(customer_id: Any) -> None:
    ok, data = api_get(f"/customers/{customer_id}/rul")
    if not ok:
        return
    st.markdown("##### ⏳ Estimated time left before a part needs attention")
    if data.get("note") and not data.get("metrics"):
        st.caption(data["note"])
        return
    names = {"battery_health": "Battery", "brake_wear": "Brakes", "engine_temperature": "Engine temperature",
             "tire_pressure": "Tyre pressure"}
    rows = []
    for key, m in data.get("metrics", {}).items():
        left = m["days_left"]
        rows.append({"Part": names.get(key, key), "Now (fitted)": m["current"], "Limit": m["limit"],
                     "Change per day": m["change_per_day"],
                     "Days left": "-" if left is None else ("now" if left == 0 else f"{left:g}"),
                     "Range (days)": _range_text(m), "Trend": m["state"].capitalize()})
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    soon = data.get("soonest")
    if soon:
        st.warning(f"At the current pace, **{names.get(soon['metric'], soon['metric'])}** reaches its limit in about "
                   f"**{soon['days_left']:g} days**.", icon="⏳")
    st.caption(data.get("method", ""))


def forecast_box(customer_id: Any) -> None:
    ok, f = api_get(f"/customers/{customer_id}/cost-forecast", {"months": 12})
    if not ok or not isinstance(f, dict):
        return
    st.markdown("##### 💰 Maintenance plan and cost for the next 12 months")
    c1, c2, c3 = st.columns(3)
    c1.metric("Estimated total", inr(f["total"]))
    c2.metric("Per month (average)", inr(f["monthly_average"]))
    c3.metric("Driving (estimated)", f"{f['km_per_month']} km/month")
    for u in f.get("urgent", []):
        st.warning(f"{u['service']} is planned for month 1: {u['reason']}.", icon="⚠️")
    if f.get("plan"):
        st.dataframe(pd.DataFrame([{"Month": r["label"], "Services": ", ".join(r["services"]), "Estimated cost": inr(r["cost"])}
                                   for r in f["plan"]]), hide_index=True, width="stretch")
    st.caption(f.get("note", ""))


def whatif_box(v: Dict[str, Any]) -> None:
    """Explainable AI: which readings drive this vehicle's risk, and a what-if simulator with sliders."""
    keys = ("company", "vehicle_model", "vehicle_age", "mileage", "battery_health", "engine_temperature",
            "tire_pressure", "brake_wear", "fuel_efficiency", "service_history")
    base = {k: v.get(k) for k in keys}
    base["company"], base["vehicle_model"] = str(base["company"] or ""), str(base["vehicle_model"] or "")
    base["service_history"] = str(base["service_history"] or "")
    with st.expander("🔬 Why this risk? · What-if simulator"):
        vid = v.get("id")

        def num(name: str, default: float) -> float:
            try:
                return float(base.get(name))
            except (TypeError, ValueError):
                return default

        st.caption("Move the sliders to see how the AI's answer would change if the vehicle's condition changed. "
                   "Nothing is saved.")
        c1, c2 = st.columns(2)
        battery = c1.slider("Battery health (%)", 0, 100, int(min(100, max(0, num("battery_health", 80)))), key=f"wi_bat_{vid}")
        brake = c1.slider("Brake wear (%)", 0, 100, int(min(100, max(0, num("brake_wear", 20)))), key=f"wi_brk_{vid}")
        engine = c2.slider("Engine temperature (°C)", 60, 140, int(min(140, max(60, num("engine_temperature", 90)))), key=f"wi_eng_{vid}")
        tyre = c2.slider("Tyre pressure (PSI)", 15, 45, int(min(45, max(15, num("tire_pressure", 32)))), key=f"wi_tyr_{vid}")
        mileage = c1.slider("Mileage (km)", 0, 300000, int(min(300000, max(0, num("mileage", 20000)))), step=1000, key=f"wi_mil_{vid}")
        age = c2.slider("Vehicle age (years)", 0, 20, int(min(20, max(0, num("vehicle_age", 3)))), key=f"wi_age_{vid}")
        body = dict(base, battery_health=battery, brake_wear=brake, engine_temperature=engine, tire_pressure=tyre,
                    mileage=mileage, vehicle_age=age, fuel_efficiency=num("fuel_efficiency", 12))
        ok, now = api_post("/predict/explain", body)
        was_key = f"wi_was_{vid}"
        if was_key not in st.session_state:      # the vehicle's real answer: asked once, not at every slider move
            st.session_state[was_key] = api_post(
                "/predict/explain", dict(base, fuel_efficiency=num("fuel_efficiency", 12), vehicle_age=int(num("vehicle_age", 3))))
        ok0, was = st.session_state[was_key]
        if not ok or not isinstance(now, dict):
            st.info(f"The simulator could not run: {now}")
            return
        icon = {"Low": "🟢", "Medium": "🟠", "High": "🔴"}.get(now.get("risk_level"), "⚪")
        m1, m2, m3 = st.columns(3)
        m1.metric("Risk with these values", f"{icon} {now.get('risk_level', '-')}",
                  delta=None if not ok0 or was.get("risk_level") == now.get("risk_level") else f"was {was.get('risk_level')}",
                  delta_color="off")
        m2.metric("Risk score", f"{now.get('risk_score', 0) * 100:.0f} / 100")
        m3.metric("Likely issue", now.get("predicted_issue", "-"))
        st.write(f"**Recommended action:** {now.get('recommended_action', '-')}")
        rows = [{"Reading": e["label"], "Share of the risk (%)": e["share"]} for e in now.get("effects", []) if e["share"] > 0]
        if rows:
            st.markdown("**What pushes the risk up**")
            st.bar_chart(pd.DataFrame(rows).set_index("Reading"), horizontal=True, height=40 + 38 * len(rows))
        else:
            st.success("No reading is pushing the risk up - this vehicle looks healthy.")
        st.caption(now.get("method", ""))


def managers_panel(centers: List[Dict[str, Any]]) -> None:
    """Admin: create a login for the person who runs a service centre, and list the existing ones."""
    with st.expander("👤 Centre manager logins"):
        ok, managers = api_get("/service-centers/managers")
        if ok and managers:
            st.dataframe(pd.DataFrame([{"Username": m["username"], "Name": m["full_name"], "Centre": m["center_name"]} for m in managers]),
                         hide_index=True, width="stretch")
        elif ok:
            st.caption("No centre manager has been created yet.")
        if not centers:
            return
        st.markdown("**Create a manager login**")
        labels = {f"{c['name']} · {c['city']}": c for c in centers}
        pick = st.selectbox("Service centre", list(labels.keys()), key="mgr_centre")
        a, b = st.columns(2)
        username = a.text_input("Username", key="mgr_user")
        email = b.text_input("E-mail", key="mgr_email")
        c1, c2 = st.columns(2)
        name = c1.text_input("Full name (optional)", key="mgr_name")
        password = c2.text_input("Password (min 8 characters)", type="password", key="mgr_pass")
        if st.button("Create manager login", key="mgr_create", type="primary"):
            if not username.strip() or not email.strip() or not password:
                st.error("Please fill in the username, e-mail and password.")
            else:
                ok2, out = api_post(f"/service-centers/{labels[pick]['id']}/manager",
                                    {"username": username.strip(), "email": email.strip(), "password": password, "full_name": name.strip()})
                if ok2:
                    st.success(f"Created. {username.strip()} can now sign in and will see only the bookings of {labels[pick]['name']}.")
                else:
                    st.error(f"Could not create it: {out}")


# ---------------------------------------------------------------- model health (admin) ----
_DRIFT_ICON = {"stable": "🟢 stable", "watch": "🟡 watch", "drift": "🔴 drift", "unknown": "⚪ unknown"}


def mlops_panel() -> None:
    """Admin only: has the data changed since the model was trained, which model is best, and a re-training preview."""
    with st.expander("🧠 Model health: drift, comparison and re-training", expanded=False):
        ok, d = api_get("/model/drift", timeout=20)
        if not ok or not isinstance(d, dict):
            st.caption("Model health is not available right now.")
            return
        st.markdown(f"**Data drift:** {_DRIFT_ICON.get(d.get('status'), d.get('status'))}")
        st.caption(d.get("note") or d.get("advice") or "")
        if d.get("features"):
            st.caption(f"Training data ({d.get('reference_rows')} rows) vs vehicles now in the system ({d.get('current_rows')} rows). "
                       "PSI below 0.10 is stable, 0.10-0.25 worth watching, above 0.25 has drifted.")
            st.dataframe(pd.DataFrame([{"Reading": f["feature"], "PSI": f["psi"], "Status": _DRIFT_ICON.get(f["status"], f["status"]),
                                        "Training mean": f.get("reference_mean"), "Now mean": f.get("current_mean")}
                                       for f in d["features"]]), hide_index=True, width="stretch")
        mix = d.get("risk_mix")
        if mix:
            pct = lambda m: ", ".join(f"{k} {v:.0%}" for k, v in m.items())  # noqa: E731
            st.caption(f"Risk-level mix: PSI {mix['psi']} ({mix['status']}). Training: {pct(mix['reference'])} → now: {pct(mix['current'])}.")
        if d.get("retrain_recommended"):
            st.warning("Re-training is recommended.")
        if st.button("Preview re-training (changes nothing)", key="mlops_preview", icon=":material/model_training:"):
            ok2, rep = api_post("/model/retrain", {}, timeout=180)
            if ok2 and isinstance(rep, dict):
                cand, cur = rep.get("candidate") or {}, rep.get("current_accuracy")
                st.info(f"{rep.get('status')}. New model accuracy {cand.get('accuracy', '-')} vs current {cur if cur is not None else '-'} "
                        f"on {rep.get('rows')} rows. Nothing was applied.")
            else:
                st.error(f"Could not preview re-training: {rep}")
        ok3, c = api_get("/model/comparison")
        st.markdown("**Model comparison**")
        if ok3 and isinstance(c, dict) and c.get("available"):
            st.caption(f"{c.get('folds')}-fold cross-validation on {c.get('rows')} rows - best: {c.get('best')}.")
            cmp_df = pd.DataFrame(c["table"])[["model", "accuracy", "precision_macro", "recall_macro", "f1_macro"]]
            cmp_df.columns = ["Model", "Accuracy", "Precision", "Recall", "F1 (macro)"]
            st.dataframe(cmp_df.round(3).astype(object).where(cmp_df.notna(), "-"), hide_index=True, width="stretch")
        else:
            st.caption((c or {}).get("note", "Not run yet.") if isinstance(c, dict) else "Not run yet.")
