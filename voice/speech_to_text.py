"""
voice/speech_to_text.py - microphone -> text using SpeechRecognition (Google web API).

listen() returns the recognised text, or "" when nothing was understood or the
microphone / package is unavailable. It never raises, so callers can fall back.
"""
from __future__ import annotations

from typing import Any

try:
    import speech_recognition as sr
except Exception:  # package missing or broken
    sr = None


# --- ambient-noise handling -------------------------------------------------
# The recogniser keeps adapting its energy threshold to the room (so fan / traffic noise is not mistaken
# for speech), uses a short pause threshold for low latency, and calibrates once per recogniser.
CALIBRATION_SECONDS = 0.5
PAUSE_THRESHOLD = 0.6          # seconds of silence that end a phrase (library default is 0.8)
NON_SPEAKING_DURATION = 0.4
MIN_ENERGY_THRESHOLD = 300     # never go below this, or hiss triggers recording


def make_recognizer() -> Any:
    """A Recognizer tuned for noisy rooms and quick end-of-phrase detection (None if the package is missing)."""
    if sr is None:
        return None
    recognizer = sr.Recognizer()
    recognizer.dynamic_energy_threshold = True
    recognizer.dynamic_energy_adjustment_damping = 0.15
    recognizer.dynamic_energy_ratio = 1.5
    recognizer.pause_threshold = PAUSE_THRESHOLD
    recognizer.non_speaking_duration = NON_SPEAKING_DURATION
    recognizer.energy_threshold = MIN_ENERGY_THRESHOLD
    return recognizer


def calibrate(recognizer: Any, source: Any, seconds: float = CALIBRATION_SECONDS) -> float:
    """Measure room noise and set the speech threshold above it. Returns the final energy threshold."""
    try:
        recognizer.adjust_for_ambient_noise(source, duration=seconds)
    except Exception:
        pass
    if getattr(recognizer, "energy_threshold", 0) < MIN_ENERGY_THRESHOLD:
        recognizer.energy_threshold = MIN_ENERGY_THRESHOLD
    return float(recognizer.energy_threshold)


def listen_streaming(on_text: Any, language: str = "en-IN", phrase_limit: int = 12) -> Any:
    """Low-latency continuous listening: audio is captured on a background thread and each phrase is
    sent to on_text(text) as soon as the speaker pauses, without blocking the caller.

    Returns a stop() function (call it with wait_for_stop=False semantics), or None if no microphone.
    """
    if sr is None:
        return None
    try:
        recognizer = make_recognizer()
        microphone = sr.Microphone()
        with microphone as source:
            calibrate(recognizer, source)

        def _callback(rec: Any, audio: Any) -> None:
            text = transcribe_audio(audio, language)
            if text:
                try:
                    on_text(text)
                except Exception:
                    pass

        return recognizer.listen_in_background(microphone, _callback, phrase_time_limit=phrase_limit)
    except Exception:
        return None


def is_available() -> bool:
    if sr is None:
        return False
    try:
        sr.Microphone.list_microphone_names()
        return True
    except Exception:
        return False


def transcribe_audio(audio: Any, language: str = "en-IN") -> str:
    """Convert an AudioData object (from speech_recognition) to text."""
    if sr is None:
        return ""
    try:
        return str(sr.Recognizer().recognize_google(audio, language=language)).strip()
    except Exception:
        return ""


def listen(language: str = "en-IN", timeout: int = 8, phrase_limit: int = 15) -> str:
    if sr is None:
        return ""
    try:
        recognizer = make_recognizer()
        with sr.Microphone() as source:
            calibrate(recognizer, source, 0.6)
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        return transcribe_audio(audio, language)
    except Exception:  # timeout, no microphone, no PyAudio ...
        return ""


def listen_checked(language: str = "en-IN", timeout: int = 5, phrase_limit: int = 12) -> tuple[str, str]:
    """Like listen() but says WHY nothing came back, so a loop can recover sensibly.

    status: "ok" | "silence" (nobody spoke) | "unclear" (speech not understood)
            | "offline" (recognition service unreachable) | "error" (no microphone / package)
    """
    if sr is None:
        return "", "error"
    try:
        recognizer = make_recognizer()
        with sr.Microphone() as source:
            calibrate(recognizer, source, 0.4)
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
    except sr.WaitTimeoutError:
        return "", "silence"
    except Exception:
        return "", "error"
    try:
        return str(recognizer.recognize_google(audio, language=language)).strip(), "ok"
    except sr.UnknownValueError:
        return "", "unclear"
    except sr.RequestError:
        return "", "offline"
    except Exception:
        return "", "error"


if __name__ == "__main__":
    print("Say something...")
    print("Heard:", listen() or "(nothing)")
