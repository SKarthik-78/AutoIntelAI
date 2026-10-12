"""
backend/voice.py
AutoIntel AI - Voice Assistant
"""

from typing import Any, cast

try:
    import speech_recognition as sr
except ImportError:
    sr = None

try:
    import pyttsx3
except ImportError:
    pyttsx3 = None

if pyttsx3 is not None:
    try:
        engine: Any = pyttsx3.init()
        engine.setProperty("rate", 170)
        engine.setProperty("volume", 1.0)
        voices: list[Any] = list(cast(Any, engine.getProperty("voices")) or [])

        if voices:
            first_voice = voices[0]
            voice_id = getattr(first_voice, "id", None)
            if voice_id:
                engine.setProperty("voice", voice_id)
    except Exception:
        engine = None
else:
    engine = None


def speak(text: str) -> None:
    if not text or engine is None:
        return
    try:
        engine.say(text)
        engine.runAndWait()
    except Exception:
        pass


def listen() -> str:
    if sr is None:
        print("speech_recognition package is not installed.")
        return ""

    recognizer: Any = sr.Recognizer()

    try:
        with sr.Microphone() as source:
            print("Listening...")
            recognizer.adjust_for_ambient_noise(source, duration=1)
            audio = recognizer.listen(
                source,
                timeout=10,
                phrase_time_limit=15,
            )

        recognize_google = getattr(recognizer, "recognize_google", None)
        if recognize_google is None:
            print("Speech recognition method is unavailable.")
            return ""

        text = str(recognize_google(audio)).strip()
        print(f"You said: {text}")
        return text

    except sr.WaitTimeoutError:
        print("Listening timed out.")
        return ""
    except sr.UnknownValueError:
        print("Could not understand the audio.")
        return ""
    except sr.RequestError as exc:
        print(f"Speech recognition error: {exc}")
        return ""
    except OSError as exc:
        print(f"Microphone error: {exc}")
        return ""
    except Exception as exc:
        print(f"Voice input error: {exc}")
        return ""


_COMMANDS = (
    (("book service", "book a service", "service booking", "book"), "Opening booking page."),
    (("battery",), "Showing battery health."),
    (("engine", "temperature"), "Showing engine status."),
    (("tyre", "tire"), "Showing tyre pressure."),
    (("brake",), "Showing brake wear."),
    (("risk", "diagnosis", "diagnose"), "Opening AI Diagnosis."),
    (("alert", "notification"), "Opening alerts."),
    (("analytics", "chart", "report"), "Opening analytics."),
    (("help", "what can you do"), "You can say: battery, engine, tyre, brake, risk, alerts, book service, analytics or exit."),
    (("exit", "quit", "close"), "Closing AutoIntel AI."),
)


def execute_command(command: str) -> str:
    """Map a spoken phrase to a short reply; the first matching keyword group wins."""
    command = (command or "").lower().strip()
    if not command:
        return "Command not recognized."
    for words, reply in _COMMANDS:
        if any(w in command for w in words):
            return reply
    return "Command not recognized."


def speech_to_speech() -> str:
    command = listen()

    if not command:
        speak("Sorry, I could not hear you.")
        return ""

    response = execute_command(command)
    speak(response)
    return response


if __name__ == "__main__":
    print("AutoIntel AI Voice Assistant")
    speech_to_speech()