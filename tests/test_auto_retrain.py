"""Automatic retraining trigger: schedule, drift gate, preview vs promote, failure handling (all with fakes)."""
from datetime import datetime, timedelta

from backend import auto_retrain as ar

NOW = datetime(2026, 12, 4, 10, 0, 0)


def _env(monkeypatch, **kw):
    for k in ("RETRAIN_AUTO", "RETRAIN_DAYS", "RETRAIN_ONLY_ON_DRIFT", "RETRAIN_APPLY"):
        monkeypatch.delenv(k, raising=False)
    for k, v in kw.items():
        monkeypatch.setenv(k, v)


def test_off_by_default_and_start_does_nothing(monkeypatch):
    _env(monkeypatch)
    assert ar.enabled() is False
    assert ar.start() is False


def test_no_drift_keeps_model_and_records_run(monkeypatch, tmp_path):
    _env(monkeypatch)
    calls = []
    out = ar.run_once(lambda: {"status": "stable", "retrain_recommended": False},
                      lambda *a: calls.append(a) or {}, now=NOW, state_path=tmp_path / "s.json")
    assert out["ran"] is False and out["reason"] == "no drift" and not calls
    assert ar.load_state(tmp_path / "s.json")["last_result"] == "no drift - model kept"


def test_drift_trains_a_preview_without_applying(monkeypatch, tmp_path):
    _env(monkeypatch)
    seen = []
    out = ar.run_once(lambda: {"status": "drift", "retrain_recommended": True},
                      lambda csv, apply: seen.append(apply) or {"promoted": False},
                      now=NOW, state_path=tmp_path / "s.json")
    assert out["ran"] is True and out["applied"] is False and seen == [False]
    assert "approval" in ar.load_state(tmp_path / "s.json")["last_result"]


def test_apply_promotes_and_reloads(monkeypatch, tmp_path):
    _env(monkeypatch, RETRAIN_APPLY="1")
    reloaded = []
    out = ar.run_once(lambda: {"retrain_recommended": True}, lambda csv, apply: {"promoted": apply},
                      lambda: reloaded.append(1), now=NOW, state_path=tmp_path / "s.json")
    assert out["promoted"] is True and reloaded == [1]


def test_not_due_is_skipped_until_the_interval_passes(monkeypatch, tmp_path):
    _env(monkeypatch, RETRAIN_ONLY_ON_DRIFT="0", RETRAIN_DAYS="7")
    path = tmp_path / "s.json"
    runs = []
    fn = lambda csv, apply: runs.append(1) or {"promoted": False}  # noqa: E731
    assert ar.run_once(lambda: {}, fn, now=NOW, state_path=path)["ran"] is True
    assert ar.run_once(lambda: {}, fn, now=NOW + timedelta(days=3), state_path=path)["reason"] == "not due yet"
    assert ar.run_once(lambda: {}, fn, now=NOW + timedelta(days=8), state_path=path)["ran"] is True
    assert len(runs) == 2


def test_force_ignores_schedule_and_drift_gate(monkeypatch, tmp_path):
    _env(monkeypatch)
    path = tmp_path / "s.json"
    ar.save_state({"last_run": NOW.isoformat()}, path)
    out = ar.run_once(lambda: {"retrain_recommended": False}, lambda c, a: {"promoted": False},
                      now=NOW, state_path=path, force=True)
    assert out["ran"] is True


def test_failures_are_recorded_not_raised(monkeypatch, tmp_path):
    _env(monkeypatch)
    def boom():
        raise RuntimeError("db locked")
    out = ar.run_once(boom, lambda c, a: {}, now=NOW, state_path=tmp_path / "s.json")
    assert out["ran"] is False and "db locked" in out["error"]
    assert "db locked" in ar.load_state(tmp_path / "s.json")["error"]


def test_status_reports_settings(monkeypatch, tmp_path):
    _env(monkeypatch, RETRAIN_AUTO="1", RETRAIN_DAYS="14")
    s = ar.status(tmp_path / "none.json")
    assert s["enabled"] is True and s["interval_days"] == 14 and s["due_now"] is True
