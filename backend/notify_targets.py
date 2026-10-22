"""
backend/notify_targets.py
AutoIntel AI - WHO receives a notification's e-mail

The customer records in a demo / imported dataset have made-up e-mail
addresses, so a real e-mail to them goes nowhere. One optional .env setting
sends every alert to YOUR OWN address instead (the in-app notification is
still saved for the customer):

    NOTIFY_EMAIL_TO=autointelai.project@gmail.com,someone@gmail.com

Several values can be separated with commas or semicolons. If it is empty or
missing, the customer's own e-mail from their record is used (the normal
behaviour for a real deployment).

Because the messages no longer go to the customer, they say which customer the
alert is about.
"""

import os
import re
from typing import Any, Dict, List, Tuple

import backend.config  # noqa: F401  (makes sure the .env file has been loaded)


def _split(value: str) -> List[str]:
    return [part.strip() for part in re.split(r"[,;]", value or "") if part.strip()]


def email_override() -> List[str]:
    return _split(os.getenv("NOTIFY_EMAIL_TO", ""))


def email_recipients(customer: Dict[str, Any]) -> List[str]:
    override = email_override()
    if override:
        return override
    own = str(customer.get("email") or "").strip()
    return [own] if own else []


def _who(customer: Dict[str, Any]) -> str:
    return str(customer.get("customer_name") or f"customer #{customer.get('id', '?')}")


def build_email(customer: Dict[str, Any], message: str) -> Tuple[str, str]:
    """(subject, body). When e-mails are redirected, the body says who the alert is about."""
    if not email_override():
        return "AutoIntel AI - Vehicle Alert", message
    vehicle = _vehicle(customer)
    subject = f"AutoIntel AI alert - {_who(customer)}" + (f" ({vehicle})" if vehicle else "")
    body = (
        f"AutoIntel AI vehicle alert\n"
        f"Customer : {_who(customer)} (record #{customer.get('id', '?')})\n"
        f"E-mail   : {customer.get('email') or '-'}\n"
        f"Phone    : {customer.get('phone') or '-'}\n"
        f"Vehicle  : {vehicle or '-'}\n\n"
        f"{message}\n"
    )
    return subject, body


# ---------------------------------------------------------------------------
# Vehicle condition report (what the alert e-mail says, from the real readings)
# Thresholds match backend/prediction.py: battery <70 / <40, brake >50 / >80,
# engine >100 / >110 C, tyre outside 28-36 PSI.
# ---------------------------------------------------------------------------
def _num(customer: Dict[str, Any], key: str):
    try:
        value = customer.get(key)
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def _vehicle(customer: Dict[str, Any]) -> str:
    """'Mercedes-Benz Mercedes S-Class' -> 'Mercedes S-Class' (the model often repeats the brand)."""
    company = str(customer.get("company") or "").strip()
    model = str(customer.get("vehicle_model") or "").strip()
    first = company.replace("-", " ").split()[0].lower() if company else ""
    if not company or first in model.lower():
        return model or company or ""
    return f"{company} {model}".strip()


def _sentence(text: Any, default: str = "Not available") -> str:
    """'Immediate Service' -> 'Immediate service.' (sentence case, ends with a full stop)."""
    t = str(text or "").strip()
    if not t:
        return default + "."
    if t.istitle() or t.isupper():
        t = t[:1].upper() + t[1:].lower()
    else:
        t = t[:1].upper() + t[1:]
    return t if t[-1] in ".!?" else t + "."


_ISSUE_LABEL = {"brake": "Brake wear", "tire": "Tyre pressure", "tyre": "Tyre pressure", "battery": "Battery health",
                "engine": "Engine temperature", "normal": "No fault detected"}


def _issue(customer: Dict[str, Any]) -> str:
    raw = str(customer.get("predicted_issue") or "").strip()
    if not raw:
        return "Not available"
    return _ISSUE_LABEL.get(raw.lower(), raw[:1].upper() + raw[1:])


_PRIORITY = {
    "High": ("High priority", "Immediate attention is required. Please arrange a service as soon as possible."),
    "Medium": ("Medium priority", "A service visit is recommended in the near future."),
    "Low": ("Low priority", "No urgent action is needed. Continue with regular maintenance."),
}


