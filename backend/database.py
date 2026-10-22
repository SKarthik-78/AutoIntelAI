"""
backend/database.py
AutoIntel AI - Database Configuration

FIXED:
- Uses backend.config.DATABASE_URL, so the DATABASE_URL env override
  actually takes effect (it used to be ignored here).
- Each schema migration step is applied independently, so one failing
  ALTER TABLE no longer aborts all the remaining migrations.
- The bookings migration was incomplete: an older autointel.db has a
  bookings table WITHOUT company / dealer_name / status / created_at, and
  since the ORM selects every model column, /booking and /bookings failed
  with "no such column" on such a database. All model columns are now
  covered (users too), and the migration lives in _migrate_sqlite() so it
  can be tested against a legacy file directly.
- DATABASE_PATH is exported again (the helper scripts check_customers.py,
  force_seed_admin.py and quick_check.py import it). It is None when
  DATABASE_URL is not a SQLite file.
"""

import sqlite3
from pathlib import Path
from typing import Optional

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.config import DATABASE_URL

_is_sqlite = DATABASE_URL.startswith("sqlite")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if _is_sqlite else {},
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()

# The SQLite file the app is really using (None for non-SQLite databases).
DATABASE_PATH: Optional[Path] = (
    Path(engine.url.database) if _is_sqlite and engine.url.database else None
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _add_missing_columns(cursor, table: str, column_defs: dict) -> None:
    cursor.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cursor.fetchall()}
    for col_name, col_type in column_defs.items():
        if col_name in existing:
            continue
        try:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")
        except Exception as exc:
            print(f"Database schema migration notice ({table}.{col_name}): {exc}")


# Columns added to tables that already exist in an older database file.
# Keep this in step with backend/models.py (tests/test_backend.py checks it).
_SQLITE_MIGRATIONS = {
    "customers": {
        "predicted_issue": "VARCHAR(255) DEFAULT 'Not Predicted'",
        "risk_level": "VARCHAR(50) DEFAULT 'Low'",
        "recommended_action": "TEXT DEFAULT 'Regular maintenance recommended.'",
        "created_at": "DATETIME",
        "insurance": "VARCHAR(50) DEFAULT 'Active'",
        "warranty": "VARCHAR(50) DEFAULT 'Available'",
        "reviewed": "BOOLEAN DEFAULT 0",
    },
    "bookings": {
        "phone": "VARCHAR(30) DEFAULT ''",
        "company": "VARCHAR(100) DEFAULT ''",
        "booking_time": "VARCHAR(50) DEFAULT ''",
        "dealer_name": "VARCHAR(150) DEFAULT ''",
        "center_id": "INTEGER",
        "status": "VARCHAR(50) DEFAULT 'Booked'",
        "reminder_sent": "BOOLEAN DEFAULT 0",
        "labour_charge": "FLOAT DEFAULT 0",
        "parts_charge": "FLOAT DEFAULT 0",
        "discount": "FLOAT DEFAULT 0",
        "gst_percent": "FLOAT DEFAULT 18",
        "bill_notes": "TEXT DEFAULT ''",
        "serviced_at": "DATETIME",
        "created_at": "DATETIME",
    },
    "service_centers": {
        "capacity": "INTEGER DEFAULT 3",
    },
    "users": {
        "full_name": "VARCHAR(150) DEFAULT ''",
        "role": "VARCHAR(50) DEFAULT 'customer'",
        "created_at": "DATETIME",
        "mfa_secret": "VARCHAR(64) DEFAULT ''",
        "mfa_enabled": "BOOLEAN DEFAULT 0",
        "center_id": "INTEGER",
    },
}


# Indexes for the columns the app filters / sorts / joins on (safe to run every start-up).
_SQLITE_INDEXES = [
    ("ix_customers_email_lower", "customers", "lower(email)"),
    ("ix_customers_risk_level", "customers", "risk_level"),
    ("ix_customers_company", "customers", "company"),
    ("ix_customers_created_at", "customers", "created_at"),
    ("ix_bookings_booking_date", "bookings", "booking_date"),
    ("ix_bookings_customer_name", "bookings", "customer_name"),
    ("ix_users_role", "users", "role"),
]


def _ensure_indexes(cursor, existing_tables) -> None:
    for name, table, expr in _SQLITE_INDEXES:
        if table in existing_tables:
            try:
                cursor.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table}({expr})")
            except Exception as e:  # a column an older file lacks - skip, never block start-up
                print("Index notice:", name, e)


def _migrate_sqlite(db_path: str) -> None:
    """Add any columns an older SQLite file is missing (tables that don't
    exist yet are created by create_all, so they are skipped here)."""
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        existing_tables = {
            row[0] for row in cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for table, columns in _SQLITE_MIGRATIONS.items():
            if table in existing_tables:
                _add_missing_columns(cursor, table, columns)
        _ensure_indexes(cursor, existing_tables)
        conn.commit()
    except Exception as e:
        print("Database schema migration notice:", e)
    finally:
        if conn is not None:
            conn.close()


def init_db():
    from backend.models import Booking, Customer, Notification, ServiceCenter, User  # noqa: F401
    Base.metadata.create_all(bind=engine)

    if _is_sqlite and engine.url.database:
        _migrate_sqlite(engine.url.database)   # lightweight column migrations are SQLite-only
    try:
        from backend.service_centers import seed_default_centers
        seed_default_centers()
    except Exception as exc:  # never stop the app from starting because of sample data
        print(f"Service centre seeding notice: {exc}")


if __name__ == "__main__":
    init_db()
    print("AutoIntel AI database initialized successfully.")
