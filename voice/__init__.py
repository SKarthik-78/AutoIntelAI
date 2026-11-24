"""Voice package: wake word, speech-to-text, text-to-speech and a hands-free loop."""
from .text_to_speech import speak
from .speech_to_text import transcribe
from .wake_word import detect_wake_word, WakeWordListener, VoiceLoop

__all__ = ["speak", "transcribe", "detect_wake_word", "WakeWordListener", "voice_session", "VoiceLoop"]


def voice_session(listen_fn=None, speak_fn=None, command_fn=None) -> str:
    """One hands-free turn: listen -> run command -> speak the reply. All parts injectable."""
    if command_fn is None:
        from backend.voice import execute_command as command_fn
    heard = (listen_fn or transcribe)()
    if not heard:
        (speak_fn or speak)("Sorry, I could not hear you.")
        return ""
    reply = command_fn(heard)
    (speak_fn or speak)(reply)
    return reply
