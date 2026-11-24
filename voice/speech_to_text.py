"""Speech-to-text with the speech_recognition package; recognizer/microphone can be injected."""
from __future__ import annotations

import os


def recognise_audio(recognizer, audio, engine: str | None = None) -> str:
    """Offline Whisper first (no internet), Google as a fallback. engine: auto | whisper | google."""
    engine = (engine or os.getenv("STT_ENGINE", "auto")).lower()
    model = os.getenv("WHISPER_MODEL", "base")
    if engine in ("auto", "whisper") and hasattr(recognizer, "recognize_whisper"):
        try:
            text = str(recognizer.recognize_whisper(audio, model=model, language="english")).strip()
            if text:
                return text
        except Exception:
            if engine == "whisper":
                return ""
    if engine in ("auto", "google"):
        return str(recognizer.recognize_google(audio)).strip()
    return ""


def transcribe(recognizer=None, microphone=None, timeout: int = 10, phrase_limit: int = 15) -> str:
    try:
        if recognizer is None or microphone is None:
            import speech_recognition as sr
            recognizer = recognizer or sr.Recognizer()
            microphone = microphone or sr.Microphone()
        with microphone as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.5)
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        return recognise_audio(recognizer, audio)
    except Exception:
        # timeout, unintelligible audio, no microphone, no internet: all return "" instead of crashing
        return ""


# ---- backward-compatible names used by frontend/dashboard.py and voice/speech_to_speech.py ----
def listen(*args, **kwargs) -> str:
    return transcribe()


def listen_checked(*args, **kwargs) -> str:
    return transcribe()


def listen_streaming(*args, **kwargs):
    text = transcribe()
    if text:
        yield text
