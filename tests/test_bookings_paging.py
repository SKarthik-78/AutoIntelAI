"""The admin Bookings table is paged, so older (history) bookings with high ids are never cut off."""
import ast
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List

SRC = Path(__file__).resolve().parents[1] / "frontend" / "dashboard.py"


def _load_helper():
    """Pull _bookings_page out of dashboard.py without importing the whole Streamlit app."""
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_bookings_page")

    def parse_day(value):
        try:
            return datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date()
        except ValueError:
            return None

    ns = {"date": date, "Any": Any, "Dict": Dict, "List": List, "_parse_day": parse_day}
    exec(compile(ast.Module([fn], []), str(SRC), "exec"), ns)
    return ns["_bookings_page"]


def _rows(n_real=130, n_old=160):
    real = [{"id": i, "booking_date": f"2026-12-{(i % 28) + 1:02d}"} for i in range(1, n_real + 1)]
    old = [{"id": n_real + i, "booking_date": f"2025-{(i % 12) + 1:02d}-10"} for i in range(1, n_old + 1)]
    return real + old


def test_every_booking_is_reachable_by_paging():
    page_of = _load_helper()
    rows = _rows()
    shown, first, page, pages = page_of(rows, "Booking number", 1, 50)
    assert pages == 6 and first == 0 and page == 1 and len(shown) == 50
    seen = []
    for p in range(1, pages + 1):
        seen += [b["id"] for b in page_of(rows, "Booking number", p, 50)[0]]
    assert seen == list(range(1, 291))                     # the old history (ids 131-290) is no longer cut off


def test_orders_and_out_of_range_pages():
    page_of = _load_helper()
    rows = _rows()
    newest = page_of(rows, "Newest first", 1, 10)[0]
    assert all(b["booking_date"] >= "2026-12" for b in newest)       # upcoming first, history after
    oldest = page_of(rows, "Oldest first", 1, 10)[0]
    assert all(b["booking_date"].startswith("2025") for b in oldest)
    assert page_of(rows, "Booking number", 99, 50)[2] == 6           # too high -> last page
    assert page_of(rows, "Booking number", 0, 50)[2] == 1            # too low -> first page
    assert page_of([], "Booking number", 1, 50) == ([], 0, 1, 1)
