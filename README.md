# AutoIntel AI

Predictive vehicle-maintenance platform: FastAPI backend + Streamlit dashboard (+ an optional PySide6 desktop app).

## Features
* **AI risk prediction** (Random Forest) with predicted issue, risk level, confidence and recommended action.
* **Roles**: customer, administrator and service-centre manager (sees and bills only his own centre).
* **Service booking**: 111 demo centres in 81 cities on one map, distance sorting, per-slot capacity (a full slot is refused),
  cost estimate, confirmation e-mail, calendar (.ics) download, reminders (manual button, or automatic with `REMINDER_AUTO=1`).
* **Free WhatsApp reminder links** (wa.me) for the admin - the free replacement for paid SMS.
* **Vehicle history**, remaining-life estimate from sensor trends, and a **12-month maintenance plan with cost**.
* **Explainable AI and what-if simulator**: which readings drive a vehicle's risk (Shapley values), and sliders to see how the risk would change.
* **Service-completed notice**: when a booking is marked Serviced the customer gets an in-app notice and an e-mail (what was done, the bill, the next service date) once, and the admin gets a ready WhatsApp button.
* **Failure forecast with a range**: days left per reading shown as a best estimate plus an earliest-to-latest range (90% interval of the trend).
* **Model health (admin)**: data-drift monitor (PSI + KS test, training data vs. vehicles now in the system), re-training preview, and a model comparison table.
  Run `python tools\compare_models.py` once to create `reports/model_comparison.*` (8+ classifiers, 5-fold cross-validation, two baselines).
* **Alerts**: in-app + e-mail. **Reports**: PDF health report, bills with GST, CSV export/import of bookings and centres.
* **AI assistant** that answers in the language the question is written in (needs Ollama or a Gemini/OpenAI key; the offline fallback is English).
* **Live telemetry** (WebSocket), Prometheus `/metrics`, `/api/v1/...` alias.
* Docker, GitHub Actions CI, optional PySide6 desktop app.

The 111 service centres are demo data, not a verified all-India list. SMS is not included (it needs a paid gateway).

## Layout
```
backend/   FastAPI app (main.py), auth, customers, bookings, prediction, reports, e-mail alerts, chatbot, scheduler
frontend/  dashboard.py (Streamlit), booking_extras.py, pyside_dashboard.py (desktop), standalone pages
tools/     simulate_telemetry.py, make_results_table.py, cleanup_after_demo.py
tests/     pytest suite (uses a temporary database)
```
Expected project root also contains: `model/` (vehicle_model.pkl, label_encoders.pkl, target_encoder.pkl),
`dataset/` (vehicle_dataset.csv or the .xlsx), and the `voice/` and `rag/` packages.

## Setup
```bash
pip install -r requirements.txt
# optional desktop app only:  pip install -r requirements-desktop.txt
cp .env.example .env        # the file must be named exactly ".env" - then set SECRET_KEY (see the file)
```
`.env` (all optional except SECRET_KEY):
```
SECRET_KEY=<long random string>        # signs login tokens; without it logins reset on every restart
DEMO_LOGIN=1                           # presentation only: open a customer without a password. Set 0 afterwards
EMAIL_ADDRESS=...  EMAIL_PASSWORD=...  # Gmail app password; unset = emails are only logged to logs/
GEMINI_API_KEY=...  GEMINI_MODEL=gemini-2.5-flash   # leave EMPTY if you have no key
OPENAI_API_KEY=...  OPENAI_MODEL=gpt-4o-mini
REMINDER_AUTO=1  REMINDER_INTERVAL_MINUTES=360      # automatic booking reminders (off by default)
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
* Public sign-up always creates a `customer`. Admins are created with `create_admin`; centre managers by an admin on the Service centres tab.
* The API needs `Authorization: Bearer <token>` (from POST /login). The role and e-mail are re-read from the database on every request.
* **Admin**: sees and edits everything; only admins can delete records and change which account (e-mail) a record belongs to.
* **Customer**: sees only the vehicle record(s) whose e-mail matches their own account e-mail, the bookings made with
  those records' phone numbers, and reports for those records. Other people's records answer `404`.
* **Centre manager**: sees only the bookings of his own centre and may only change those.
* Logins are rate-limited (5 failures / 15 min, `MAX_LOGIN_ATTEMPTS` / `LOCKOUT_SECONDS`).
* **Risk alerts** (e-mail and in-app only; there is no SMS) are sent only when an admin clicks "Send risk alert" on a record.

## Database, data import and helper scripts (run from the project root)
The app reads `database/autointel.db` (see `backend/config.py`; override with `DATABASE_URL`). The API creates
missing tables and adds missing columns to an older database file every time it starts (`init_db()`).

| Script | What it does |
|---|---|
| `python quick_check.py` | Read-only health check: DB file, row counts, missing columns, admin/e-mail warnings |
| `python import_dataset_to_db.py [file]` | Loads the Excel/CSV vehicle dataset into the `customers` table. Safe to re-run: duplicate e-mails are skipped |
| `python force_seed_admin.py` | Shows the DB path and users; creates an admin (password typed in). `--reset-password` / `--promote` for existing accounts |
| `python check_delivery.py` | Checks the e-mail settings and can send a real test e-mail |
| `python evaluate_model.py <dataset>` | Scores the risk model; then `python tools/make_results_table.py` makes the report tables |
| `cleanup_after_demo.bat` | After the demo: turns DEMO_LOGIN off and moves leftovers to `_to_delete_after_demo` (preview first, nothing is deleted) |

`requirements.txt` lists what the code needs. `requirements-windows-full-freeze.txt` is a reference snapshot only.

## Tests
```bash
pip install pytest httpx playwright && python -m playwright install chromium
pytest -q          # about 3 minutes; every test passes
```
