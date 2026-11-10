"""
backend/weekly_alerts.py
AutoIntel AI - automatic WEEKLY alert to every customer, with their vehicle details.

Once a week each customer gets (1) an in-app notification and (2) an e-mail that lists their vehicle, sensor
readings, risk level, predicted issue, recommended action and next booking.

* Off by default. Switch on in .env:   WEEKLY_ALERT_AUTO=1
* WEEKLY_ALERT_LEVELS=Medium,High      (Low / Medium / High, or All)       default Medium,High
* WEEKLY_ALERT_DAYS=7                  days between two alerts to the same customer
* WEEKLY_ALERT_CHECK_MINUTES=60        how often the loop looks for customers that are due (min 5)
* WEEKLY_ALERT_MAX_PER_RUN=100         most customers handled per check (the rest follow on the next check)

A customer is never alerted twice inside WEEKLY_ALERT_DAYS: the last alert is read from the Notification table,
so restarting the server does not resend anything.
"""
import os
import threading
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

WEEKLY_PREFIX = "Weekly alert"
_VALID = ("Low", "Medium", "High")
_MAX_EMAIL_FAILS = 3          # this many e-mails in a row fail -> stop e-mailing for the rest of the run


# ---------------------------------------------------------- settings
def _int_env(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default)).strip()))
    except ValueError:
        return default


def enabled() -> bool:
    return os.getenv("WEEKLY_ALERT_AUTO", "0").strip().lower() in ("1", "true", "yes", "on")


def interval_days() -> int:
    return _int_env("WEEKLY_ALERT_DAYS", 7, 1)


def check_minutes() -> int:
    return _int_env("WEEKLY_ALERT_CHECK_MINUTES", 60, 5)


def max_per_run() -> int:
    return _int_env("WEEKLY_ALERT_MAX_PER_RUN", 100, 1)


def levels() -> Tuple[str, ...]:
    raw = os.getenv("WEEKLY_ALERT_LEVELS", "Medium,High").strip()
    if raw.lower() == "all":
        return _VALID
    picked = tuple(x.title() for x in (p.strip() for p in raw.split(",")) if x.title() in _VALID)
    return picked or ("Medium", "High")


# ---------------------------------------------------------- message
def _num(value: Any, unit: str = "") -> str:
    if value in (None, ""):
        return "not recorded"
    return f"{value}{unit}"


