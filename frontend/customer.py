import streamlit as st
from typing import Any, Dict, List, Optional
import requests
import os

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

# Import backend customer operations
try:
    from backend.customer import (
        add_customer as backend_add_customer,
        get_customers as backend_get_customers,
        get_customer as backend_get_customer,
        update_customer as backend_update_customer,
        delete_customer as backend_delete_customer,
    )
except ImportError:
    backend_add_customer = None
    backend_get_customers = None
    backend_get_customer = None
    backend_update_customer = None
    backend_delete_customer = None

try:
    from backend.prediction import predict_vehicle_risk as backend_predict_vehicle_risk
except ImportError:
    backend_predict_vehicle_risk = None

try:
    from backend.utils import validate_email, validate_phone
except ImportError:
    def validate_email(email: str) -> bool:  # type: ignore[misc]
        return "@" in email and "." in email

    def validate_phone(phone: str) -> bool:  # type: ignore[misc]
        return True  # phone is optional in this form; don't block submission


def _auth_headers() -> Dict[str, str]:
    """Bearer token from the login, when this login produced one."""
    token = st.session_state.get("auth_token") or (st.session_state.get("current_user") or {}).get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _is_admin() -> bool:
    """Only administrators may delete customers (the API enforces this too)."""
    if os.getenv("AUTOINTEL_REQUIRE_LOGIN", "1") == "0":  # demo mode: sign-in switched off
        return True
    user = st.session_state.get("current_user") or {}
    return str(user.get("role", "")).strip().lower() == "admin"


def predict_risk(vehicle_data: Dict[str, Any]) -> Dict[str, Any]:
    """Run the real prediction logic instead of a hand-rolled heuristic.

    Tries the shared backend.prediction module first (in-process,
    fast, works even if the API server isn't running), then falls
    back to the /predict API endpoint, and only uses a conservative
    default if neither is reachable.
    """
    if backend_predict_vehicle_risk is not None:
        try:
            return backend_predict_vehicle_risk(vehicle_data)
        except Exception:
            pass

    try:
        res = requests.post(f"{API_URL}/predict", json=vehicle_data, timeout=3)
        if res.status_code == 200:
            return res.json()
    except Exception:
        pass

    return {
        "predicted_issue": "Not Predicted",
        "risk_level": "Low",
        "recommended_action": "Regular maintenance recommended.",
        "confidence": 0.0,
        "model_used": "Unavailable",
    }


def get_customers() -> List[Dict[str, Any]]:
    """Fetch customers from backend API or local ORM DB."""
    try:
        res = requests.get(f"{API_URL}/customers", headers=_auth_headers(), timeout=2)
        if res.status_code == 200:
            return res.json()
    except Exception:
        pass

    if backend_get_customers is not None:
        try:
            return backend_get_customers()
        except Exception:
            pass

    return []


def add_customer(data: Dict[str, Any]) -> Dict[str, Any]:
    """Add a new customer to the database."""
    try:
        res = requests.post(f"{API_URL}/customers", json=data, headers=_auth_headers(), timeout=3)
        if res.status_code == 200:
            return res.json().get("customer", data)
        if res.status_code == 422:
            st.error("The server rejected the customer details (check the email / phone format).")
            return data
    except Exception:
        pass

    if backend_add_customer is not None:
        return backend_add_customer(data)

    return data


