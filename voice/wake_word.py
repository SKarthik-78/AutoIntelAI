"""
voice/wake_word.py - hands-free voice assistant loop.

Say "Hey AutoIntel" (or just "AutoIntel") followed by a command, e.g.
    "Hey AutoIntel, show battery"        -> runs the command straight away
    "Hey AutoIntel"  ... "why is my engine overheating"  -> asks "Yes?" and waits

Commands are matched first by backend.voice.execute_command (navigation words);
anything else is sent to the AI assistant (backend.chatbot.ask_ai) so the
voice user gets the same tiered answers as the chat box.

Error recovery: the loop never dies on a bad microphone, a dropped network or
silence.  Failures are counted; the pause between retries grows (1 s, 2 s, 4 s
... up to 30 s) and resets after the first success.  After `max_errors` hard
failures in a row it stops by itself and reports why.

Everything hardware-related is injected (listen_fn, speak_fn, handler) so the
loop is unit-testable without a microphone.
"""
from __future__ import annotations

import re
import threading
from typing import Callable, Optional, Tuple

WAKE_WORDS = ("hey autointel", "hi autointel", "ok autointel", "okay autointel", "autointel", "auto intel")
STOP_PHRASES = ("stop listening", "stop voice", "go to sleep", "goodbye")

# listen_fn() -> (text, status); status: ok | silence | unclear | offline | error
ListenFn = Callable[[], Tuple[str, str]]


def split_wake_word(heard: str) -> Tuple[bool, str]:
    """(woke, rest): did `heard` start with / contain a wake word and what follows it."""
    text = re.sub(r"[^a-z0-9 ]+", " ", (heard or "").lower())
    text = re.sub(r"\s+", " ", text).strip()
    for w in sorted(WAKE_WORDS, key=len, reverse=True):
        i = text.find(w)
        if i != -1:
            return True, text[i + len(w):].strip()
    return False, ""


def default_handler(command: str) -> str:
    """Navigation phrase -> short reply, otherwise ask the AI assistant."""
    from backend.voice import execute_command

    reply = execute_command(command)
    if reply and reply != "Command not recognized.":
        return reply
    try:
        from backend.chatbot import ask_ai

        return ask_ai(command) or "Sorry, I have no answer for that."
    except Exception as exc:
        return f"The AI assistant is unavailable right now ({exc})."


class VoiceLoop:
    def __init__(self, listen_fn: Optional[ListenFn] = None, speak_fn: Optional[Callable[[str], object]] = None,
                 handler: Optional[Callable[[str], str]] = None,
                 on_state: Optional[Callable[[str], object]] = None,
                 on_heard: Optional[Callable[[str], object]] = None,
                 on_reply: Optional[Callable[[str, str], object]] = None,
                 max_errors: int = 5, base_delay: float = 1.0, max_delay: float = 30.0,
                 sleep_fn: Optional[Callable[[float], object]] = None) -> None:
        if listen_fn is None:
            from voice.speech_to_text import listen_checked
            listen_fn = lambda: listen_checked(timeout=5, phrase_limit=12)  # noqa: E731
        if speak_fn is None:
            from voice.text_to_speech import text_to_speech
            speak_fn = text_to_speech
        self.listen_fn = listen_fn
        self.speak_fn = speak_fn
        self.handler = handler or default_handler
        self.on_state = on_state or (lambda s: None)
        self.on_heard = on_heard or (lambda s: None)
        self.on_reply = on_reply or (lambda c, r: None)
        self.max_errors = max_errors
        self.base_delay = base_delay
        self.max_delay = max_delay
        self._stop = threading.Event()
        self._sleep = sleep_fn or (lambda sec: self._stop.wait(sec))
        self.error_streak = 0
        self.stop_reason = ""

    def stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return not self._stop.is_set()

    def _backoff(self) -> float:
        return min(self.max_delay, self.base_delay * (2 ** max(0, self.error_streak - 1)))

    def _say(self, text: str) -> None:
        try:
            self.speak_fn(text)
        except Exception:
            pass                     # a broken speaker must never stop the loop

    def step(self) -> None:
        """One listen -> (wake word) -> (command) -> reply cycle."""
        self.on_state("listening for wake word")
        text, status = self.listen_fn()
        if status in ("offline", "error"):
            self.error_streak += 1
            self.on_state(f"recovering ({status}, retry {self.error_streak}/{self.max_errors})")
            if self.error_streak >= self.max_errors:
                self.stop_reason = ("No microphone or speech package available." if status == "error"
                                    else "Speech service unreachable (check your internet connection).")
                self._stop.set()
                return
            self._sleep(self._backoff())
            return
        self.error_streak = 0
        if status != "ok" or not text:
            return                   # silence / unclear: just listen again
        self.on_heard(text)
        woke, rest = split_wake_word(text)
        if not woke:
            return
        if not rest:
            self.on_state("wake word heard - say your command")
            self._say("Yes?")
            text, status = self.listen_fn()
            if status != "ok" or not text:
                self._say("I did not catch that.")
                return
            self.on_heard(text)
            rest = text
        self._run_command(rest)

    def _run_command(self, command: str) -> None:
        low = command.lower()
        if any(p in low for p in STOP_PHRASES):
            self._say("Voice assistant stopped.")
            self.stop_reason = "stopped by voice"
            self._stop.set()
            self.on_state("stopped by voice")
            return
        self.on_state("thinking")
        try:
            reply = self.handler(command)
        except Exception as exc:
            reply = f"Sorry, that command failed ({exc})."
        self.on_reply(command, reply)
        self._say(reply)

    def run(self) -> str:
        """Blocking loop; returns the reason it stopped."""
        self._stop.clear()
        self.error_streak = 0
        self.stop_reason = ""
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as exc:
                self.error_streak += 1
                self.on_state(f"recovering ({exc})")
                if self.error_streak >= self.max_errors:
                    self.stop_reason = f"Too many errors: {exc}"
                    break
                self._sleep(self._backoff())
        return self.stop_reason or "stopped"
