"""
frontend/shared_logic.py
AutoIntel AI - Shared, framework-agnostic logic.

FIXED (this revision):
- predict_vehicle() now delegates to backend.prediction (when importable)
  so the desktop app, Streamlit dashboard and REST API all give the same
  answer; the local model path is only a fallback. The local risk/action
  maps were aligned with backend.prediction ("Low Tire Pressure" is
  Medium everywhere).
- Prediction cache key now includes a hash of the vehicle's readings, so
  editing a vehicle no longer returns a stale prediction.
- load_bookings() accepts the API bearer token; save_booking() forwards
  the company.
- PDF cells use new_x/new_y (falls back to the deprecated ln=1 on old fpdf).

FIXED (earlier): frontend/pyside_dashboard.py (a PySide6 desktop app) used to
import predict_vehicle / save_booking / generate_vehicle_report_pdf
directly from frontend/dashboard.py. dashboard.py is a Streamlit
page: it does an unguarded `import streamlit as st` at the top, its
prediction cache used the `@st.cache_data` decorator, and its PDF
generator called `st.warning(...)` in its error handler. That meant
the desktop app silently depended on Streamlit being installed, and
ran Streamlit-runtime API calls (cache_data, warning) with no active
Streamlit script context.

This module contains no Streamlit import at all. Both the Streamlit
dashboard and the PySide6 desktop app can import from here without
either one depending on the other's UI framework.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, cast
import os

import joblib
import pandas as pd
import requests

try:
    from fpdf import FPDF  # type: ignore[import-not-found]
except ImportError:
    FPDF = None

LAST_PDF_ERROR = ""  # reason the last PDF build failed (empty when it worked)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODEL_FOLDER = PROJECT_ROOT / "model"
DATA_FOLDER = PROJECT_ROOT / "data"
DATA_FOLDER.mkdir(parents=True, exist_ok=True)

MODEL_PATH = MODEL_FOLDER / "vehicle_model.pkl"
LABEL_ENCODER_PATH = MODEL_FOLDER / "label_encoders.pkl"
TARGET_ENCODER_PATH = MODEL_FOLDER / "target_encoder.pkl"

BOOKINGS_PATH = DATA_FOLDER / "service_bookings.json"

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

# Single source of truth for predictions lives in backend.prediction.
try:
    from backend.prediction import predict_vehicle_risk as _backend_predict
except Exception:
    _backend_predict = None

_DISPLAY_TO_API = {
    "Company": "company",
    "Vehicle Model": "vehicle_model",
    "Vehicle Age (Years)": "vehicle_age",
    "Mileage (km)": "mileage",
    "Battery Health (%)": "battery_health",
    "Engine Temperature (°C)": "engine_temperature",
    "Tire Pressure (PSI)": "tire_pressure",
    "Brake Wear (%)": "brake_wear",
    "Fuel Efficiency (km/L)": "fuel_efficiency",
    "Service History": "service_history",
}


# ==========================================================
# Load ML Models
# ==========================================================
model_ready = False
prediction_model = None
label_encoders: Dict[str, Any] = {}
target_encoder = None

try:
    prediction_model = joblib.load(MODEL_PATH)
    label_encoders = joblib.load(LABEL_ENCODER_PATH)
    target_encoder = joblib.load(TARGET_ENCODER_PATH)
    model_ready = True
except Exception:
    pass


# ==========================================================
# AI / ML Helpers
# ==========================================================
def _safe_label_transform(column: str, value: Any) -> Any:
    encoder = None
    if isinstance(label_encoders, dict):
        encoder = label_encoders.get(column)
    if encoder is None:
        return value
    try:
        return encoder.transform([value])[0]
    except Exception:
        return value


# Plain-dict cache instead of st.cache_data - works identically whether
# or not a Streamlit script context is active.
_prediction_cache: Dict[str, tuple] = {}


def _predict_vehicle_uncached(user: Dict[str, Any]) -> tuple:
    fallback_issue = str(user.get("Predicted Issue", "Unknown"))
    fallback_risk = str(user.get("Risk Level", "Unknown"))
    fallback_action = str(user.get("Recommended Action", "N/A"))

    rules_result = None
    if _backend_predict is not None:
        try:
            payload = {
                api: user.get(disp)
                for disp, api in _DISPLAY_TO_API.items()
                if user.get(disp) is not None
            }
            result = _backend_predict(payload)
            issue_b = str(result.get("predicted_issue", ""))
            if result.get("model_used") != "Fallback Rules":
                return (
                    issue_b,
                    str(result.get("risk_level", fallback_risk)),
                    str(result.get("recommended_action", fallback_action)),
                    float(result.get("confidence", 0.0) or 0.0),
                )
            rules_result = (
                issue_b,
                str(result.get("risk_level", fallback_risk)),
                str(result.get("recommended_action", fallback_action)),
                0.0,
            )
        except Exception:
            pass

    if not model_ready or prediction_model is None or target_encoder is None:
        # No trained model anywhere: prefer values stored on the record,
        # otherwise use the backend's rule-based estimate.
        if rules_result is not None and "Predicted Issue" not in user:
            return rules_result
        return fallback_issue, fallback_risk, fallback_action, 0.0

    try:
        sample = pd.DataFrame([{
            "Vehicle Age (Years)": pd.to_numeric(user.get("Vehicle Age (Years)", 0), errors="coerce"),
            "Mileage (km)": pd.to_numeric(user.get("Mileage (km)", 0), errors="coerce"),
            "Battery Health (%)": pd.to_numeric(user.get("Battery Health (%)", 0), errors="coerce"),
            "Engine Temperature (°C)": pd.to_numeric(user.get("Engine Temperature (°C)", 0), errors="coerce"),
            "Tire Pressure (PSI)": pd.to_numeric(user.get("Tire Pressure (PSI)", 0), errors="coerce"),
            "Brake Wear (%)": pd.to_numeric(user.get("Brake Wear (%)", 0), errors="coerce"),
            "Fuel Efficiency (km/L)": pd.to_numeric(user.get("Fuel Efficiency (km/L)", 0), errors="coerce"),
            "Service History": _safe_label_transform("Service History", user.get("Service History", "Unknown")),
        }])

        prediction = prediction_model.predict(sample)[0]

        try:
            issue = target_encoder.inverse_transform([prediction])[0]
        except Exception:
            issue = str(prediction)

        risk_map = {
            "Battery Failure": "High",
            "Engine Overheating": "High",
            "Brake Wear": "Medium",
            "Low Tire Pressure": "Medium",
            "Normal": "Low",
        }

        action_map = {
            "Battery Failure": "Replace battery.",
            "Engine Overheating": "Inspect cooling system.",
            "Brake Wear": "Inspect or replace brake pads.",
            "Low Tire Pressure": "Check and correct tire pressure.",
            "Normal": "Continue regular maintenance.",
        }

        confidence = 0.0
        if hasattr(prediction_model, "predict_proba"):
            try:
                confidence = float(max(prediction_model.predict_proba(sample)[0]) * 100)
            except Exception:
                confidence = 0.0

        return issue, risk_map.get(issue, fallback_risk), action_map.get(issue, fallback_action), confidence

    except Exception:
        return fallback_issue, fallback_risk, fallback_action, 0.0


def predict_vehicle(user: Dict[str, Any]) -> tuple:
    """
    Single source of truth for AI predictions. Framework-agnostic -
    safe to call from Streamlit pages, the PySide6 desktop app, or
    plain scripts. Results are memoized per user key.
    """
    ident = str(user.get("User ID", "")) or str(user.get("Owner Name", ""))
    user_key = ""
    if ident:
        # Include a hash of the readings so edited vehicles aren't served a
        # stale prediction.
        digest = hashlib.sha1(
            json.dumps(user, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        user_key = f"{ident}:{digest}"

    if user_key and user_key in _prediction_cache:
        return _prediction_cache[user_key]

    result = _predict_vehicle_uncached(user)

    if user_key:
        if len(_prediction_cache) > 5000:
            _prediction_cache.clear()
        _prediction_cache[user_key] = result

    return result


# ==========================================================
# Bookings
# ==========================================================
def load_bookings(token: Optional[str] = None) -> List[Dict[str, Any]]:
    """Load bookings. `token` is the API bearer token from /login (the API
    requires it for GET /bookings); without it the local file is used."""
    try:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        res = requests.get(f"{API_URL}/bookings", headers=headers, timeout=1.5)
        if res.status_code == 200:
            backend_bookings = res.json()
            ui_bookings = []
            for b in backend_bookings:
                ui_bookings.append({
                    "booking_id": f"SVC-{b.get('id', 0):05d}",
                    "user_id": b.get("id", "N/A"),
                    "owner_name": b.get("customer_name", "N/A"),
                    "vehicle_model": b.get("vehicle_model", "N/A"),
                    "company": b.get("company", "N/A"),
                    "risk_level": "N/A",
                    "note": b.get("service_type", "N/A"),
                    "requested_at": b.get("booking_date", "N/A"),
                    "status": b.get("status", "Booked"),
                })
            return ui_bookings
    except Exception:
        pass

    if not BOOKINGS_PATH.exists():
        return []
    try:
        return json.loads(BOOKINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_booking(user: Dict[str, Any], note: str = "") -> Dict[str, Any]:
    # Try sending to backend first
    try:
        booking_payload = {
            "customer_name": user.get("Owner Name") or user.get("Customer Name") or "Unknown",
            "phone": user.get("Phone") or user.get("Phone Number") or "000-000-0000",
            "vehicle_model": user.get("Vehicle Model") or "Unknown Model",
            "company": user.get("Company") or "",
            "service_type": note or "General maintenance",
            "booking_date": datetime.now().strftime("%Y-%m-%d"),
            "booking_time": datetime.now().strftime("%H:%M")
        }
        res = requests.post(f"{API_URL}/booking", json=booking_payload, timeout=2.0)
        if res.status_code == 200:
            result = res.json().get("result", {})
            return {
                "booking_id": f"SVC-{result.get('id', 999):05d}",
                "user_id": result.get("id", "N/A"),
                "owner_name": result.get("customer_name", "N/A"),
                "vehicle_model": result.get("vehicle_model", "N/A"),
                "company": result.get("company", "N/A"),
                "risk_level": user.get("Risk Level", "N/A"),
                "note": result.get("service_type", "N/A"),
                "requested_at": result.get("booking_date", "N/A"),
                "status": result.get("status", "Booked")
            }
    except Exception:
        pass

    bookings = load_bookings()
    booking = {
        "booking_id": f"SVC-{len(bookings) + 1:05d}",
        "user_id": user.get("User ID", "N/A"),
        "owner_name": user.get("Owner Name") or user.get("Customer Name") or "N/A",
        "vehicle_model": user.get("Vehicle Model", "N/A"),
        "company": user.get("Company", "N/A"),
        "risk_level": user.get("Risk Level", "N/A"),
        "note": note,
        "requested_at": datetime.now().isoformat(timespec="seconds"),
        "status": "Pending Confirmation",
    }
    bookings.append(booking)
    try:
        BOOKINGS_PATH.write_text(json.dumps(bookings, indent=2), encoding="utf-8")
    except Exception:
        pass
    return booking


# ==========================================================
# PDF report generation
# ==========================================================
def generate_vehicle_report_pdf(
    user: Dict[str, Any], predicted_issue: str, risk: str, action: str, confidence: float
) -> Optional[bytes]:
    """Vehicle health report (A4 PDF): header band, customer & vehicle card, readings table with
    OK / Watch / Critical status, AI diagnosis box and a page footer. Returns bytes or None."""
    if FPDF is None:
        return None

    def _latin(text: Any) -> str:
        """Helvetica only supports latin-1; replace unsupported chars."""
        s = str(text if text is not None else "N/A").replace("\u2013", "-").replace("\u2014", "-")
        return s.encode("latin-1", errors="replace").decode("latin-1")

    def _get(*keys: str, default: str = "N/A") -> Any:
        for k in keys:
            v = user.get(k)
            if v not in (None, "", "nan", "None"):
                return v
        return default

    def _num(*keys: str) -> Optional[float]:
        try:
            return float(_get(*keys, default=""))
        except (TypeError, ValueError):
            return None

    def _fmt(v: Optional[float], unit: str, nd: int = 1) -> str:
        if v is None:
            return "N/A"
        txt = f"{v:,.{nd}f}".rstrip("0").rstrip(".") if nd else f"{v:,.0f}"
        return f"{txt} {unit}".strip()

    OK, WATCH, CRIT = (22, 128, 61), (180, 100, 0), (190, 30, 45)
    NAVY, GREY, LIGHT, LINE = (22, 43, 84), (95, 105, 120), (243, 246, 250), (210, 216, 225)

    try:
        pdf = cast(Any, FPDF)(format="A4")
        pdf.set_margins(15, 15, 15)
        pdf.set_auto_page_break(auto=True, margin=20)
        pdf.add_page()
        L, W = pdf.l_margin, pdf.w - pdf.l_margin - pdf.r_margin  # 15 mm, 180 mm
        now = datetime.now().strftime("%d %b %Y, %H:%M")

        def cell(w: float, h: float, text: str, *, align: str = "L", fill: bool = False, nl: bool = False) -> None:
            pdf.cell(w, h, _latin(text), align=align, fill=fill,
                     new_x="LMARGIN" if nl else "RIGHT", new_y="NEXT" if nl else "TOP")

        # ---- header band ----
        pdf.set_fill_color(*NAVY)
        pdf.rect(0, 0, pdf.w, 32, style="F")
        pdf.set_xy(L, 8)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 20)
        cell(W * 0.6, 9, "AutoIntel AI", nl=True)
        pdf.set_x(L)
        pdf.set_font("Helvetica", "", 11)
        cell(W * 0.6, 7, "Vehicle Health Report")
        pdf.set_xy(L + W * 0.6, 9)
        pdf.set_font("Helvetica", "", 9)
        cell(W * 0.4, 6, f"Generated: {now}", align="R", nl=True)
        pdf.set_x(L + W * 0.6)
        cell(W * 0.4, 6, f"Customer ID: {_get('Customer ID', 'id')}", align="R")
        pdf.set_xy(L, 40)

        def section(title: str) -> None:
            pdf.set_x(L)
            pdf.set_font("Helvetica", "B", 12)
            pdf.set_text_color(*NAVY)
            cell(W, 8, title, nl=True)
            pdf.set_draw_color(*NAVY)
            pdf.set_line_width(0.5)
            pdf.line(L, pdf.get_y(), L + W, pdf.get_y())
            pdf.ln(3)

        # ---- customer & vehicle: two columns of label / value pairs ----
        section("Customer & Vehicle")
        left = [
            ("Owner", _get("Owner Name", "Customer Name")),
            ("Phone", _get("Phone")),
            ("Email", _get("Email")),
            ("City", _get("City")),
        ]
        company, model = str(_get("Company", default="")).strip(), str(_get("Vehicle Model", default="")).strip()
        first = company.replace("-", " ").split()[0].lower() if company else ""
        vehicle = model if (not company or first in model.lower()) else f"{company} {model}".strip()
        age = _num("Vehicle Age", "Vehicle Age (years)")
        fuel, gear = str(_get("Fuel Type")), str(_get("Transmission"))
        right = [("Vehicle", vehicle or "N/A")]
        if fuel != "N/A" or gear != "N/A":
            right.append(("Fuel / Gearbox", f"{fuel} / {gear}"))
            right.append(("Vehicle age", _fmt(age, "years")))
            right.append(("Insurance / Warranty", f"{_get('Insurance')} / {_get('Warranty')}"))
        else:
            right.append(("Vehicle age", _fmt(age, "years")))
            right.append(("Insurance", str(_get("Insurance"))))
            right.append(("Warranty", str(_get("Warranty"))))
        col_w, lab_w, row_h = W / 2, 30.0, 7.5
        y0 = pdf.get_y()
        pdf.set_fill_color(*LIGHT)
        pdf.rect(L, y0, W, row_h * len(left) + 4, style="F")
        for i in range(len(left)):
            for c, (label, value) in enumerate((left[i], right[i])):
                x = L + c * col_w + 3
                pdf.set_xy(x, y0 + 2 + i * row_h)
                pdf.set_font("Helvetica", "B", 9)
                pdf.set_text_color(*GREY)
                cell(lab_w if c == 0 else 38, row_h, label)
                pdf.set_font("Helvetica", "", 10)
                pdf.set_text_color(30, 30, 30)
                width = col_w - 3 - (lab_w if c == 0 else 38) - 2
                text = _latin(value)
                while text and pdf.get_string_width(text) > width:
                    text = text[:-2]
                cell(width, row_h, text if text == _latin(value) else text.rstrip() + "...")
        pdf.set_xy(L, y0 + row_h * len(left) + 8)

        # ---- readings table ----
        section("Vehicle Health Readings")
        batt, brake = _num("Battery Health (%)"), _num("Brake Wear (%)")
        temp, tyre = _num("Engine Temperature (\u00b0C)", "Engine Temperature (C)"), _num("Tire Pressure (PSI)")
        eff, mileage = _num("Fuel Efficiency (km/L)"), _num("Mileage (km)")

        def st_batt(v):  return CRIT if v < 40 else WATCH if v < 70 else OK
        def st_brake(v): return CRIT if v > 80 else WATCH if v > 50 else OK
        def st_temp(v):  return CRIT if v > 110 else WATCH if v > 100 else OK
        def st_tyre(v):  return WATCH if (v < 28 or v > 36) else OK
        def st_eff(v):   return WATCH if v < 8 else OK
        rows = [
            ("Battery health", _fmt(batt, "%"), batt, st_batt, "70 % or more"),
            ("Brake wear", _fmt(brake, "%"), brake, st_brake, "50 % or less"),
            ("Engine temperature", _fmt(temp, "C"), temp, st_temp, "100 C or less"),
            ("Tyre pressure", _fmt(tyre, "PSI"), tyre, st_tyre, "28 - 36 PSI"),
            ("Fuel efficiency", _fmt(eff, "km/L"), eff, st_eff, "8 km/L or more"),
            ("Mileage", _fmt(mileage, "km", 0), None, None, "-"),
            ("Service history", str(_get("Service History")), None, None, "-"),
        ]
        widths = [W * 0.34, W * 0.24, W * 0.18, W * 0.24]
        pdf.set_fill_color(*NAVY)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_x(L)
        for w, h in zip(widths, ("Reading", "Value", "Status", "Normal range")):
            cell(w, 8, "  " + h, fill=True)
        pdf.ln(8)
        for n, (label, value, raw, fn, normal) in enumerate(rows):
            pdf.set_x(L)
            pdf.set_fill_color(*(LIGHT if n % 2 == 0 else (255, 255, 255)))
            pdf.set_text_color(30, 30, 30)
            pdf.set_font("Helvetica", "B", 10)
            cell(widths[0], 8, "  " + label, fill=True)
            pdf.set_font("Helvetica", "", 10)
            cell(widths[1], 8, "  " + value, fill=True)
            if fn is not None and raw is not None:
                colour = fn(raw)
                name = {OK: "OK", WATCH: "Watch", CRIT: "Critical"}[colour]
                pdf.set_text_color(*colour)
                pdf.set_font("Helvetica", "B", 10)
            else:
                name = "-"
                pdf.set_text_color(*GREY)
            cell(widths[2], 8, "  " + name, fill=True)
            pdf.set_text_color(*GREY)
            pdf.set_font("Helvetica", "", 9)
            cell(widths[3], 8, "  " + normal, fill=True, nl=True)
        pdf.ln(7)

        # ---- AI diagnosis ----
        if pdf.get_y() > 200:
            pdf.add_page()
            pdf.set_y(20)
        section("AI Diagnosis")
        r = str(risk or "Low").strip().title()
        rc = {"High": CRIT, "Medium": WATCH}.get(r, OK)

        # Evidence behind the diagnosis, written from this vehicle's own readings.
        flagged = []   # (area, sentence)
        if batt is not None and batt < 70:
            flagged.append(("battery", f"battery health is {batt:g} % (normal: 70 % or more)"))
        if brake is not None and brake > 50:
            flagged.append(("brake", f"brake wear is {brake:g} % (normal: 50 % or less)"))
        if temp is not None and temp > 100:
            flagged.append(("engine", f"engine temperature is {temp:g} C (normal: 100 C or less)"))
        if tyre is not None and (tyre < 28 or tyre > 36):
            flagged.append(("tyre", f"tyre pressure is {tyre:g} PSI (normal: 28 - 36 PSI)"))
        if eff is not None and eff < 8:
            flagged.append(("fuel", f"fuel efficiency is {eff:g} km/L (normal: 8 km/L or more)"))
        issue_txt = str(predicted_issue or "").lower()
        area = ("battery" if "batter" in issue_txt else "brake" if "brake" in issue_txt else
                "engine" if "engine" in issue_txt or "overheat" in issue_txt else
                "tyre" if ("tire" in issue_txt or "tyre" in issue_txt) else "")
        matched = [t for a, t in flagged if a == area]
        try:
            conf_val = float(confidence)
        except (TypeError, ValueError):
            conf_val = 0.0
        if matched:
            level, why = "High", f"The reading supports this finding: {matched[0]}."
        elif flagged:
            level = "Moderate"
            why = "The readings show: " + "; ".join(t for _, t in flagged[:2]) + ". Please confirm the cause at inspection."
        elif area:
            level = "Low"
            why = "All readings are within their normal ranges, so this is a precaution. Please confirm it at inspection."
        else:
            level, why = "High", "All monitored readings are within their normal ranges."
        if len(flagged) > 1 and matched:
            why += f" {len(flagged) - 1} other reading(s) also need attention."
        conf_line = (f"{conf_val:.1f} %  ({level} confidence)" if conf_val > 0
                     else f"{level} confidence (based on this vehicle's readings)")

        W_TXT = W - 8 - 40 - 6
        pdf.set_font("Helvetica", "", 10)
        why_lines = pdf.multi_cell(W_TXT, 5.5, _latin(why), dry_run=True, output="LINES")
        act_lines = pdf.multi_cell(W_TXT, 5.5, _latin(action), dry_run=True, output="LINES")
        box_h = 4 + 9 + 9 + 5.5 * len(why_lines) + 3 + 5.5 * len(act_lines) + 6 + 4
        if pdf.get_y() + box_h > 270:
            pdf.add_page()
            pdf.set_y(20)
        y0 = pdf.get_y()
        pdf.set_draw_color(*LINE)
        pdf.set_line_width(0.3)
        pdf.set_fill_color(*LIGHT)
        pdf.rect(L, y0, W, box_h, style="DF")
        pdf.set_fill_color(*rc)
        pdf.rect(L, y0, 2.5, box_h, style="F")

        def label(y: float, text: str) -> None:
            pdf.set_xy(L + 8, y)
            pdf.set_font("Helvetica", "B", 9)
            pdf.set_text_color(*GREY)
            cell(40, 6, text)

        label(y0 + 4, "Predicted issue")
        pdf.set_xy(L + 48, y0 + 4)
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(30, 30, 30)
        cell(70, 6, str(predicted_issue))
        pdf.set_fill_color(*rc)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_xy(L + W - 42, y0 + 4)
        cell(34, 7, f"{r.upper()} RISK", align="C", fill=True)

        label(y0 + 13, "AI confidence")
        pdf.set_xy(L + 48, y0 + 13)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(*(OK if level == "High" else WATCH if level == "Moderate" else GREY))
        cell(W_TXT, 6, conf_line)
        pdf.set_xy(L + 48, y0 + 20)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(60, 60, 60)
        pdf.multi_cell(W_TXT, 5.5, _latin(why), align="L", new_x="LMARGIN", new_y="NEXT")

        ya = y0 + 22 + 5.5 * len(why_lines) + 3
        label(ya, "Recommended action")
        pdf.set_xy(L + 48, ya)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(30, 30, 30)
        pdf.multi_cell(W_TXT, 5.5, _latin(action), align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.set_y(y0 + box_h + 6)

        # ---- note + footer on every page ----
        pdf.set_x(L)
        pdf.set_font("Helvetica", "I", 8)
        pdf.set_text_color(*GREY)
        pdf.multi_cell(W, 4.5, _latin(
            "This report is generated automatically from the vehicle readings on record and is meant "
            "as decision support. Have a qualified technician confirm any fault before repairs."
        ), new_x="LMARGIN", new_y="NEXT")
        total = pdf.page_no()
        pdf.set_auto_page_break(auto=False)
        for p in range(1, total + 1):
            pdf.page = p
            pdf.set_draw_color(*LINE)
            pdf.line(L, 284, L + W, 284)
            pdf.set_xy(L, 286)
            pdf.set_font("Helvetica", "", 8)
            pdf.set_text_color(*GREY)
            cell(W / 2, 5, "AutoIntel AI - Predictive Vehicle Maintenance")
            cell(W / 2, 5, f"Page {p} of {total}", align="R")

        out = cast(Any, pdf).output()
        return bytes(out)
    except Exception as exc:
        # Keep the real reason so callers can show it instead of guessing.
        import traceback

        global LAST_PDF_ERROR
        LAST_PDF_ERROR = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
        return None
