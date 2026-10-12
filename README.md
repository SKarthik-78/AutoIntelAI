# AutoIntel AI

Predictive vehicle-maintenance platform: FastAPI backend + Streamlit dashboard (+ an optional PySide6 desktop app).

## Layout
```
backend/   FastAPI app (main.py), auth, customers, bookings, prediction, reports, e-mail alerts, chatbot
frontend/  dashboard.py (Streamlit), pyside_dashboard.py (desktop), standalone pages
tests/     pytest suite (uses a temporary database)
```
Expected project root also contains: `model/` (vehicle_model.pkl, label_encoders.pkl, target_encoder.pkl),
`dataset/` (vehicle_dataset.csv or the .xlsx), and optional `voice/` and `rag/` packages.

## Setup
```bash
pip install -r requirements.txt
# optional desktop app only:  pip install -r requirements-desktop.txt
cp .env.example .env        # the file must be named exactly ".env" - then set SECRET_KEY (see the file)
```
`.env` (all optional except SECRET_KEY):
```
SECRET_KEY=<long random string>        # signs login tokens; without it logins reset on every restart
EMAIL_ADDRESS=...  EMAIL_PASSWORD=...  # Gmail app password; unset = emails are only logged to logs/
GEMINI_API_KEY=...  GEMINI_MODEL=gemini-2.5-flash   # verify model names against the provider
OPENAI_API_KEY=...  OPENAI_MODEL=gpt-4o-mini
```

## Run
```bash
# 1. create the first administrator (run from project root)
python -m backend.create_admin --username admin --email you@example.com

# 2. API
uvicorn backend.main:app --reload

# 3. dashboard (sign-in required; AUTOINTEL_REQUIRE_LOGIN=0 disables the gate for demos)
streamlit run frontend/dashboard.py

# optional desktop app (needs requirements-desktop.txt; it has NO login and shows all customers - don't expose it)
python frontend/app.py
```

## Roles and access rules
* Public sign-up always creates a `customer`. Admins are created with `create_admin`.
* The API needs `Authorization: Bearer <token>` (from POST /login) for customers, /bookings and /report.
  The role and e-mail are re-read from the database on every request, so demoting/deleting an account takes effect at once.
* **Admin**: sees and edits everything; only admins can delete records and change which account (e-mail) a record belongs to.
* **Customer**: sees only the vehicle record(s) whose e-mail matches their own account e-mail, the bookings made with
  those records' phone numbers, and reports for those records. Records they add are tied to their own e-mail.
  Other people's records answer `404`. A customer account with no e-mail on file sees nothing.
* The dashboard applies the same rule to its fleet dataset (matches on the dataset's `Email` column), and its
  "Add Customer" page is admin-only. `AUTOINTEL_REQUIRE_LOGIN=0` (demo mode) treats everyone as admin.
* If the API server is unreachable the pages fall back to the local database and apply the same rules themselves;
  an answer from the API (403/404/429...) is never bypassed.
* Logins are rate-limited (5 failures / 15 min, `MAX_LOGIN_ATTEMPTS` / `LOCKOUT_SECONDS`) on the API and, per username,
  on the offline fallback used when the API is down.
* **Risk alerts** (e-mail only; there is no SMS) are sent only when an admin clicks
  "Send risk alert" on a record - never automatically when a record is viewed.

## Database, data import and helper scripts (run from the project root)
The app reads `database/autointel.db` (see `backend/config.py`; override with `DATABASE_URL`). The API creates
missing tables and adds missing columns to an older database file every time it starts (`init_db()`).

| Script | What it does |
|---|---|
| `python quick_check.py` | Read-only health check: which DB file is used, row counts, whether every table has every column the code expects, admin/e-mail warnings |
| `python import_dataset_to_db.py [file]` | Loads the Excel/CSV vehicle dataset into the `customers` table (**the API / Customer / Profile pages show nothing until you do**). Safe to re-run: duplicate e-mails are skipped |
| `python force_seed_admin.py` | Shows the DB path and users; creates an admin (password typed in, never hard-coded). `--reset-password` / `--promote` for existing accounts |
| `python check_customers.py` | Prints the DB path and the first customers |

Note the two data sources: the dashboard's main view reads the dataset file directly, while the API and the
Customer/Profile pages read the database. Import the dataset (above) to keep them in step.

`requirements.txt` lists what the code needs. `requirements-windows-full-freeze.txt` is a snapshot of one full
Windows environment for reference only.

## Tests
```bash
pytest -q
```
