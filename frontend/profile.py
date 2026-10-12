from __future__ import annotations

import html
import os
from typing import Any, Dict, List

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

try:
    from backend.customer import get_customers as backend_get_customers
except ImportError:
    backend_get_customers = None

try:
    from backend.utils import vehicle_health_score
except ImportError:
    def vehicle_health_score(battery_health: Any, brake_wear: Any) -> int:  # type: ignore[misc]
        try:
            battery = max(0.0, min(100.0, float(battery_health)))
        except (TypeError, ValueError):
            battery = 0.0
        try:
            brake = max(0.0, min(100.0, float(brake_wear)))
        except (TypeError, ValueError):
            brake = 0.0
        score = (battery * 0.6) + ((100.0 - brake) * 0.4)
        return int(round(max(0.0, min(100.0, score))))


def get_customers() -> List[Dict[str, Any]]:
    """Fetch customers from the API first, falling back to the local ORM."""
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


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def _is_admin() -> bool:
    user = st.session_state.get("current_user", {}) or {}
    return str(user.get("role", "customer")).lower() == "admin"


def _my_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Records whose email matches the logged-in account's own email."""
    user = st.session_state.get("current_user", {}) or {}
    my_email = str(user.get("email", "")).strip().lower()
    if not my_email:
        return []
    return [r for r in records if str(r.get("email", "")).strip().lower() == my_email]


# ==========================================================
# Presentation helpers
# ==========================================================
def _risk_colors(risk: str) -> Dict[str, str]:
    r = str(risk or "Low").strip().lower()
    if r == "high":
        return {"bg": "rgba(239,68,68,0.12)", "fg": "#EF4444", "label": "High Risk"}
    if r == "medium":
        return {"bg": "rgba(245,158,11,0.12)", "fg": "#F59E0B", "label": "Medium Risk"}
    return {"bg": "rgba(34,197,94,0.12)", "fg": "#22C55E", "label": "Low Risk"}


def _health_color(score: int) -> str:
    if score >= 75:
        return "#22C55E"
    if score >= 45:
        return "#F59E0B"
    return "#EF4444"


def _e(value: Any) -> str:
    """HTML-escape a value before it is interpolated into unsafe_allow_html markup."""
    return html.escape(str(value if value is not None else ""))


def _stat_card(icon: str, label: str, value: str) -> str:
    value = _e(value)
    return f"""
    <div style="background:var(--p-card, #FFFFFF); border:1px solid var(--p-border, #E5E7EB);
                border-radius:16px; padding:16px 18px; text-align:center;
                box-shadow:0 2px 8px rgba(0,0,0,0.06); height:100%;">
        <div style="font-size:22px;">{icon}</div>
        <div style="font-size:12px; color:var(--p-muted, #6B7280); margin-top:6px;
                    text-transform:uppercase; letter-spacing:0.04em;">{label}</div>
        <div style="font-size:1.5rem; font-weight:700; margin-top:2px;
                    color:var(--p-text, #0F172A);">{value}</div>
    </div>
    """


def _info_card(title: str, rows: List[tuple]) -> str:
    rows = [(_e(k), _e(v)) for k, v in rows]
    rows_html = "".join(
        f"""<div style="display:flex; justify-content:space-between; padding:7px 0;
                        border-bottom:1px solid var(--p-border, #F1F5F9);">
                <span style="color:var(--p-muted, #6B7280); font-size:13.5px;">{k}</span>
                <span style="font-weight:600; font-size:13.5px; text-align:right;
                             color:var(--p-text, #0F172A);">{v}</span>
            </div>"""
        for k, v in rows
    )
    return f"""
    <div style="background:var(--p-card, #FFFFFF); border:1px solid var(--p-border, #E5E7EB);
                border-radius:16px; padding:18px 20px; box-shadow:0 2px 8px rgba(0,0,0,0.06);
                height:100%;">
        <div style="font-weight:700; font-size:14.5px; margin-bottom:8px;
                    color:var(--p-text, #0F172A);">{title}</div>
        {rows_html}
    </div>
    """


