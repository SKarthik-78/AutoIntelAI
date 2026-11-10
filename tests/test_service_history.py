"""Tests for tools/seed_service_history.py (past service bookings with bills for every service centre)."""
import os
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import seed_service_history as sh  # noqa: E402

CENTRES = [
    SimpleNamespace(id=1, name="Hub A", city="Pune", area="Kothrud", brands=""),
    SimpleNamespace(id=2, name="Hub B", city="Delhi", area="Saket", brands="BMW"),
    SimpleNamespace(id=3, name="Hub C", city="Mumbai", area="Powai", brands="Mercedes-Benz"),
]


def test_every_centre_gets_its_share_and_names_are_new():
    taken = {"asha rao", "nikhil reddy"}
    rows = sh.make_records(CENTRES, per_centre=12, months=12, seed=1, taken_names=taken)
    assert len(rows) == 36
    assert {r["center_id"] for r in rows} == {1, 2, 3}
    names = [r["customer_name"].lower() for r in rows]
    assert len(set(names)) == len(names)          # no two history customers share a name
    assert not (set(names) & taken)               # and none is an existing customer
    assert len({r["phone"] for r in rows}) == len(rows)


def test_history_is_in_the_past_and_serviced_with_a_bill():
    today = date(2026, 11, 4)
    rows = sh.make_records(CENTRES, 10, 18, 5, set(), today=today)
    for r in rows:
        assert date.fromisoformat(r["booking_date"]) < today
        assert r["status"] == "Serviced" and r["bill_notes"].startswith(sh.TAG)
        assert r["serviced_at"].date() == date.fromisoformat(r["booking_date"])
        assert r["labour_charge"] > 0 and r["parts_charge"] >= 0
        assert r["discount"] <= r["labour_charge"] + r["parts_charge"]
        assert sh.bill_total(r)["total"] > 0
        assert datetime.strptime(r["booking_time"], "%I:%M %p")


def test_brand_limited_centres_only_get_their_brand():
    rows = sh.make_records(CENTRES, 15, 12, 9, set())
    assert {r["company"] for r in rows if r["center_id"] == 2} == {"BMW"}
    assert {r["company"] for r in rows if r["center_id"] == 3} == {"Mercedes-Benz"}


def test_same_seed_same_data_and_totals_match_the_invoice_code():
    a = sh.make_records(CENTRES, 5, 6, 77, set(), today=date(2026, 1, 1))
    b = sh.make_records(CENTRES, 5, 6, 77, set(), today=date(2026, 1, 1))
    assert a == b
    from frontend.invoice import compute_bill
    for r in a:
        want = compute_bill(r["labour_charge"], r["parts_charge"], r["discount"], r["gst_percent"])
        assert sh.bill_total(r)["total"] == pytest.approx(float(want["total"]))


def test_command_adds_once_resets_and_removes(tmp_path):
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{tmp_path / 't.db'}")
    cmd = [sys.executable, str(ROOT / "tools" / "seed_service_history.py"), "--per-centre", "3", "--csv", str(tmp_path / "h.csv")]

    def run(*extra):
        return subprocess.run(cmd + list(extra), env=env, cwd=ROOT, capture_output=True, text=True, timeout=120)

    first = run()
    assert first.returncode == 0, first.stderr
    m = re.search(r"Added (\d+) past service bookings for (\d+) service centres", first.stdout)
    assert m, first.stdout
    added, centres = int(m.group(1)), int(m.group(2))
    assert centres >= 1 and added == 3 * centres              # 3 per centre, however many centres the project has (20 or 111)
    assert (tmp_path / "h.csv").read_text(encoding="utf-8-sig").count("\n") == added + 1
    again = run()
    assert "nothing added" in again.stdout
    assert f"Added {added}" in run("--reset").stdout
    assert f"Removed {added}" in run("--remove").stdout


def test_pending_cars_are_booked_without_a_bill_and_some_overdue():
    today = date(2026, 11, 5)
    rows = sh.make_pending(CENTRES, 40, 3, {"asha rao"}, today=today)
    assert len(rows) == 40
    for r in rows:
        assert r["status"] == "Booked" and r["serviced_at"] is None
        assert r["labour_charge"] == 0 and r["parts_charge"] == 0
        assert r["bill_notes"].startswith(sh.PEND_TAG)
        assert abs((date.fromisoformat(r["booking_date"]) - today).days) <= 14
    assert any(r["booking_date"] < today.isoformat() for r in rows)      # some overdue
    assert any(r["booking_date"] >= today.isoformat() for r in rows)     # some upcoming
    assert len({(r["center_id"], r["booking_date"], r["booking_time"]) for r in rows}) == 40   # no clashes
    assert "asha rao" not in {r["customer_name"].lower() for r in rows}
    assert {r["company"] for r in rows if r["center_id"] == 2} <= {"BMW"}


def test_pending_command_adds_once_resets_and_removes(tmp_path):
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{tmp_path / 'p.db'}")
    base = [sys.executable, str(ROOT / "tools" / "seed_service_history.py"), "--csv", str(tmp_path / "h.csv")]

    def run(*extra):
        return subprocess.run(base + list(extra), env=env, cwd=ROOT, capture_output=True, text=True, timeout=120)

    first = run("--pending", "8")
    assert first.returncode == 0, first.stderr
    assert "Added 8 vehicles waiting for service" in first.stdout
    assert "nothing added" in run("--pending", "8").stdout
    assert "Added 5 vehicles waiting" in run("--pending", "5", "--reset").stdout
    added = re.search(r"Added (\d+) past service bookings", run("--per-centre", "1").stdout)   # history does not disturb the waiting ones
    assert added, "history was not added"
    assert "Removed 5 waiting" in run("--remove-pending").stdout
    assert f"Removed {added.group(1)} history" in run("--remove").stdout          # one per centre: 20 or 111, depending on the project


def test_two_hundred_waiting_cars_on_a_big_database_get_clean_unique_names():
    centres = [SimpleNamespace(id=i, name=f"Hub {i}", city="Pune", area=f"Area {i}", brands="") for i in range(1, 112)]
    rng_names = {f"{f} {l}".lower() for f in sh.FIRST for l in sh.LAST}            # every plain name already taken
    rows = sh.make_pending(centres, 200, 11, rng_names, today=date(2026, 11, 5))
    assert len(rows) == 200
    names = [r["customer_name"].lower() for r in rows]
    assert len(set(names)) == 200 and not (set(names) & rng_names)
    assert not any(ch.isdigit() for r in rows for ch in r["customer_name"])        # no "Name 4521" style names
    assert len({r["center_id"] for r in rows}) == 111                                # every centre gets some
    assert sum(r["booking_date"] < "2026-11-05" for r in rows) > 20                  # a good number overdue
    big = sh.make_records(centres[:3], 5, 6, 1, rng_names, today=date(2026, 11, 5))
    assert not any(ch.isdigit() for r in big for ch in r["customer_name"])
