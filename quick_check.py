"""
quick_check.py
AutoIntel AI - One-command database health check
==============================================================
Run from the project root:   python quick_check.py

Shows which SQLite file the app uses (resolved from backend/config.py -
NOT from the folder you happen to be standing in), every table with its
row count, and - the part that actually catches problems - whether each
table has every column the code expects. A database file created by an
older version of the app is missing columns, and the API then fails with
"no such column ..."; init_db() (run at API start-up) adds them.

It only reads the database; it changes nothing.
"""

import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from backend.database import DATABASE_PATH, Base
    import backend.models  # noqa: F401  (registers the tables on Base.metadata)
except Exception as exc:
    print(f"ERROR: could not import the backend: {type(exc).__name__}: {exc}")
    print("Run this from the project root with the requirements installed.")
    sys.exit(1)

if DATABASE_PATH is None:
    print("DATABASE_URL is not a SQLite file - this check only supports SQLite.")
    sys.exit(1)

print("=" * 60)
print(f"Database file: {DATABASE_PATH}")
if not DATABASE_PATH.exists():
    print("It does not exist yet. Start the API (or run: python -m backend.database) to create it.")
    sys.exit(1)

# open read-only so this script can never modify anything
conn = sqlite3.connect(f"file:{DATABASE_PATH}?mode=ro", uri=True)
tables = [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]

print("-" * 60)
print("Tables and row counts:")
for name in tables:
    count = conn.execute('SELECT COUNT(*) FROM "%s"' % name).fetchone()[0]
    print(f"  {name:<14} {count}")

print("-" * 60)
print("Schema vs. what the code expects (backend/models.py):")
problems = 0
for name, table in Base.metadata.tables.items():
    if name not in tables:
        print(f"  {name:<14} MISSING TABLE (created automatically when the API starts)")
        continue
    have = {r[1] for r in conn.execute(f'PRAGMA table_info("{name}")')}
    missing = [c for c in table.columns.keys() if c not in have]
    if missing:
        problems += 1
        print(f"  {name:<14} MISSING COLUMNS: {', '.join(missing)}")
    else:
        print(f"  {name:<14} ok")

if "users" in tables:
    print("-" * 60)
    print("Accounts (password hashes are never shown):")
    for uid, username, email, role in conn.execute("SELECT id, username, email, role FROM users ORDER BY id"):
        print(f"  id={uid} {username!r} role={role!r} email={'yes' if email else 'NO EMAIL'}")
    if not conn.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():
        print("  ! no administrator exists - run: python -m backend.create_admin --username admin --email you@example.com")

if "customers" in tables:
    no_email = conn.execute("SELECT COUNT(*) FROM customers WHERE email IS NULL OR TRIM(email)=''").fetchone()[0]
    print("-" * 60)
    if no_email:
        print(f"  ! {no_email} customer record(s) have no e-mail: only admins can see them")
        print("    (customers see only records whose e-mail matches their own account).")

conn.close()
print("=" * 60)
if problems:
    print("Result: schema is OUT OF DATE - start the API once (or run: python -m backend.database) to migrate it.")
    sys.exit(2)
print("Result: schema OK.")
