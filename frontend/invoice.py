"""
frontend/invoice.py
AutoIntel AI - The bill for a serviced booking
==============================================================
* compute_bill()   - the one place where the totals are calculated
* invoice_html()   - a printable bill to show on screen (has a Print button)
* invoice_pdf()    - the same bill as a PDF file to download / e-mail / print
* SUGGESTED_LABOUR - the labour charge the form starts with for each service type.
                     EDIT THESE to your workshop's real prices.

Optional lines in .env put your workshop's details at the top of every bill:
    BUSINESS_NAME=AutoIntel AI Service Center
    BUSINESS_ADDRESS=12 MG Road, Hyderabad
    BUSINESS_PHONE=+91 98765 43210
    BUSINESS_EMAIL=service@example.com
    BUSINESS_GSTIN=29ABCDE1234F1Z5
Nothing is invented: a line that is not set is simply left off the bill.
"""

from __future__ import annotations

import html
import os
import re
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

try:
    from fpdf import FPDF
except ImportError:  # the PDF button explains what to install
    FPDF = None

TWO = Decimal("0.01")
DEFAULT_GST_PERCENT = 18.0

# Starting point for the labour charge in the "Serviced" form (the admin can change it).
SUGGESTED_LABOUR = {
    "General service": 1500,
    "Oil & filter change": 800,
    "Brake inspection / repair": 1200,
    "Battery check / replacement": 300,
    "Tire service & alignment": 900,
    "Engine / cooling system check": 1000,
    "AC service": 1200,
    "Full vehicle inspection": 1000,
    "Other": 0,
}


SERVICE_SEPARATOR = " + "   # a booking for several jobs is stored as "AC service + Oil & filter change"


def service_list(service_type: Any) -> List[str]:
    return [p.strip() for p in str(service_type or "").split(SERVICE_SEPARATOR.strip()) if p.strip()]


def service_label(service_type: Any) -> str:
    """'A + B' -> 'A, B' (the form shown to people)."""
    return ", ".join(service_list(service_type)) or "-"


def suggested_labour(service_type: Any) -> float:
    """Sum of the suggested labour of every job in the booking."""
    return float(sum(SUGGESTED_LABOUR.get(part, 0) for part in service_list(service_type)))


# ==========================================================
# Money
# ==========================================================
def _d(value: Any) -> Decimal:
    try:
        number = Decimal(str(value if value not in (None, "") else "0"))
    except Exception:
        return Decimal("0")
    return number if number.is_finite() else Decimal("0")


def _money(value: Decimal) -> Decimal:
    return value.quantize(TWO, rounding=ROUND_HALF_UP)


def compute_bill(labour: Any, parts: Any, discount: Any, gst_percent: Any) -> Dict[str, Decimal]:
    """Every figure on the bill. Negative numbers count as 0 and the discount can't exceed labour + parts."""
    labour_d = max(_d(labour), Decimal("0"))
    parts_d = max(_d(parts), Decimal("0"))
    subtotal = _money(labour_d + parts_d)
    discount_d = _money(min(max(_d(discount), Decimal("0")), subtotal))
    taxable = subtotal - discount_d
    rate = min(max(_d(gst_percent), Decimal("0")), Decimal("100"))
    gst_amount = _money(taxable * rate / Decimal("100"))
    return {
        "labour": _money(labour_d),
        "parts": _money(parts_d),
        "subtotal": subtotal,
        "discount": discount_d,
        "taxable": taxable,
        "gst_percent": rate,
        "gst_amount": gst_amount,
        "total": taxable + gst_amount,
    }


def bill_of(booking: Dict[str, Any]) -> Dict[str, Decimal]:
    return compute_bill(
        booking.get("labour_charge"), booking.get("parts_charge"),
        booking.get("discount"), booking.get("gst_percent", DEFAULT_GST_PERCENT),
    )


def has_bill(booking: Dict[str, Any]) -> bool:
    """True once charges have been entered (an old 'Serviced' booking without a bill has a total of 0)."""
    return bill_of(booking)["total"] > 0


