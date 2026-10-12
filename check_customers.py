import sqlite3, sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))
from backend.database import DATABASE_PATH
print("="*60)
print(f"DATABASE_PATH resolves to: {DATABASE_PATH}")
print(f"File exists? {DATABASE_PATH.exists()}")
conn = sqlite3.connect(str(DATABASE_PATH))
cur = conn.cursor()
cur.execute("SELECT COUNT(*) FROM customers")
print("Customer rows:", cur.fetchone()[0])
cur.execute("SELECT id, customer_name, email FROM customers LIMIT 5")
for row in cur.fetchall():
    print(" ", row)
conn.close()
