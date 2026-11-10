"""Old one-line feedback is replaced by the detailed reviews automatically (and only once)."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(args, db):
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{db}", PYTHONPATH=str(ROOT))
    return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)


def test_upgrade_replaces_old_style_once(tmp_path):
    db = tmp_path / "f.db"
    assert _run(["tools/seed_service_history.py", "--per-centre", "3", "--csv", str(tmp_path / "h.csv")], db).returncode == 0
    assert _run(["tools/seed_feedback.py"], db).returncode == 0
    con = sqlite3.connect(db)
    n = con.execute("select count(*) from feedback").fetchone()[0]
    assert n > 20
    assert _run(["tools/seed_feedback.py", "--upgrade"], db).stdout.strip() == ""           # already detailed -> silent no-op
    con.execute("update feedback set comment='Fuel efficiency is better than I expected.'")   # pretend: the old one-line reviews
    con.commit()
    out = _run(["tools/seed_feedback.py", "--upgrade"], db)
    assert "old one-line style" in out.stdout and out.returncode == 0
    longest = con.execute("select max(length(comment)) from feedback").fetchone()[0]
    assert longest > 150
    assert _run(["tools/seed_feedback.py", "--upgrade"], db).stdout.strip() == ""           # and only once
