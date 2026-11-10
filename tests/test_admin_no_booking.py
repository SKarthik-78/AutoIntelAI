"""Admin cannot book a service from the dashboard; admin can still list bookings and edit centre locations."""
import ast
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "frontend" / "dashboard.py").read_text(encoding="utf-8")


def _fn(name):
    tree = ast.parse(SRC)
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)


def test_admin_has_no_book_tab_but_has_bookings_and_centres():
    src = ast.get_source_segment(SRC, _fn("page_bookings"))
    assert 'names = [] if admin_view else' in src
    assert "All bookings" in src and "Service centres" in src


def test_booking_form_refuses_admin():
    body = ast.get_source_segment(SRC, _fn("_booking_form"))
    assert body.index("is_admin()") < body.index("visible_customers")


def test_centre_edit_and_find_location_exist():
    assert "Edit a centre - address and map location" in SRC
    assert "def _find_location" in SRC and "def _geocode" in SRC


def test_geocode_failure_is_safe(monkeypatch):
    ns = {"requests": __import__("requests"), "Optional": __import__("typing").Optional, "Tuple": __import__("typing").Tuple}
    exec(compile(ast.Module([_fn("_geocode")], []), "d", "exec"), ns)
    def boom(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(ns["requests"], "get", boom)
    assert ns["_geocode"]("Pune") is None


def test_bookings_page_draws_only_the_chosen_section():
    body = ast.get_source_segment(SRC, _fn("page_bookings"))
    assert "st.tabs" not in body and "st.radio" in body


def test_booking_downloads_are_cached_and_cleared_on_writes():
    assert "def _bookings_from_api" in SRC and "ttl=8" in SRC
    assert SRC.count("_bookings_from_api.clear()") >= 3