def update_customer(customer_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Update existing customer record."""
    try:
        res = requests.put(f"{API_URL}/customers/{customer_id}", json=data, headers=_auth_headers(), timeout=3)
        if res.status_code == 200:
            return res.json().get("customer", data)
        if res.status_code == 422:
            st.error("The server rejected the update (check the email / phone format).")
            return None  # don't silently write it through the local database instead
    except Exception:
        pass

    if backend_update_customer is not None:
        return backend_update_customer(customer_id, data)

    return None


def delete_customer(customer_id: int) -> bool:
    """Delete customer record by ID."""
    try:
        res = requests.delete(f"{API_URL}/customers/{customer_id}", headers=_auth_headers(), timeout=3)
        if res.status_code == 200:
            return True
    except Exception:
        pass

    if backend_delete_customer is not None:
        return backend_delete_customer(customer_id)

    return False


# ==========================================================
# Brand badges: a generic circular emblem (car icon on a colored
# gradient) used to visually tell BMW and Mercedes-Benz apart.
# Deliberately NOT a recreation of either company's real trademarked
# logo (BMW's roundel / Mercedes-Benz's tri-star) - this app can't
# reproduce those, in any form (SVG, image, or otherwise).
# ==========================================================
_BRAND_DOT = {"bmw": "🔵", "mercedes-benz": "⚪"}


def _brand_dot(company: str) -> str:
    return _BRAND_DOT.get(str(company or "").strip().lower(), "🚗")


def _brand_badge_kpi(brand_name: str, car_icon: str, ring_color: str, count: int) -> None:
    st.markdown(
        f"""
        <div style="text-align:center;">
            <div style="width:60px;height:60px;border-radius:50%;
                        border:3px solid {ring_color};
                        display:flex;align-items:center;justify-content:center;
                        margin:0 auto 8px auto;background:#FFFFFF;
                        box-shadow:0 2px 6px rgba(0,0,0,0.12);">
                <span style="font-size:24px;">{car_icon}</span>
            </div>
            <div style="font-weight:700;font-size:13.5px;letter-spacing:0.3px;color:#1F2937;">{brand_name}</div>
            <div style="font-size:1.7rem;font-weight:700;margin-top:2px;line-height:1.15;">{count}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    """Coerce to int and clamp into [lo, hi]. st.slider / st.number_input raise
    StreamlitAPIException if the stored value is outside their range, which
    crashed the Edit form for any record with e.g. 150 C or 18 PSI."""
    try:
        v = int(float(value))
    except (TypeError, ValueError):
        v = default
    return max(lo, min(hi, v))


# ==========================================================
# Edit / Delete UI shared by the row buttons (pop-ups) and the
# "Manage Record" tab. Every widget has a key that includes a prefix
# and the record id, because the pop-up form and the tab form can be
# on screen in the same run and Streamlit refuses duplicate widget ids.
# ==========================================================
_COMPANY_OPTIONS = ["BMW", "Mercedes-Benz"]
_HISTORY_OPTIONS = ["Regular Service", "Needs Service", "No History"]
_RISK_LABEL = {"high": "🔴 High", "medium": "🟠 Medium", "low": "🟢 Low"}

_ROW_BUTTON_CSS = """
<style>
.stApp [class*="st-key-cust_edit_"] .stButton > button,
[class*="st-key-dlg_save_"] button {
    background: linear-gradient(135deg, #0EA5E9 0%, #2563EB 100%) !important;
    color: #FFFFFF !important; border: 0 !important;
}
.stApp [class*="st-key-cust_del_"] .stButton > button,
[class*="st-key-dlg_confirm_del_"] button {
    background: linear-gradient(135deg, #DC2626 0%, #EF4444 100%) !important;
    color: #FFFFFF !important; border: 0 !important;
}
/* pop-ups are drawn outside .stApp, so give them the same font */
[data-testid="stDialog"] :is(button, input, select, textarea, div, span, p, h1, h2, h3, h4, label):not([data-testid="stIconMaterial"]) {
    font-family: "Bookman Old Style", "Bookman", "URW Bookman L", "Georgia", serif !important;
}
</style>
"""


def _flash(message: str, icon: str = ":material/check_circle:") -> None:
    """Remember a message to show after the next page reload (a toast shown
    right before st.rerun() can be lost, so it is shown after the rerun)."""
    st.session_state["_cust_flash"] = (message, icon)


def _show_flash() -> None:
    flash = st.session_state.pop("_cust_flash", None)
    if flash:
        st.toast(flash[0], icon=flash[1])


def _edit_customer_form(sel_cust: Dict[str, Any], key_prefix: str) -> None:
    """The Edit Customer form, pre-filled. Saves through update_customer()
    and reloads the page on success."""
    sel_id = sel_cust.get("id")
    k = f"{key_prefix}_{sel_id}"

    with st.form(f"edit_customer_form_{k}"):
        st.caption(
            "Changing the email here links this vehicle to whichever "
            "customer account is registered with that email - that "
            "account will see this vehicle the next time they log in."
        )
        e_name = st.text_input("Customer Name", value=sel_cust.get("customer_name", ""), key=f"e_name_{k}")
        e_email = st.text_input(
            "Email (controls which account sees this vehicle)",
            value=sel_cust.get("email", ""), key=f"e_email_{k}",
        )
        e_phone = st.text_input("Phone Number", value=sel_cust.get("phone", ""), key=f"e_phone_{k}")
        e_city = st.text_input("City", value=sel_cust.get("city", ""), key=f"e_city_{k}")

        current_company = sel_cust.get("company", "BMW")
        e_company = st.selectbox(
            "Company", _COMPANY_OPTIONS, key=f"e_company_{k}",
            index=_COMPANY_OPTIONS.index(current_company) if current_company in _COMPANY_OPTIONS else 0,
        )
        e_model = st.text_input("Vehicle Model", value=sel_cust.get("vehicle_model", ""), key=f"e_model_{k}")
        e_age = st.number_input(
            "Vehicle Age (Years)", min_value=0, max_value=30, key=f"e_age_{k}",
            value=_clamp_int(sel_cust.get("vehicle_age"), 0, 30, 0),
        )
        e_mileage = st.number_input(
            "Mileage (km)", min_value=0, key=f"e_mileage_{k}",
            value=_clamp_int(sel_cust.get("mileage"), 0, 10**9, 0),
        )
        e_battery = st.slider("Battery Health (%)", 0, 100, _clamp_int(sel_cust.get("battery_health"), 0, 100, 85), key=f"e_battery_{k}")
        e_temp = st.slider("Engine Temperature (°C)", 40, 140, _clamp_int(sel_cust.get("engine_temperature"), 40, 140, 90), key=f"e_temp_{k}")
        e_pressure = st.slider("Tire Pressure (PSI)", 20, 50, _clamp_int(sel_cust.get("tire_pressure"), 20, 50, 32), key=f"e_pressure_{k}")
        e_brake = st.slider("Brake Wear (%)", 0, 100, _clamp_int(sel_cust.get("brake_wear"), 0, 100, 20), key=f"e_brake_{k}")

        current_history = sel_cust.get("service_history", "Regular Service")
        e_history = st.selectbox(
            "Service History", _HISTORY_OPTIONS, key=f"e_history_{k}",
            index=_HISTORY_OPTIONS.index(current_history) if current_history in _HISTORY_OPTIONS else 0,
        )
        e_recompute = st.checkbox(
            "Recompute AI risk prediction from the values above",
            value=False, key=f"e_recompute_{k}",
            help="Leave unchecked to keep the existing predicted issue/risk/action as-is.",
        )
        save_edit = st.form_submit_button(":material/save: Save Changes", width="stretch")

    if not save_edit:
        return

    if not e_name or not e_email:
        st.error("Customer Name and Email are required.")
    elif not validate_email(e_email):
        st.error("Please enter a valid email address.")
    elif e_phone and not validate_phone(e_phone):
        st.error("Phone number must be 10 digits (or left blank).")
    else:
        update_data: Dict[str, Any] = {
            "customer_name": e_name, "email": e_email, "phone": e_phone, "city": e_city,
            "company": e_company, "vehicle_model": e_model, "vehicle_age": e_age,
            "mileage": e_mileage, "battery_health": e_battery, "engine_temperature": e_temp,
            "tire_pressure": e_pressure, "brake_wear": e_brake, "service_history": e_history,
        }
        if e_recompute:
            prediction = predict_risk({
                "company": e_company, "vehicle_model": e_model, "vehicle_age": e_age,
                "mileage": e_mileage, "battery_health": e_battery, "engine_temperature": e_temp,
                "tire_pressure": e_pressure, "brake_wear": e_brake,
                "fuel_efficiency": sel_cust.get("fuel_efficiency", 14.0), "service_history": e_history,
            })
            update_data["risk_level"] = prediction.get("risk_level", sel_cust.get("risk_level", "Low"))
            update_data["predicted_issue"] = prediction.get("predicted_issue", sel_cust.get("predicted_issue", "Not Predicted"))
            update_data["recommended_action"] = prediction.get(
                "recommended_action", sel_cust.get("recommended_action", "Regular maintenance recommended.")
            )

        if update_customer(sel_id, update_data) is not None:
            _flash(f"{e_name}'s record was updated.")
            st.rerun()
        else:
            st.error("Failed to update the customer record.")


@st.dialog("Edit customer", width="large")
def _edit_customer_dialog(cust: Dict[str, Any]) -> None:
    st.markdown(f"**{cust.get('customer_name', '')}** · {cust.get('company', '')} {cust.get('vehicle_model', '')} · record #{cust.get('id')}")
    _edit_customer_form(cust, "dlg")


@st.dialog("Delete customer")
def _delete_customer_dialog(cust: Dict[str, Any]) -> None:
    cid = cust.get("id")
    name = cust.get("customer_name", "this customer")
    st.markdown(
        f"Permanently delete **{name}** - {cust.get('company', '')} {cust.get('vehicle_model', '')} "
        f"(record #{cid})?"
    )
    st.caption("This removes the customer's record and their notifications. It cannot be undone.")
    left, right = st.columns(2)
    with left:
        if st.button("Yes, delete", key=f"dlg_confirm_del_{cid}", icon=":material/delete:", width="stretch"):
            if delete_customer(cid):
                _flash(f"{name}'s record was deleted.", ":material/delete:")
                st.rerun()
            else:
                st.error("Could not delete the record. Only administrators can delete customers.")
    with right:
        if st.button("Cancel", key=f"dlg_cancel_del_{cid}", width="stretch"):
            st.rerun()


def _set_page(page: int) -> None:
    st.session_state["cust_page"] = page


def _customer_rows(filtered: List[Dict[str, Any]], search_query: str) -> None:
    """The Customer List: one row per customer with Edit / Delete buttons,
    paged so 500 customers don't mean 1000 buttons on one screen."""
    can_delete = _is_admin()
    total = len(filtered)

    page_size = st.selectbox("Rows per page", [10, 25, 50], index=0, key="cust_page_size")
    pages = max(1, (total + page_size - 1) // page_size)

    # back to page 1 whenever the search text or page size changes
    signature = (search_query.strip().lower(), page_size)
    if st.session_state.get("cust_list_sig") != signature:
        st.session_state["cust_list_sig"] = signature
        st.session_state["cust_page"] = 1
    page = min(max(int(st.session_state.get("cust_page", 1)), 1), pages)
    st.session_state["cust_page"] = page

    start = (page - 1) * page_size
    chunk = filtered[start:start + page_size]

    widths = [0.7, 2.2, 3.0, 2.3, 1.3, 1.2, 1.3]
    head = st.columns(widths)
    for col, label in zip(head, ["ID", "Customer", "Email", "Vehicle", "Risk", "", ""]):
        col.markdown(f"**{label}**" if label else "")

    for c in chunk:
        cid = c.get("id")
        cols = st.columns(widths, vertical_alignment="center")
        cols[0].write(cid)
        cols[1].markdown(f"**{c.get('customer_name', '')}**  \n{c.get('city', '') or ''}")
        cols[2].write(c.get("email", ""))
        cols[3].write(f"{_brand_dot(c.get('company'))} {c.get('vehicle_model', '')}")
        cols[4].write(_RISK_LABEL.get(str(c.get("risk_level", "")).strip().lower(), str(c.get("risk_level", ""))))
        if cols[5].button("Edit", key=f"cust_edit_{cid}", icon=":material/edit:", width="stretch"):
            _edit_customer_dialog(c)
        if can_delete and cols[6].button("Delete", key=f"cust_del_{cid}", icon=":material/delete:", width="stretch"):
            _delete_customer_dialog(c)

    prev_col, mid_col, next_col = st.columns([1, 2, 1], vertical_alignment="center")
    prev_col.button("Previous", key="cust_prev", icon=":material/chevron_left:",
                    disabled=page <= 1, on_click=_set_page, args=(page - 1,))
    mid_col.markdown(
        f"<div style='text-align:center;'>Page {page} of {pages} · {total} customer{'s' if total != 1 else ''}</div>",
        unsafe_allow_html=True,
    )
    next_col.button("Next", key="cust_next", icon=":material/chevron_right:",
                    disabled=page >= pages, on_click=_set_page, args=(page + 1,))


def customer_page():
    """Full Streamlit Customer Management UI Page."""
    st.markdown(_ROW_BUTTON_CSS, unsafe_allow_html=True)
    _show_flash()
    st.markdown("## Customer Management")
    st.caption("Manage registered customers, vehicle assignments, and health diagnostics in autointel.db")

    customers = get_customers()

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Total Registered Customers", len(customers))
    with col2:
        high_risk_count = sum(1 for c in customers if str(c.get("risk_level", "")).lower() == "high")
        st.metric("High Risk Vehicles", high_risk_count)
    with col3:
        bmw_count = sum(1 for c in customers if "bmw" in str(c.get("company", "")).lower())
        _brand_badge_kpi("BMW", "🚙", "#1C69D4", bmw_count)
    with col4:
        mercedes_count = sum(1 for c in customers if "mercedes" in str(c.get("company", "")).lower())
        _brand_badge_kpi("Mercedes-Benz", "🚘", "#9CA3AF", mercedes_count)

    st.markdown("---")

    tab_view, tab_add, tab_edit = st.tabs([":material/assignment: Customer List", ":material/add: Add Customer", ":material/settings: Manage Record"])

    with tab_view:
        search_query = st.text_input(":material/search: Search Customer DB", placeholder="Search by name, email, or vehicle model...")
        filtered = customers
        if search_query:
            sq = search_query.strip().lower()
            filtered = [
                c for c in customers
                if sq in str(c.get("customer_name", "")).lower()
                or sq in str(c.get("email", "")).lower()
                or sq in str(c.get("vehicle_model", "")).lower()
            ]

        if filtered:
            _customer_rows(filtered, search_query)
        else:
            st.info("No matching customer records found in autointel.db.")

    with tab_add:
        st.markdown("### Add New Customer to Database")
        with st.form("add_customer_form"):
            c_name = st.text_input("Customer Name *")
            c_email = st.text_input("Email *")
            c_phone = st.text_input("Phone Number")
            c_city = st.text_input("City")
            c_company = st.selectbox("Company", ["BMW", "Mercedes-Benz"])
            c_model = st.text_input("Vehicle Model", value="BMW X5")
            c_age = st.number_input("Vehicle Age (Years)", min_value=0, max_value=30, value=3)
            c_mileage = st.number_input("Mileage (km)", min_value=0, value=45000)
            c_battery = st.slider("Battery Health (%)", 0, 100, 85)
            c_temp = st.slider("Engine Temperature (°C)", 40, 140, 90)
            c_pressure = st.slider("Tire Pressure (PSI)", 20, 50, 32)
            c_brake = st.slider("Brake Wear (%)", 0, 100, 20)
            c_history = st.selectbox("Service History", ["Regular Service", "Needs Service", "No History"])

            submitted = st.form_submit_button(":material/save: Save Customer to Database")
            if submitted:
                if not c_name or not c_email:
                    st.error("Customer Name and Email are required.")
                elif not validate_email(c_email):
                    st.error("Please enter a valid email address.")
                elif c_phone and not validate_phone(c_phone):
                    st.error("Phone number must be 10 digits (or left blank).")
                else:
                    vehicle_snapshot = {
                        "company": c_company,
                        "vehicle_model": c_model,
                        "vehicle_age": c_age,
                        "mileage": c_mileage,
                        "battery_health": c_battery,
                        "engine_temperature": c_temp,
                        "tire_pressure": c_pressure,
                        "brake_wear": c_brake,
                        "fuel_efficiency": 14.0,
                        "service_history": c_history,
                    }
                    prediction = predict_risk(vehicle_snapshot)

                    new_rec = {
                        "customer_name": c_name,
                        "email": c_email,
                        "phone": c_phone,
                        "city": c_city,
                        **vehicle_snapshot,
                        "risk_level": prediction.get("risk_level", "Low"),
                        "predicted_issue": prediction.get("predicted_issue", "Not Predicted"),
                        "recommended_action": prediction.get(
                            "recommended_action", "Regular maintenance recommended."
                        ),
                        "insurance": "Active",
                        "warranty": "Available",
                    }
                    add_customer(new_rec)
                    st.toast(
                        f"Customer '{c_name}' successfully added "
                        f"(Predicted risk: {new_rec['risk_level']}).",
                        icon=":material/check_circle:",
                    )
                    st.rerun()

    with tab_edit:
        st.markdown("### Edit or Delete Customer")
        st.caption("Tip: the Customer List tab has Edit and Delete buttons on every row.")
        if customers:
            cust_options = [f"{c.get('id')}: {c.get('customer_name')} ({c.get('vehicle_model')})" for c in customers]
            selected_option = st.selectbox("Select Customer to Modify", cust_options)
            sel_id = int(selected_option.split(":")[0])
            sel_cust = next((c for c in customers if c.get("id") == sel_id), None)

            if sel_cust:
                st.write(f"Modifying Record ID: **{sel_id}**")
                _edit_customer_form(sel_cust, "tab")

                if _is_admin():
                    st.divider()
                    confirm_del = st.checkbox(
                        f"Yes, permanently delete record {sel_id}", key=f"confirm_del_{sel_id}"
                    )
                    del_btn = st.button(
                        "Delete Customer Record", icon=":material/cancel:", key="del_cust_btn",
                        disabled=not confirm_del,
                    )
                    if del_btn:
                        if delete_customer(sel_id):
                            _flash(f"Customer record {sel_id} was deleted.", ":material/delete:")
                            st.rerun()
                        else:
                            st.error("Failed to delete customer record.")
        else:
            st.caption("No customers available to modify.")


if __name__ == "__main__":
    st.set_page_config(page_title="Customer Management", page_icon=":material/person:", layout="wide")
    customer_page()
    customer_page()