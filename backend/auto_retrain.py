"""
backend/auto_retrain.py
AutoIntel AI - AUTOMATIC model re-training check (the scheduled trigger for backend/retrain.py).

Every RETRAIN_CHECK_MINUTES the loop looks at the saved state; when RETRAIN_DAYS have passed since the last run it
(1) runs the drift check (backend/drift.py: PSI + KS test) and, if the data has drifted (or RETRAIN_ONLY_ON_DRIFT=0),
(2) re-trains with backend/retrain.py. By default this is a PREVIEW (nothing is replaced): a person approves the new
model in the admin page. Only with RETRAIN_APPLY=1 is a better model promoted automatically (old files are backed up
to model/versions/ by retrain.py, and the running model is hot-reloaded).

* Off by default. Switch on in .env:   RETRAIN_AUTO=1
* RETRAIN_DAYS=7             days between two runs
* RETRAIN_CHECK_MINUTES=360  how often the loop wakes up to see if a run is due (min 5)
* RETRAIN_ONLY_ON_DRIFT=1    1 = retrain only when the drift check recommends it; 0 = retrain every run
* RETRAIN_APPLY=0            1 = promote a better model automatically; 0 = preview only (admin approves)

The last run is kept in model/auto_retrain_state.json, so restarting the server never causes an extra run.
run_once() never raises; a failure is recorded in the state file instead.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Optional

STATE_FILE = Path(__file__).resolve().parent.parent / "model" / "auto_retrain_state.json"
_lock = threading.Lock()
_stop = threading.Event()
_thread: Optional[threading.Thread] = None


# ---------------------------------------------------------- settings
def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


def _int_env(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default)).strip()))
    except ValueError:
        return default


def enabled() -> bool:
    return _flag("RETRAIN_AUTO", "0")


def interval_days() -> int:
    return _int_env("RETRAIN_DAYS", 7, 1)


def check_minutes() -> int:
    return _int_env("RETRAIN_CHECK_MINUTES", 360, 5)


def only_on_drift() -> bool:
    return _flag("RETRAIN_ONLY_ON_DRIFT", "1")


def apply_new_model() -> bool:
    return _flag("RETRAIN_APPLY", "0")


# ---------------------------------------------------------- state
def load_state(path: Optional[Path] = None) -> Dict[str, Any]:
    try:
        data = json.loads(Path(path or STATE_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(state: Dict[str, Any], path: Optional[Path] = None) -> None:
    path = Path(path or STATE_FILE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=2, default=str), encoding="utf-8")
    except OSError:
        pass


def is_due(state: Dict[str, Any], now: Optional[datetime] = None, days: Optional[int] = None) -> bool:
    now = now or datetime.now()
    last = state.get("last_run")
    if not last:
        return True
    try:
        return now - datetime.fromisoformat(str(last)) >= timedelta(days=days or interval_days())
    except ValueError:
        return True


# ---------------------------------------------------------- the job
def run_once(drift_fn: Optional[Callable[[], Dict[str, Any]]] = None,
             retrain_fn: Optional[Callable[..., Dict[str, Any]]] = None,
             reload_fn: Optional[Callable[[], Any]] = None,
             now: Optional[datetime] = None,
             state_path: Optional[Path] = None,
             force: bool = False) -> Dict[str, Any]:
    """One check. Returns what happened; never raises. force=True ignores the schedule and the drift gate."""
    now = now or datetime.now()
    with _lock:
        state = load_state(state_path)
        if not force and not is_due(state, now):
            return {"ran": False, "reason": "not due yet", "next_after_days": interval_days()}
        try:
            if drift_fn is None:
                from backend import drift
                drift_fn = drift.drift_report
            drift_result = drift_fn() or {}
            recommended = bool(drift_result.get("retrain_recommended"))
            state.update({"last_check": now.isoformat(timespec="seconds"),
                          "drift_status": drift_result.get("status"), "drift_recommended": recommended})
            if only_on_drift() and not recommended and not force:
                state["last_run"] = now.isoformat(timespec="seconds")
                state.update({"last_result": "no drift - model kept", "error": None})
                save_state(state, state_path)
                return {"ran": False, "reason": "no drift", "drift": drift_result.get("status")}
            if retrain_fn is None:
                from backend import retrain
                retrain_fn = retrain.retrain
            apply = apply_new_model()
            report = retrain_fn(None, apply) or {}
            promoted = bool(report.get("promoted"))
            if promoted:
                if reload_fn is None:
                    try:
                        from backend import prediction
                        reload_fn = prediction.reload_model
                    except Exception:
                        reload_fn = None
                if reload_fn:
                    reload_fn()
            state.update({"last_run": now.isoformat(timespec="seconds"), "applied": apply, "promoted": promoted,
                          "last_result": "promoted a better model" if promoted else
                                         ("candidate trained - waiting for admin approval" if not apply
                                          else "candidate was not better - model kept"),
                          "error": None})
            save_state(state, state_path)
            return {"ran": True, "applied": apply, "promoted": promoted, "report": report}
        except Exception as exc:  # recorded, never raised
            state.update({"last_check": now.isoformat(timespec="seconds"), "error": f"{type(exc).__name__}: {exc}"})
            save_state(state, state_path)
            return {"ran": False, "error": state["error"]}


def status(state_path: Optional[Path] = None) -> Dict[str, Any]:
    state = load_state(state_path)
    return {"enabled": enabled(), "interval_days": interval_days(), "check_minutes": check_minutes(),
            "only_on_drift": only_on_drift(), "apply_automatically": apply_new_model(),
            "due_now": is_due(state), "state": state}


# ---------------------------------------------------------- background loop
def _loop() -> None:
    while not _stop.is_set():
        try:
            run_once()
        except Exception:
            pass
        _stop.wait(check_minutes() * 60)


def start() -> bool:
    """Called when the API starts; does nothing unless RETRAIN_AUTO=1."""
    global _thread
    if not enabled() or (_thread is not None and _thread.is_alive()):
        return False
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="auto-retrain", daemon=True)
    _thread.start()
    return True


def stop() -> None:
    _stop.set()