def _next_booking(customer: Dict[str, Any], bookings: Iterable[Dict[str, Any]], today: date) -> Optional[str]:
    name = str(customer.get("customer_name", "")).strip().lower()
    best = None
    for b in bookings or []:
        if str(b.get("customer_name", "")).strip().lower() != name or b.get("status") != "Booked":
            continue
        try:
            day = datetime.strptime(str(b.get("booking_date", ""))[:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        if day >= today and (best is None or day < best[0]):
            best = (day, b)
    if best is None:
        return None
    return f"{best[0].strftime('%a, %d %b %Y')} at {best[1].get('booking_time', '')}".strip()


def weekly_alert_text(customer: Dict[str, Any], bookings: Iterable[Dict[str, Any]] = (), today: Optional[date] = None) -> str:
    today = today or date.today()
    risk = str(customer.get("risk_level") or "Low").title()
    model = " ".join(str(x) for x in (customer.get("company"), customer.get("vehicle_model")) if x) or "your vehicle"
    nxt = _next_booking(customer, bookings, today)
    lines = [
        f"{WEEKLY_PREFIX} ({today.strftime('%d %b %Y')}) - {customer.get('customer_name', 'customer')}",
        f"Vehicle: {model} | age {_num(customer.get('vehicle_age'), ' yrs')} | mileage {_num(customer.get('mileage'), ' km')}",
        f"Battery health: {_num(customer.get('battery_health'), '%')} | Engine temperature: {_num(customer.get('engine_temperature'), ' C')} | "
        f"Tyre pressure: {_num(customer.get('tire_pressure'), ' psi')} | Brake wear: {_num(customer.get('brake_wear'), '%')} | "
        f"Fuel efficiency: {_num(customer.get('fuel_efficiency'), ' km/l')}",
        f"Risk level: {risk}",
        f"Predicted issue: {customer.get('predicted_issue') or 'none'}",
        f"Recommended action: {customer.get('recommended_action') or 'routine checks'}",
        f"Next service booking: {nxt}" if nxt else "Next service booking: none yet - please book a slot in the app.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------- who is due
def recently_alerted(notes: Iterable[Dict[str, Any]], now: Optional[datetime] = None, days: Optional[int] = None) -> Set[int]:
    """Customer ids that already got a weekly alert in the last `days` days."""
    now = now or datetime.now()
    limit = now - timedelta(days=days or interval_days())
    out: Set[int] = set()
    for n in notes or []:
        if not str(n.get("message", "")).startswith(WEEKLY_PREFIX):
            continue
        try:
            when = datetime.fromisoformat(str(n.get("created_at")).replace("Z", ""))
        except ValueError:
            continue
        if when.tzinfo is not None:
            when = when.replace(tzinfo=None)
        if when >= limit:
            try:
                out.add(int(n.get("customer_id")))
            except (TypeError, ValueError):
                pass
    return out


def eligible(customers: Iterable[Dict[str, Any]], notes: Iterable[Dict[str, Any]], want: Optional[Tuple[str, ...]] = None,
             now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    want = want or levels()
    done = recently_alerted(notes, now)
    out = []
    for c in customers or []:
        try:
            cid = int(c.get("id"))
        except (TypeError, ValueError):
            continue
        if cid in done or str(c.get("risk_level") or "Low").title() not in want:
            continue
        out.append(c)
    return out


# ---------------------------------------------------------- one run
def send_weekly_alerts(
    customers: List[Dict[str, Any]], bookings: List[Dict[str, Any]], notes: List[Dict[str, Any]],
    send: Callable[..., Tuple[bool, str]], create_note: Callable[[int, str], Any],
    recipients: Callable[[Dict[str, Any]], List[str]], today: Optional[date] = None,
    want: Optional[Tuple[str, ...]] = None, limit: Optional[int] = None, now: Optional[datetime] = None,
) -> Dict[str, Any]:
    today = today or date.today()
    due = eligible(customers, notes, want, now)
    cap = limit if limit is not None else max_per_run()
    batch = due[:cap]
    alerted = emails_ok = emails_failed = fails_in_row = 0
    skipped_email = False
    problems: List[str] = []
    for c in batch:
        text = weekly_alert_text(c, bookings, today)
        try:
            create_note(int(c["id"]), text)
        except Exception as exc:       # a failed note must not stop the other customers
            problems.append(f"{c.get('customer_name', c.get('id'))}: in-app notice failed ({exc})")
            continue
        alerted += 1
        if skipped_email:
            continue
        for to in recipients(c):
            try:
                ok, why = send(to_email=to, subject=f"AutoIntel AI - weekly vehicle alert ({c.get('vehicle_model', 'your vehicle')})",
                               message=text)
            except Exception as exc:
                ok, why = False, str(exc)
            if ok:
                emails_ok += 1
                fails_in_row = 0
            else:
                emails_failed += 1
                fails_in_row += 1
                if fails_in_row >= _MAX_EMAIL_FAILS:
                    skipped_email = True
                    problems.append(f"E-mail stopped after {_MAX_EMAIL_FAILS} failures in a row ({why}). "
                                    "In-app notices are still sent.")
                    break
    return {"eligible": len(due), "alerted": alerted, "remaining": max(0, len(due) - len(batch)),
            "emails_sent": emails_ok, "emails_failed": emails_failed, "problems": problems[:10]}


def preview(customers: List[Dict[str, Any]], bookings: List[Dict[str, Any]], notes: List[Dict[str, Any]]) -> Dict[str, Any]:
    due = eligible(customers, notes)
    sample = weekly_alert_text(due[0], bookings) if due else ""
    return {"eligible": len(due), "sample": sample, "sample_customer": (due[0].get("customer_name") if due else "")}


# ---------------------------------------------------------- background loop
_lock = threading.Lock()
_stop = threading.Event()
_thread: Optional[threading.Thread] = None
_state: Dict[str, Any] = {"last_run": None, "last_result": None, "last_error": None, "runs": 0}


def run_locked(job: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    """Run one job; if another run is going (button + loop at the same time) wait for it instead of double-sending."""
    with _lock:
        try:
            result = job()
            _state.update(last_run=datetime.now().isoformat(timespec="seconds"), last_result=result, last_error=None,
                          runs=_state["runs"] + 1)
            return result
        except Exception as exc:
            _state.update(last_run=datetime.now().isoformat(timespec="seconds"), last_error=str(exc))
            raise


def _loop(job: Callable[[], Dict[str, Any]]) -> None:
    _stop.wait(30)                                  # let the API finish starting
    while not _stop.is_set():
        try:
            run_locked(job)
        except Exception:
            pass                                    # recorded in status(); the loop keeps going
        _stop.wait(check_minutes() * 60)


def start(job: Callable[[], Dict[str, Any]]) -> bool:
    global _thread
    if not enabled() or (_thread is not None and _thread.is_alive()):
        return False
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(job,), name="weekly-alerts", daemon=True)
    _thread.start()
    return True


def stop() -> None:
    _stop.set()


def status() -> Dict[str, Any]:
    return {"enabled": enabled(), "running": bool(_thread and _thread.is_alive()), "every_days": interval_days(),
            "check_minutes": check_minutes(), "levels": list(levels()), "max_per_run": max_per_run(), **_state}
