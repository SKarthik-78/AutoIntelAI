"""Settings panel for the PySide6 desktop app (theme, voice engine, wake word, language, data location).

The pure helpers (load_settings / save_settings / voice_engine_name) work without Qt, so they can be
tested anywhere. SettingsDialog is only defined when PySide6 is installed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_FILE = ROOT / "data" / "desktop_settings.json"
LANGUAGES = ["English", "Hindi", "Telugu", "Tamil", "Kannada", "Marathi"]
DEFAULTS = {"language": "English", "wake_word": True}


def load_settings(path: Path | None = None) -> dict:
    path = Path(path or SETTINGS_FILE)
    data = dict(DEFAULTS)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            data.update({k: saved[k] for k in DEFAULTS if k in saved})
    except Exception:
        pass
    if data["language"] not in LANGUAGES:
        data["language"] = DEFAULTS["language"]
    data["wake_word"] = bool(data["wake_word"])
    return data


def save_settings(values: dict, path: Path | None = None) -> bool:
    path = Path(path or SETTINGS_FILE)
    clean = dict(DEFAULTS)
    clean.update({k: values[k] for k in DEFAULTS if k in values})
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(clean, indent=2), encoding="utf-8")
        return True
    except OSError:
        return False


def voice_engine_name() -> str:
    """Which text-to-speech engine will be used right now."""
    exe = os.getenv("PIPER_EXE", r"C:\piper\piper.exe")
    model = os.getenv("PIPER_MODEL", r"C:\piper\en_US-lessac-medium.onnx")
    if os.path.isfile(exe) and os.path.isfile(model):
        return "Piper (neural, offline)"
    try:
        import pyttsx3  # noqa: F401
        return "pyttsx3 (offline)"
    except Exception:
        return "none installed"


try:
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                                   QPushButton, QVBoxLayout)

    class SettingsDialog(QDialog):
        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self.setWindowTitle("Settings")
            self.setMinimumWidth(420)
            self._parent_window = parent
            current = load_settings()

            form = QFormLayout()
            self.theme_button = QPushButton()
            self._refresh_theme_text()
            self.theme_button.clicked.connect(self._toggle_theme)
            form.addRow("Theme", self.theme_button)

            self.language = QComboBox()
            self.language.addItems(LANGUAGES)
            self.language.setCurrentText(current["language"])
            form.addRow("Assistant language", self.language)

            self.wake = QCheckBox('Listen for "Hey AutoIntel" when voice is on')
            self.wake.setChecked(current["wake_word"])
            form.addRow("Wake word", self.wake)

            form.addRow("Voice engine", QLabel(voice_engine_name()))
            form.addRow("Data file", QLabel(str(ROOT / "autointel.db")))

            note = QLabel("Admin analytics, the service-centre map and model retraining are in the web app.")
            note.setWordWrap(True)

            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
            buttons.accepted.connect(self._save)
            buttons.rejected.connect(self.reject)

            layout = QVBoxLayout(self)
            layout.addLayout(form)
            layout.addWidget(note)
            layout.addWidget(buttons)

        def _refresh_theme_text(self) -> None:
            light = bool(getattr(self._parent_window, "_light", False))
            self.theme_button.setText("Light (click for dark)" if light else "Dark (click for light)")

        def _toggle_theme(self) -> None:
            toggle = getattr(self._parent_window, "toggle_theme", None)
            if callable(toggle):
                toggle()
            self._refresh_theme_text()

        def _save(self) -> None:
            save_settings({"language": self.language.currentText(), "wake_word": self.wake.isChecked()})
            self.accept()
except Exception:  # PySide6 not installed
    SettingsDialog = None  # type: ignore[assignment,misc]
