"""
backend/report.py
AutoIntel AI - Customer Vehicle Report Generation

This module was imported by backend/main.py's /report endpoint but
did not exist in the project, contributing to backend/main.py
failing to import.

Uses fpdf2 if available; otherwise falls back to a plain-text .txt
report so /report still returns a usable file instead of crashing.
"""

from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from backend.config import REPORT_FOLDER

try:
    from fpdf import FPDF
except ImportError:
    FPDF = None


def _report_lines(customer: Dict[str, Any]) -> list:
    return [
        "AutoIntel AI - Vehicle Diagnostic Report",
        "=" * 45,
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        f"Customer: {customer.get('customer_name', 'N/A')}",
        f"Email: {customer.get('email', 'N/A')}",
        f"Phone: {customer.get('phone', 'N/A')}",
        f"City: {customer.get('city', 'N/A')}",
        "",
        f"Vehicle: {customer.get('company', '')} {customer.get('vehicle_model', '')}",
        f"Vehicle Age: {customer.get('vehicle_age', 'N/A')} years",
        f"Mileage: {customer.get('mileage', 'N/A')} km",
        "",
        f"Battery Health: {customer.get('battery_health', 'N/A')}%",
        f"Engine Temperature: {customer.get('engine_temperature', 'N/A')} C",
        f"Tire Pressure: {customer.get('tire_pressure', 'N/A')} PSI",
        f"Brake Wear: {customer.get('brake_wear', 'N/A')}%",
        f"Fuel Efficiency: {customer.get('fuel_efficiency', 'N/A')} km/L",
        f"Service History: {customer.get('service_history', 'N/A')}",
        "",
        f"Predicted Issue: {customer.get('predicted_issue', 'Not Predicted')}",
        f"Risk Level: {customer.get('risk_level', 'Low')}",
        f"Recommended Action: {customer.get('recommended_action', 'Regular maintenance recommended.')}",
        "",
        f"Insurance: {customer.get('insurance', 'N/A')}",
        f"Warranty: {customer.get('warranty', 'N/A')}",
    ]


def _latin(text: str) -> str:
    """Built-in PDF fonts are latin-1 only; replace anything else (e.g.
    Hindi/Telugu names) instead of raising and silently downgrading the
    whole report to .txt."""
    return str(text).encode("latin-1", errors="replace").decode("latin-1")


def _generate_pdf_report(customer: Dict[str, Any], out_path: Path) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    for line in _report_lines(customer):
        try:
            # fpdf2 >= 2.5.2: move to next line at the left margin. Without
            # this, newer fpdf2 leaves the cursor at the right margin and the
            # next multi_cell(0, ...) has no horizontal space left.
            pdf.multi_cell(0, 8, _latin(line), new_x="LMARGIN", new_y="NEXT")
        except TypeError:  # very old fpdf without new_x / new_y
            pdf.multi_cell(0, 8, _latin(line))
    pdf.output(str(out_path))


def _generate_text_report(customer: Dict[str, Any], out_path: Path) -> None:
    out_path.write_text("\n".join(_report_lines(customer)), encoding="utf-8")


def generate_report(customer: Dict[str, Any]) -> str:
    """
    Generates a diagnostic report for the given customer dict and
    returns the path to the generated file (PDF if fpdf2 is
    installed, otherwise a .txt fallback).
    """
    REPORT_FOLDER.mkdir(parents=True, exist_ok=True)

    customer_id = customer.get("id", "unknown")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    if FPDF is not None:
        out_path = REPORT_FOLDER / f"report_customer_{customer_id}_{timestamp}.pdf"
        try:
            _generate_pdf_report(customer, out_path)
            return str(out_path)
        except Exception:
            pass  # fall through to text report

    out_path = REPORT_FOLDER / f"report_customer_{customer_id}_{timestamp}.txt"
    _generate_text_report(customer, out_path)
    return str(out_path)
