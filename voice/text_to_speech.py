"""Text-to-speech via pyttsx3; an engine can be injected (used for tests and mocks)."""
from __future__ import annotations

import os
import subprocess
import tempfile


def _piper_paths():
    exe = os.getenv("PIPER_EXE", r"C:\piper\piper.exe")
    model = os.getenv("PIPER_MODEL", r"C:\piper\en_US-lessac-medium.onnx")
    return exe, model


def piper_available() -> bool:
    exe, model = _piper_paths()
    return os.path.isfile(exe) and os.path.isfile(model)


def piper_speak(text: str, runner=subprocess.run, player=None) -> bool:
    """Neural offline voice. Returns False (so pyttsx3 is used) if Piper is not installed."""
    if not text or not piper_available():
        return False
    exe, model = _piper_paths()
    wav = os.path.join(tempfile.gettempdir(), "autointel_tts.wav")
    try:
        runner([exe, "--model", model, "--output_file", wav], input=text.encode("utf-8"),
               check=True, capture_output=True, timeout=60)
        if player is None:
            import winsound
            player = lambda f: winsound.PlaySound(f, winsound.SND_FILENAME)  # noqa: E731
        player(wav)
        return True
    except Exception:
        return False


def speak(text: str, engine=None) -> bool:
    if not text:
        return False
    if engine is None and piper_speak(text):
        return True
    try:
        if engine is None:
            import pyttsx3
            engine = pyttsx3.init()
        engine.say(text)
        engine.runAndWait()
        return True
    except Exception:
        return False


# ---- backward-compatible names used by frontend/dashboard.py and voice/speech_to_speech.py ----
import re as _re


def clean_for_speech(text: str) -> str:
    """Strip markdown symbols so the voice does not read them aloud."""
    return _re.sub(r"\s+", " ", _re.sub(r"[*_`#|]+", " ", str(text or ""))).strip()


def text_to_speech(text: str, *args, **kwargs) -> bool:
    return speak(clean_for_speech(text))