def _profile_body():
    records = get_customers()
    if not records:
        st.title("Customer Profile")
        st.info("No customers found. Please add a customer first.")
        return

    is_admin = _is_admin()
    visible_records = records if is_admin else _my_records(records)

    if not visible_records:
        st.title("Customer Profile")
        st.info(
            "We don't see a vehicle linked to your account yet. Once an "
            "admin adds or imports your vehicle using the same email you "
            "registered with, it will appear here automatically."
        )
        return

    df = pd.DataFrame(visible_records)
    if df.empty:
        st.title("Customer Profile")
        st.info("No customers found. Please add a customer first.")
        return

    options = df["id"].tolist()

    def fmt_customer_id(cid: Any) -> str:
        row = df[df["id"] == cid].iloc[0]
        return f"{row['id']} | {row['customer_name']} | {row['vehicle_model']}"

    if is_admin and len(options) > 1:
        st.title("Customer Profile")
        st.caption("Select a customer and view their vehicle information.")
        jump_id = st.session_state.pop("jump_customer_id", None)
        default_index = options.index(jump_id) if jump_id in options else 0
        selected_id = st.selectbox(
            "Select Customer", options=options, index=default_index, format_func=fmt_customer_id
        )
    else:
        selected_id = options[0]

    customer = df[df["id"] == selected_id].iloc[0].to_dict()

    battery = _safe_float(customer.get("battery_health", 0))
    brake = _safe_float(customer.get("brake_wear", 0))
    health = vehicle_health_score(battery, brake)
    risk = _risk_colors(customer.get("risk_level", "Low"))
    health_color = _health_color(health)

    # ---- Hero banner ----
    st.markdown(
        f"""
        <div style="border-radius:22px; padding:26px 30px; margin-bottom:20px;
                    background:var(--p-btn, linear-gradient(135deg, #1E3A8A 0%, #2563EB 60%, #7C3AED 100%));
                    color:var(--p-btn-text, #FFFFFF); box-shadow:0 8px 30px rgba(30,41,59,0.15);">
            <div style="font-size:13px; opacity:0.85; text-transform:uppercase; letter-spacing:0.06em;">
                Customer Profile
            </div>
            <div style="font-size:2rem; font-weight:800; margin-top:4px;">
                {_e(customer.get('customer_name', 'N/A'))}
            </div>
            <div style="font-size:1rem; opacity:0.92; margin-top:2px;">
                {_e(customer.get('company', ''))} {_e(customer.get('vehicle_model', ''))}
            </div>
            <div style="margin-top:14px;">
                <span style="background:{risk['bg']}; color:{risk['fg']}; font-weight:700;
                             padding:5px 14px; border-radius:999px; font-size:12.5px;">
                    {risk['label']}
                </span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ---- Vehicle stat cards ----
    stat_cols = st.columns(5)
    stats = [
        ("🔋", "Battery Health", f"{customer.get('battery_health', 'N/A')}%"),
        ("🛞", "Tire Pressure", f"{customer.get('tire_pressure', 'N/A')} PSI"),
        ("🛑", "Brake Wear", f"{customer.get('brake_wear', 'N/A')}%"),
        ("🌡️", "Engine Temp", f"{customer.get('engine_temperature', 'N/A')}°C"),
        ("🛣️", "Mileage", f"{customer.get('mileage', 'N/A')} km"),
    ]
    for col, (icon, label, value) in zip(stat_cols, stats):
        with col:
            st.markdown(_stat_card(icon, label, value), unsafe_allow_html=True)

    st.markdown("<div style='height:18px;'></div>", unsafe_allow_html=True)

    # ---- Health score gauge + AI diagnosis ----
    left, right = st.columns([1, 2])
    with left:
        st.markdown(
            f"""
            <div style="background:var(--p-card, #FFFFFF); border:1px solid var(--p-border, #E5E7EB);
                        border-radius:16px; padding:20px; text-align:center;
                        box-shadow:0 2px 8px rgba(0,0,0,0.06); height:100%;">
                <div style="font-size:13px; color:var(--p-muted, #6B7280); text-transform:uppercase;
                            letter-spacing:0.04em; margin-bottom:8px;">Health Score</div>
                <div style="font-size:2.6rem; font-weight:800; color:{health_color};">{health}%</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.progress(min(max(health, 0), 100) / 100.0)

    with right:
        st.markdown(
            f"""
            <div style="background:{risk['bg']}; border:1px solid {risk['fg']}33;
                        border-radius:16px; padding:18px 20px; height:100%;">
                <div style="font-weight:700; font-size:14.5px; color:{risk['fg']}; margin-bottom:8px;">
                    🔍 AI Diagnosis
                </div>
                <div style="font-size:13.5px; margin-bottom:6px;">
                    <b>Predicted Issue:</b> {_e(customer.get('predicted_issue', 'N/A'))}
                </div>
                <div style="font-size:13.5px;">
                    <b>Recommended Action:</b> {_e(customer.get('recommended_action', 'N/A'))}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height:18px;'></div>", unsafe_allow_html=True)

    # ---- Contact + Coverage info cards ----
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(
            _info_card("Contact Information", [
                ("Email", customer.get("email", "N/A")),
                ("Phone", customer.get("phone", "N/A")),
                ("City", customer.get("city", "N/A")),
            ]),
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            _info_card("Vehicle & Coverage", [
                ("Vehicle Age", f"{customer.get('vehicle_age', 'N/A')} yrs"),
                ("Fuel Efficiency", f"{customer.get('fuel_efficiency', 'N/A')} km/L"),
                ("Service History", customer.get("service_history", "N/A")),
                ("Insurance", customer.get("insurance", "N/A")),
                ("Warranty", customer.get("warranty", "N/A")),
            ]),
            unsafe_allow_html=True,
        )


def _auth_headers() -> Dict[str, str]:
    token = st.session_state.get("auth_token") or (st.session_state.get("current_user") or {}).get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _mfa_call(method: str, path: str, **kwargs: Any):
    try:
        res = requests.request(method, f"{API_URL}{path}", headers=_auth_headers(), timeout=5, **kwargs)
    except requests.RequestException:
        return None, "The API server is not running."
    try:
        body = res.json()
    except ValueError:
        body = {}
    if res.status_code >= 400:
        return None, str(body.get("detail", "Request failed."))
    return body, ""


def _security_panel() -> None:
    """Turn two-step login (authenticator app) on or off for the signed-in account."""
    st.markdown("<div style='height:18px;'></div>", unsafe_allow_html=True)
    st.markdown("### 🔐 Two-step login")
    if not _auth_headers():
        st.caption("Sign in through the API server to manage two-step login.")
        return
    status, err = _mfa_call("GET", "/auth/mfa/status")
    if status is None:
        st.caption(err)
        return

    if status.get("enabled"):
        st.success("Two-step login is ON. A code from your authenticator app is needed after the password.", icon=":material/verified_user:")
        with st.expander("Turn it off"):
            pw = st.text_input("Your password", type="password", key="mfa_off_pw")
            code = st.text_input("Current 6-digit code", max_chars=6, key="mfa_off_code")
            if st.button("Turn off two-step login", key="mfa_off_btn"):
                body, err = _mfa_call("POST", "/auth/mfa/disable", json={"password": pw, "code": code})
                st.success(body["message"]) if body else st.error(err)
                if body:
                    st.rerun()
        return

    st.caption("Adds a second step to sign-in: a 6-digit code from Google Authenticator, Microsoft Authenticator or Authy.")
    if st.session_state.get("mfa_setup") is None:
        if st.button("Set up two-step login", key="mfa_setup_btn"):
            body, err = _mfa_call("POST", "/auth/mfa/setup")
            if body:
                st.session_state["mfa_setup"] = body
                st.rerun()
            else:
                st.error(err)
        return

    setup = st.session_state["mfa_setup"]
    st.markdown("**1.** In your authenticator app choose *Add account → Enter a setup key* and type this key:")
    st.code(setup["secret"], language=None)
    try:                                           # optional QR code when the 'qrcode' package is installed
        import io
        import qrcode
        buf = io.BytesIO()
        qrcode.make(setup["otpauth_uri"]).save(buf, format="PNG")
        st.image(buf.getvalue(), width=180, caption="...or scan this QR code")
    except Exception:
        pass
    st.markdown("**2.** Enter the 6-digit code the app shows to finish:")
    code = st.text_input("6-digit code", max_chars=6, key="mfa_on_code")
    c1, c2 = st.columns(2)
    if c1.button("Turn on two-step login", key="mfa_on_btn"):
        body, err = _mfa_call("POST", "/auth/mfa/enable", json={"code": code})
        if body:
            st.session_state.pop("mfa_setup", None)
            st.rerun()
        else:
            st.error(err)
    if c2.button("Cancel", key="mfa_cancel_btn"):
        st.session_state.pop("mfa_setup", None)
        st.rerun()


def profile_page():
    _profile_body()
    _security_panel()


if __name__ == "__main__":
    st.set_page_config(page_title="AutoIntel AI Profile", page_icon=":material/directions_car:", layout="wide")
    profile_page()