def condition_readings(customer: Dict[str, Any]) -> List[Dict[str, str]]:
    """One row per reading: {"label", "value", "level" (OK/Watch/Critical), "note"}."""
    rows: List[Dict[str, str]] = []

    def add(label, key, unit, judge):
        v = _num(customer, key)
        if v is None or v == 0:        # 0 = not recorded
            return
        level, note = judge(v)
        rows.append({"label": label, "value": f"{v:g} {unit}".strip(), "level": level, "note": note})

    add("Battery health", "battery_health", "%", lambda v: (
        ("Critical", "The battery is weak. Please replace or test it immediately.") if v < 40 else
        ("Watch", "The battery is ageing. Please have it tested at the next service.") if v < 70 else
        ("OK", "Healthy.")))
    add("Engine temperature", "engine_temperature", "°C", lambda v: (
        ("Critical", "The engine is overheating. Please check the coolant and stop driving if the warning light is on.") if v > 110 else
        ("Watch", "The engine is running hot. Please check the coolant level and the radiator.") if v > 100 else
        ("OK", "Normal.")))
    add("Tyre pressure", "tire_pressure", "PSI", lambda v: (
        ("Watch", "The tyres are under-inflated. Please refill them to 30-34 PSI.") if v < 28 else
        ("Watch", "The tyres are over-inflated. Please release air to 30-34 PSI.") if v > 36 else
        ("OK", "Within the safe range.")))
    add("Brake wear", "brake_wear", "%", lambda v: (
        ("Critical", "The brake pads are nearly worn out. Please replace them immediately.") if v > 80 else
        ("Watch", "The brake pads are wearing down. Please plan a brake inspection.") if v > 50 else
        ("OK", "Good condition.")))
    add("Fuel efficiency", "fuel_efficiency", "km/L", lambda v: (
        ("Watch", "Fuel efficiency is low. An engine tune-up or air-filter check may help.") if v < 8 else
        ("OK", "Normal.")))
    return rows


def condition_message(customer: Dict[str, Any]) -> str:
    """Plain-text alert based on the vehicle's readings (used for the in-app notification and e-mail)."""
    vehicle = _vehicle(customer) or "vehicle"
    risk = str(customer.get("risk_level") or "N/A").title()
    lines = [
        f"Vehicle alert for your {vehicle}: the risk level is {risk}.",
        f"Predicted issue: {_issue(customer)}.",
    ]
    problems = [r for r in condition_readings(customer) if r["level"] != "OK"]
    if problems:
        lines.append("Needs attention: " + " ".join(
            f"{r['label']} {r['value']} ({r['level'].lower()}) - {r['note']}" for r in problems))
    lines.append(f"Recommended action: {_sentence(customer.get('recommended_action'), 'Not available')}")
    return " ".join(lines)


_LEVEL_COLOUR = {"OK": "#15803d", "Watch": "#b45309", "Critical": "#b91c1c"}
_LEVEL_BG = {"OK": "#dcfce7", "Watch": "#fef3c7", "Critical": "#fee2e2"}
_RISK_COLOUR = {"High": "#b91c1c", "Medium": "#b45309", "Low": "#15803d"}


