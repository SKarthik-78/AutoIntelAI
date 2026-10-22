"""AutoIntel AI - automatic service reminders.

OFF unless REMINDER_AUTO=1 in .env (so nobody is messaged by surprise during a demo). When on, the API checks every
REMINDER_INTERVAL_MINUTES (default 360 = 6 hours, minimum 5) for bookings that are today or tomorrow and sends each one
its reminder (in-app notice + e-mail if e-mail is set up). A booking is reminded only once, so running it often is
harmless. The admin's "Send reminders now" button uses the same code and the same lock, so the two can never double-send.

The loop is a daemon thread started when the API starts; it ends when the API ends. Nothing else is needed (no cron job,
no Windows Task Scheduler).
"""
from __future__ import annotations

import os
import threading
from datetime import datetime
from typing import Any, Callable, Dict, Optional

_lock = threading.Lock()
_stop = threading.Event()
_thread: Optional[threading.Thread] = None
state: Dict[str, Any] = {"runs": 0, "last_run": None, "last_result": None, "last_error": None}

MIN_INTERVAL_MINUTES = 5


def enabled() -> bool:
    return os.getenv("REMINDER_AUTO", "0").strip() == "1"


def interval_minutes() -> int:
    try:
        value = int(float(os.getenv("REMINDER_INTERVAL_MINUTES", "360")))
    except ValueError:
        value = 360
    return max(MIN_INTERVAL_MINUTES, value)


def run_locked(job: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    """Run the reminder job once. Only one run at a time (a second caller waits), and the outcome is remembered."""
    with _lock:
        try:
            result = job()
            state.update(runs=state["runs"] + 1, last_run=datetime.now().isoformat(timespec="seconds"),
                         last_result={k: result.get(k) for k in ("due", "reminded", "emails_sent")}, last_error=None)
            return result
        except Exception as exc:
            state.update(runs=state["runs"] + 1, last_run=datetime.now().isoformat(timespec="seconds"),
                         last_error=f"{type(exc).__name__}: {exc}")
            raise


def status() -> Dict[str, Any]:
    return {"enabled": enabled(), "running": bool(_thread and _thread.is_alive()), "interval_minutes": interval_minutes(), **state}


def start(job: Callable[[], Dict[str, Any]], first_delay_seconds: float = 30.0) -> bool:
    """Start the background loop. Returns False when REMINDER_AUTO is off or the loop is already running."""
    global _thread
    if not enabled() or (_thread and _thread.is_alive()):
        return False
    _stop.clear()

    def loop() -> None:
        if _stop.wait(first_delay_seconds):
            return
        while not _stop.is_set():
            try:
                run_locked(job)
            except Exception as exc:      # keep the loop alive whatever one run does
                print(f"[reminders] automatic run failed: {exc}")
            if _stop.wait(interval_minutes() * 60):
                return

    _thread = threading.Thread(target=loop, name="autointel-reminders", daemon=True)
    _thread.start()
    print(f"[reminders] automatic reminders ON - checking every {interval_minutes()} minutes")
    return True


def stop() -> None:
    _stop.set()
    if _thread:
        _thread.join(timeout=2)
