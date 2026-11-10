"""The admin feedback numbers count EVERY review (thousands), not just the newest 200."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent('''
    from backend.database import SessionLocal, init_db
    from backend.models import Booking
    from backend.feedback import add_feedback, feedback_summary, get_feedback
    init_db()
    db = SessionLocal()
    ids = []
    for i, dealer in enumerate(["Alpha - Pune", "Alpha - Pune", "Beta - Delhi"]):
        b = Booking(customer_name=f"C{i}", phone=str(i), vehicle_model="X5", service_type="General service",
                    booking_date="2026-01-01", dealer_name=dealer, status="Serviced")
        db.add(b); db.commit(); ids.append(b.id)
    db.close()
    for i in range(700):
        add_feedback(0, "vehicle", 5 if i % 2 else 2, "v", author=f"a{i}")
    add_feedback(0, "service", 5, "s", booking_id=ids[0])
    add_feedback(0, "service", 3, "s", booking_id=ids[1])
    add_feedback(0, "service", 1, "s", booking_id=ids[2])
    s = feedback_summary()
    assert s["total"] == 703 and s["vehicle"]["count"] == 700 and s["service"]["count"] == 3, s
    assert s["unhappy"] == 351 and abs(s["service"]["avg"] - 3.0) < 0.01, s
    assert [c["centre"] for c in s["centres"]] == ["Alpha - Pune", "Beta - Delhi"], s
    assert s["centres"][0]["reviews"] == 2 and s["centres"][0]["avg"] == 4.0 and s["centres"][1]["unhappy"] == 1, s
    assert len(get_feedback(None, 100, "vehicle")) == 100 and len(get_feedback(None, 5000)) == 703
    assert len(get_feedback(None, 50, "service")) == 3
    print("ok")
''')


def test_summary_counts_everything(tmp_path):
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{tmp_path / 'fb.db'}", PYTHONPATH=str(ROOT))
    out = subprocess.run([sys.executable, "-c", SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and "ok" in out.stdout, out.stderr[-1500:]
