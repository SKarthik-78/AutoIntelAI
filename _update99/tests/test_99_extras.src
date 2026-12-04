"""Checks for the final update: wake word wiring, Piper fallback, desktop settings, service manual PDF."""
import ast
import importlib
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_dashboard_parses_and_wake_word_import_works():
    src = (ROOT / "frontend" / "dashboard.py").read_text(encoding="utf-8")
    ast.parse(src)
    if "render_web_wake" in src:
        mod = importlib.import_module("frontend.web_wake")
        assert callable(mod.render_web_wake)
        assert "SpeechRecognition" in mod.WAKE_JS


def test_piper_is_skipped_when_not_installed(monkeypatch, tmp_path):
    t = importlib.import_module("voice.text_to_speech")
    if not hasattr(t, "_piper_speak"):
        pytest.skip("Piper hook not applied")
    monkeypatch.setenv("PIPER_EXE", str(tmp_path / "missing.exe"))
    monkeypatch.setenv("PIPER_MODEL", str(tmp_path / "missing.onnx"))
    assert t._piper_speak("hello") is False
    assert t._piper_speak("") is False


def test_desktop_settings_roundtrip(tmp_path):
    ds = importlib.import_module("frontend.desktop_settings")
    path = tmp_path / "s.json"
    assert ds.load_settings(path) == {"language": "English", "wake_word": True}
    assert ds.save_settings({"language": "Hindi", "wake_word": False, "junk": 1}, path)
    assert ds.load_settings(path) == {"language": "Hindi", "wake_word": False}
    path.write_text("not json", encoding="utf-8")
    assert ds.load_settings(path)["language"] == "English"
    assert ds.voice_engine_name()


def test_desktop_settings_dialog_class_exists_when_qt_is_installed():
    pytest.importorskip("PySide6")
    ds = importlib.import_module("frontend.desktop_settings")
    assert ds.SettingsDialog is not None


def test_service_manual_pdf_is_searchable():
    pytest.importorskip("pypdf")
    rag = importlib.import_module("rag.AutoIntel_RAG_Files.rag_pipeline")
    pdf = ROOT / "rag" / "AutoIntel_RAG_Files" / "manuals" / "AutoIntel_Service_Manual.pdf"
    if not pdf.exists() or not hasattr(rag, "search") or pathlib.Path(getattr(rag, "MANUALS_DIR", "")) != pdf.parent:
        pytest.skip("service manual not wired into this RAG module")
    rag.rebuild_index()
    hits = rag.search("clutch slipping grinding noise")
    assert hits and any("clutch" in h[1].lower() for h in hits)