def inr(value: Any, symbol: str = "₹") -> str:
    """12345.5 -> ₹12,345.50 (Indian digit grouping: 1,23,456.00)."""
    amount = _money(_d(value))
    sign = "-" if amount < 0 else ""
    whole, frac = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: List[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{symbol}{whole}.{frac}"


def _pct(value: Decimal) -> str:
    return f"{value.normalize():f}" if value != value.to_integral() else f"{int(value)}"


# ==========================================================
# Facts that go on the bill
# ==========================================================
def business_info() -> Dict[str, str]:
    def env(name: str) -> str:
        return os.getenv(name, "").strip()

    return {
        "name": env("BUSINESS_NAME") or "AutoIntel AI",
        "address": env("BUSINESS_ADDRESS"),
        "phone": env("BUSINESS_PHONE"),
        "email": env("BUSINESS_EMAIL"),
        "gstin": env("BUSINESS_GSTIN"),
    }


def invoice_number(booking: Dict[str, Any]) -> str:
    try:
        return f"INV-{int(booking.get('id')):05d}"
    except (TypeError, ValueError):
        return "INV-00000"


def vehicle_name(booking: Dict[str, Any]) -> str:
    company = str(booking.get("company") or "").strip()
    model = str(booking.get("vehicle_model") or "").strip()
    first = re.split(r"[\s\-]+", company.lower())[0] if company else ""
    if first and model.lower().startswith(first):   # 'Mercedes-Benz' + 'Mercedes S-Class'
        return model
    return f"{company} {model}".strip() or "-"


def _local_dt(raw: Any) -> Optional[datetime]:
    """The backend stores times in UTC; show them in the computer's own time zone."""
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone()


def billed_on(booking: Dict[str, Any]) -> str:
    moment = _local_dt(booking.get("serviced_at"))
    if moment is not None:
        return moment.strftime("%d %b %Y, %I:%M %p")
    return str(booking.get("booking_date") or "-")


def scheduled_for(booking: Dict[str, Any]) -> str:
    try:
        day = datetime.strptime(str(booking.get("booking_date") or "")[:10], "%Y-%m-%d").strftime("%d %b %Y")
    except ValueError:
        day = str(booking.get("booking_date") or "-")
    when = str(booking.get("booking_time") or "").strip()
    return f"{day}, {when}" if when else day


def line_items(booking: Dict[str, Any], bill: Dict[str, Decimal]) -> List[Tuple[str, Decimal]]:
    service = service_label(booking.get("service_type")) if booking.get("service_type") else "Service"
    items: List[Tuple[str, Decimal]] = []
    if bill["labour"] > 0:
        items.append((f"Labour / service charges - {service}", bill["labour"]))
    if bill["parts"] > 0:
        items.append(("Parts & materials", bill["parts"]))
    return items or [(f"{service}", Decimal("0.00"))]


def invoice_filename(booking: Dict[str, Any]) -> str:
    who = re.sub(r"[^A-Za-z0-9]+", "_", str(booking.get("customer_name") or "customer")).strip("_") or "customer"
    return f"{invoice_number(booking)}_{who}.pdf"


# ==========================================================
# On-screen / printable bill (HTML)
# ==========================================================
_CSS = """
*{box-sizing:border-box}
body{margin:0;padding:18px;background:#EEF2F7;font-family:"Segoe UI",Roboto,Arial,sans-serif;color:#0F172A;font-size:14px}
.bar{max-width:780px;margin:0 auto 12px auto;display:flex;justify-content:flex-end;gap:10px}
.btn{border:0;border-radius:10px;padding:10px 20px;font-size:14px;font-weight:700;cursor:pointer;color:#fff;
     background:linear-gradient(135deg,#1E3A8A,#2563EB 60%,#7C3AED)}
.sheet{max-width:780px;margin:0 auto;background:#fff;border-radius:14px;box-shadow:0 6px 28px rgba(15,23,42,.12);overflow:hidden}
.head{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;padding:26px 32px;color:#fff;
      background:linear-gradient(135deg,#1E3A8A,#2563EB 60%,#7C3AED)}
.head h1{margin:0;font-size:24px}
.head .biz{font-size:12.5px;opacity:.92;margin-top:6px;line-height:1.5}
.head .tag{font-size:26px;font-weight:800;letter-spacing:.08em;text-align:right}
.body{padding:26px 32px 30px 32px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-bottom:20px}
.box{border:1px solid #E2E8F0;border-radius:10px;padding:12px 14px}
.box h3{margin:0 0 8px 0;font-size:11.5px;letter-spacing:.07em;text-transform:uppercase;color:#64748B}
.row{display:flex;justify-content:space-between;gap:12px;padding:3px 0}
.row span:first-child{color:#64748B}
.row span:last-child{font-weight:600;text-align:right}
table{width:100%;border-collapse:collapse;margin-top:6px}
th{background:#F1F5F9;text-align:left;font-size:12px;letter-spacing:.05em;text-transform:uppercase;color:#475569;padding:10px 12px}
th.amt,td.amt{text-align:right;white-space:nowrap}
td{padding:11px 12px;border-bottom:1px solid #E2E8F0}
.totals{margin-left:auto;margin-top:14px;width:320px}
.totals .row{padding:5px 0}
.totals .grand{margin-top:6px;padding:12px 14px;border-radius:10px;background:#EFF6FF;font-size:17px;font-weight:800;color:#1E3A8A;
               display:flex;justify-content:space-between}
.notes{margin-top:20px;padding:12px 14px;background:#F8FAFC;border-radius:10px;color:#334155}
.foot{display:flex;justify-content:space-between;align-items:flex-end;gap:20px;margin-top:38px;color:#64748B;font-size:12.5px}
.sign{border-top:1px solid #94A3B8;padding-top:6px;min-width:190px;text-align:center}
@page{size:A4;margin:12mm}
@media print{
  body{background:#fff;padding:0}
  .bar{display:none}
  .sheet{box-shadow:none;border-radius:0;max-width:none}
  .head,.totals .grand,th{-webkit-print-color-adjust:exact;print-color-adjust:exact}
}
@media (max-width:600px){.grid{grid-template-columns:1fr}.head{flex-direction:column}.head .tag{text-align:left}}
"""


def invoice_html(booking: Dict[str, Any], biz: Optional[Dict[str, str]] = None, print_button: bool = True) -> str:
    """A complete HTML page (light, paper-like) for the bill. Every value is escaped: customer names
    come from a public booking form, so they must never be able to inject markup."""
    e = html.escape
    biz = biz or business_info()
    bill = bill_of(booking)

    biz_lines = [biz["address"], " | ".join(x for x in (biz["phone"], biz["email"]) if x),
                 f"GSTIN: {biz['gstin']}" if biz["gstin"] else ""]
    biz_html = "<br>".join(e(x) for x in biz_lines if x)

    rows = "".join(
        f'<tr><td>{e(desc)}</td><td class="amt">{inr(amount)}</td></tr>' for desc, amount in line_items(booking, bill)
    )
    discount_row = (
        f'<div class="row"><span>Discount</span><span>- {inr(bill["discount"])}</span></div>' if bill["discount"] > 0 else ""
    )
    notes = str(booking.get("bill_notes") or "").strip()
    notes_html = f'<div class="notes"><b>Notes:</b> {e(notes)}</div>' if notes else ""
    print_html = '<div class="bar"><button class="btn" onclick="window.print()">&#128424; Print bill</button></div>' if print_button else ""

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(invoice_number(booking))}</title><style>{_CSS}</style></head>
<body>
{print_html}
<div class="sheet">
  <div class="head">
    <div><h1>{e(biz['name'])}</h1><div class="biz">{biz_html}</div></div>
    <div class="tag">INVOICE</div>
  </div>
  <div class="body">
    <div class="grid">
      <div class="box"><h3>Billed to</h3>
        <div class="row"><span>Customer</span><span>{e(str(booking.get('customer_name') or '-'))}</span></div>
        <div class="row"><span>Phone</span><span>{e(str(booking.get('phone') or '-'))}</span></div>
      </div>
      <div class="box"><h3>Invoice details</h3>
        <div class="row"><span>Invoice no.</span><span>{e(invoice_number(booking))}</span></div>
        <div class="row"><span>Date</span><span>{e(billed_on(booking))}</span></div>
        <div class="row"><span>Booking</span><span>#{e(str(booking.get('id', '')))}</span></div>
      </div>
    </div>
    <div class="box" style="margin-bottom:20px"><h3>Vehicle &amp; service</h3>
      <div class="row"><span>Vehicle</span><span>{e(vehicle_name(booking))}</span></div>
      <div class="row"><span>Service</span><span>{e(service_label(booking.get('service_type')))}</span></div>
      <div class="row"><span>Booked for</span><span>{e(scheduled_for(booking))}</span></div>
      <div class="row"><span>Service centre</span><span>{e(str(booking.get('dealer_name') or '-'))}</span></div>
    </div>
    <table>
      <thead><tr><th>Description</th><th class="amt">Amount</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
    <div class="totals">
      <div class="row"><span>Subtotal</span><span>{inr(bill['subtotal'])}</span></div>
      {discount_row}
      <div class="row"><span>GST ({e(_pct(bill['gst_percent']))}%)</span><span>{inr(bill['gst_amount'])}</span></div>
      <div class="grand"><span>Total</span><span>{inr(bill['total'])}</span></div>
    </div>
    {notes_html}
    <div class="foot"><div>Thank you for choosing {e(biz['name'])}.<br>Please keep this bill for your records.</div>
      <div class="sign">Authorised signatory</div></div>
  </div>
