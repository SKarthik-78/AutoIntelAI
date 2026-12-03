"""
voice/text_to_speech.py - speak text aloud with pyttsx3 (offline).

text_to_speech() raises RuntimeError when no speech engine is available, so
frontend/dashboard.py can fall back to its own engine instead of silently
doing nothing.
"""
from __future__ import annotations

import re
import threading

try:
    import pyttsx3
except Exception:
    pyttsx3 = None

_lock = threading.Lock()


def clean_for_speech(text: str) -> str:
    """Drop markdown symbols / emoji so the voice does not read them out."""
    text = str(text or "").replace("<", " below ").replace(">", " above ")
    text = re.sub(r"[*_`#|]+", " ", text)
    text = re.sub(r"[^\w\s.,;:!?%()\-/'ऀ-ॿఀ-౿]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def text_to_speech(text: str, rate: int = 170, volume: float = 1.0) -> None:
    spoken = clean_for_speech(text)
    if not spoken:
        return
    if pyttsx3 is None:
        raise RuntimeError("pyttsx3 is not installed")
    with _lock:
        try:
            engine = pyttsx3.init()
            engine.setProperty("rate", rate)
            engine.setProperty("volume", volume)
            engine.say(spoken[:1500])
            engine.runAndWait()
        except Exception as exc:
            raise RuntimeError(f"speech engine unavailable: {exc}") from exc


if __name__ == "__main__":
    text_to_speech("AutoIntel AI voice output is working.")