def build_email_html(customer: Dict[str, Any], message: str) -> str:
    """A formatted HTML version of the alert: priority banner, summary, readings table, recommended action."""
    from datetime import datetime
    from html import escape as e
    risk = str(customer.get("risk_level") or "N/A").title()
    colour = _RISK_COLOUR.get(risk, "#475569")
    title, advice = _PRIORITY.get(risk, ("Status update", "Please review the details below."))
    vehicle = _vehicle(customer) or "-"
    td = "padding:10px 12px;border-bottom:1px solid #e5e7eb;vertical-align:top"
    rows = "".join(
        f"<tr><td style='{td};color:#374151'>{e(r['label'])}</td>"
        f"<td style='{td};white-space:nowrap'><b>{e(r['value'])}</b></td>"
        f"<td style='{td}'><span style='display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:700;"
        f"color:{_LEVEL_COLOUR[r['level']]};background:{_LEVEL_BG[r['level']]}'>{r['level']}</span>"
        f"<div style='color:#4b5563;font-size:13px;margin-top:4px'>{e(r['note'])}</div></td></tr>"
        for r in condition_readings(customer)
    )
    table = (
        "<p style='margin:22px 0 8px;font-size:13px;font-weight:700;letter-spacing:.6px;color:#64748b;text-transform:uppercase'>"
        "Vehicle health readings</p>"
        "<table role='presentation' style='border-collapse:collapse;width:100%;font-size:14px;border:1px solid #e5e7eb'>"
        "<tr style='background:#f1f5f9;text-align:left;font-size:12px;color:#475569'>"
        "<th style='padding:9px 12px'>Reading</th><th style='padding:9px 12px'>Value</th><th style='padding:9px 12px'>Status</th></tr>"
        f"{rows}</table>"
    ) if rows else ""
    fact = "padding:6px 0;font-size:14px;vertical-align:top"
    return (
        "<div style='background:#f1f5f9;padding:20px 8px'>"
        "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:640px;margin:auto;background:#ffffff;border:1px solid #e2e8f0;"
        "border-radius:12px;overflow:hidden'>"
        "<div style='background:#0f172a;color:#ffffff;padding:20px 24px'>"
        "<div style='font-size:12px;letter-spacing:1.4px;color:#93c5fd;font-weight:700'>AUTOINTEL AI</div>"
        "<div style='font-size:22px;font-weight:700;margin-top:2px'>Vehicle Health Alert</div>"
        f"<div style='font-size:12px;color:#cbd5e1;margin-top:4px'>{datetime.now().strftime('%d %B %Y, %H:%M')}</div></div>"
        f"<div style='border-left:6px solid {colour};background:#f8fafc;padding:14px 20px'>"
        f"<span style='display:inline-block;padding:4px 14px;border-radius:999px;color:#ffffff;font-weight:700;background:{colour}'>{e(risk)} risk</span>"
        f"<div style='font-weight:700;margin-top:8px;color:#0f172a'>{e(title)}</div>"
        f"<div style='color:#475569;font-size:14px;margin-top:2px'>{e(advice)}</div></div>"
        "<div style='padding:20px 24px;color:#111827;line-height:1.55'>"
        f"<p style='margin:0 0 14px;font-size:15px'>Our predictive-maintenance system has analysed the latest readings for the vehicle below "
        f"and has flagged it with a <b>{e(risk.lower())}</b> risk level.</p>"
        "<table role='presentation' style='width:100%;border-collapse:collapse'>"
        f"<tr><td style='{fact};color:#64748b;width:130px'>Customer</td><td style='{fact}'><b>{e(_who(customer))}</b></td></tr>"
        f"<tr><td style='{fact};color:#64748b'>Vehicle</td><td style='{fact}'><b>{e(vehicle)}</b></td></tr>"
        f"<tr><td style='{fact};color:#64748b'>Contact</td><td style='{fact}'>{e(str(customer.get('email') or '-'))} &middot; {e(str(customer.get('phone') or '-'))}</td></tr>"
        f"<tr><td style='{fact};color:#64748b'>Predicted issue</td><td style='{fact}'><b>{e(_issue(customer))}</b></td></tr>"
        "</table>"
        f"{table}"
        f"<div style='margin:20px 0 6px;padding:14px 16px;background:#fffbeb;border:1px solid #fde68a;border-radius:8px'>"
        f"<div style='font-size:12px;font-weight:700;letter-spacing:.6px;color:#92400e;text-transform:uppercase'>Recommended action</div>"
        f"<div style='font-size:15px;color:#1f2937;margin-top:4px'>{e(_sentence(customer.get('recommended_action'), 'Not available'))}</div></div>"
        "<p style='margin:18px 0 0;font-size:14px;color:#374151'>Please contact your service centre to schedule a visit. "
        "Acting early helps to avoid breakdowns and costly repairs.</p>"
        "</div>"
        "<div style='background:#f8fafc;border-top:1px solid #e5e7eb;padding:14px 24px;font-size:12px;color:#64748b'>"
        "This alert was generated automatically by AutoIntel AI from the vehicle's latest readings. It is meant as decision support; "
        "a qualified technician should confirm any fault before repairs."
        "</div></div></div>"
    )


def summarise(results: List[Tuple[str, bool, str]], setting: str = "NOTIFY_*_TO") -> Dict[str, Any]:
    """[(recipient, delivered, reason), ...] -> {"to", "sent", "reason"} for the API response."""
    if not results:
        return {"to": "", "sent": False, "reason": f"no recipient: the customer has none and {setting} is not set in .env."}
    failures = [f"{to}: {why}" for to, ok, why in results if not ok]
    return {
        "to": ", ".join(to for to, _, _ in results),
        "sent": not failures,
        "reason": "; ".join(failures) if failures else "delivered",
    }