</div>
</body></html>"""


# ==========================================================
# PDF bill
# ==========================================================
def _t(value: Any) -> str:
    """The PDF's built-in fonts only know Latin-1 letters (names in other scripts show as '?')."""
    return str(value if value is not None else "").encode("latin-1", errors="replace").decode("latin-1")


def invoice_pdf(booking: Dict[str, Any], biz: Optional[Dict[str, str]] = None) -> bytes:
    """The bill as PDF bytes, or b'' when the fpdf2 package is not installed."""
    if FPDF is None:
        return b""
    biz = biz or business_info()
    bill = bill_of(booking)

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    left, width = pdf.l_margin, pdf.epw
    blue, grey, dark = (30, 58, 138), (100, 116, 139), (15, 23, 42)

    # ---- header band ----
    pdf.set_fill_color(*blue)
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(left, 9)
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(width * 0.62, 9, _t(biz["name"]))
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(width * 0.38, 9, "INVOICE", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    extras = [biz["address"], "  |  ".join(x for x in (biz["phone"], biz["email"]) if x),
              f"GSTIN: {biz['gstin']}" if biz["gstin"] else ""]
    pdf.set_xy(left, 19)
    pdf.multi_cell(width * 0.7, 4.5, _t("\n".join(x for x in extras if x)), new_x="LMARGIN", new_y="NEXT")

    # ---- two info blocks ----
    def block(x: float, y: float, w: float, title: str, rows: List[Tuple[str, str]]) -> float:
        pdf.set_xy(x, y)
        pdf.set_text_color(*grey)
        pdf.set_font("Helvetica", "B", 8)
        pdf.cell(w, 5, _t(title.upper()), new_x="LEFT", new_y="NEXT")
        for label, value in rows:
            pdf.set_x(x)
            pdf.set_font("Helvetica", "", 9.5)
            pdf.set_text_color(*grey)
            pdf.cell(w * 0.38, 6, _t(label))
            pdf.set_font("Helvetica", "B", 9.5)
            pdf.set_text_color(*dark)
            pdf.cell(w * 0.62, 6, _t(value), new_x="LEFT", new_y="NEXT")
        return pdf.get_y()

    half = width / 2 - 4
    y0 = 42
    y1 = block(left, y0, half, "Billed to", [
        ("Customer", str(booking.get("customer_name") or "-")),
        ("Phone", str(booking.get("phone") or "-")),
    ])
    y2 = block(left + half + 8, y0, half, "Invoice details", [
        ("Invoice no.", invoice_number(booking)),
        ("Date", billed_on(booking)),
        ("Booking", f"#{booking.get('id', '')}"),
    ])
    y3 = block(left, max(y1, y2) + 6, width, "Vehicle & service", [
        ("Vehicle", vehicle_name(booking)),
        ("Service", service_label(booking.get("service_type"))),
        ("Booked for", scheduled_for(booking)),
        ("Service centre", str(booking.get("dealer_name") or "-")),
    ])

    # ---- charges table ----
    pdf.set_xy(left, y3 + 8)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_text_color(71, 85, 105)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(width * 0.75, 8, "  DESCRIPTION", fill=True)
    pdf.cell(width * 0.25, 8, "AMOUNT  ", fill=True, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(*dark)
    pdf.set_font("Helvetica", "", 10)
    for desc, amount in line_items(booking, bill):
        pdf.cell(width * 0.75, 9, _t("  " + desc), border="B")
        pdf.cell(width * 0.25, 9, _t(inr(amount, "Rs. ") + "  "), border="B", align="R", new_x="LMARGIN", new_y="NEXT")

    # ---- totals ----
    tx, tw = left + width * 0.5, width * 0.5

    def total_line(label: str, value: str) -> None:
        pdf.set_x(tx)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(*grey)
        pdf.cell(tw * 0.55, 7, _t(label))
        pdf.set_text_color(*dark)
        pdf.cell(tw * 0.45, 7, _t(value + "  "), align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(3)
    total_line("Subtotal", inr(bill["subtotal"], "Rs. "))
    if bill["discount"] > 0:
        total_line("Discount", "- " + inr(bill["discount"], "Rs. "))
    total_line(f"GST ({_pct(bill['gst_percent'])}%)", inr(bill["gst_amount"], "Rs. "))
    pdf.ln(1)
    pdf.set_x(tx)
    pdf.set_fill_color(239, 246, 255)
    pdf.set_text_color(*blue)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(tw * 0.5, 10, "  TOTAL", fill=True)
    pdf.cell(tw * 0.5, 10, _t(inr(bill["total"], "Rs. ") + "  "), fill=True, align="R", new_x="LMARGIN", new_y="NEXT")

    # ---- notes + footer ----
    notes = str(booking.get("bill_notes") or "").strip()
    if notes:
        pdf.ln(8)
        pdf.set_x(left)
        pdf.set_text_color(51, 65, 85)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(width, 5.5, _t("Notes: " + notes), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(18)
    pdf.set_text_color(*grey)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_x(left)
    pdf.multi_cell(width * 0.6, 4.8, _t(f"Thank you for choosing {biz['name']}.\nPlease keep this bill for your records."),
                   new_x="LMARGIN", new_y="NEXT")
    sig_y = pdf.get_y() - 4
    pdf.line(left + width * 0.72, sig_y, left + width, sig_y)
    pdf.set_xy(left + width * 0.72, sig_y + 1)
    pdf.cell(width * 0.28, 5, "Authorised signatory", align="C")

    return bytes(pdf.output())
