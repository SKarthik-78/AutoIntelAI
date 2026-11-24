"""Wake word "Hey AutoIntel" detection on transcribed text (works offline once text exists)."""
from __future__ import annotations

import difflib
import re
from typing import Callable, Iterable, Optional

WAKE_PHRASES = ("hey autointel", "hey auto intel", "ok autointel", "hello autointel")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z ]", "", (text or "").lower()).strip()


def detect_wake_word(text: str, phrases: Iterable[str] = WAKE_PHRASES, cutoff: float = 0.8) -> Optional[str]:
    """Return the command spoken after the wake word ("" if only the wake word), or None if absent."""
    t = _norm(text)
    if not t:
        return None
    words = t.split()
    for phrase in phrases:
        n = len(phrase.split())
        for i in range(0, max(len(words) - n + 1, 0)):
            chunk = " ".join(words[i:i + n])
            if difflib.SequenceMatcher(None, chunk, phrase).ratio() >= cutoff:
                return " ".join(words[i + n:])
    return None


class WakeWordListener:
    """Calls listen_fn repeatedly; when the wake word is heard, calls on_wake(command)."""

    def __init__(self, listen_fn: Callable[[], str], on_wake: Callable[[str], object]):
        self.listen_fn, self.on_wake, self._stop = listen_fn, on_wake, False

    def stop(self) -> None:
        self._stop = True

    def run(self, max_cycles: Optional[int] = None) -> int:
        wakes = cycles = 0
        while not self._stop and (max_cycles is None or cycles < max_cycles):
            cycles += 1
            cmd = detect_wake_word(self.listen_fn())
            if cmd is not None:
                wakes += 1
                self.on_wake(cmd)
        return wakes


# ---- backward-compatible names used by frontend/pyside_dashboard.py ----
def split_wake_word(text: str):
    """Return (heard_wake_word, command)."""
    cmd = detect_wake_word(text)
    return (cmd is not None, cmd or "")


class VoiceLoop:
    """Background hands-free loop: wake word -> command -> reply. Callbacks run on the worker thread."""

    def __init__(self, on_state=None, on_heard=None, on_reply=None, listen_fn=None, speak_fn=None, command_fn=None):
        self.on_state = on_state or (lambda *_: None)
        self.on_heard = on_heard or (lambda *_: None)
        self.on_reply = on_reply or (lambda *_: None)
        self._listen, self._speak, self._command = listen_fn, speak_fn, command_fn
        self._stop = False
        self._thread = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _deps(self):
        if self._listen is None:
            from .speech_to_text import transcribe
            self._listen = transcribe
        if self._speak is None:
            from .text_to_speech import speak
            self._speak = speak
        if self._command is None:
            from backend.voice import execute_command
            self._command = execute_command

    def step(self) -> bool:
        """One cycle. Returns True when a command was handled."""
        self._deps()
        self.on_state("listening")
        heard = self._listen()
        if not heard:
            return False
        self.on_heard(heard)
        cmd = detect_wake_word(heard)
        if cmd is None:
            return False
        if not cmd:
            self.on_state("wake")
            self._speak("Yes?")
            cmd = self._listen()
            if not cmd:
                return False
            self.on_heard(cmd)
        reply = self._command(cmd)
        self.on_state("speaking")
        self.on_reply(reply)
        self._speak(reply)
        return True

    def _run(self):
        try:
            while not self._stop:
                self.step()
        except Exception as exc:  # never crash the host app
            self.on_state(f"error: {exc}")
        finally:
            self.on_state("stopped")

    def start(self):
        import threading
        if self.running:
            return
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True


# ---- real-time streaming wake word ----------------------------------------------------------
class StreamingWakeListener:
    """Streams microphone frames (30 ms) and reacts the moment a short utterance ends.

    A cheap energy detector finds speech start/end on every frame, so only a short clip is ever
    transcribed (no long recording buffer) and the trigger fires about 0.4 s after you stop speaking.
    Optional: pass `detector` (e.g. an openWakeWord/Porcupine wrapper returning True per frame) to
    trigger on the acoustic model directly.
    """

    def __init__(self, transcribe_clip, on_wake, rate=16000, frame_ms=30, threshold=500.0,
                 end_silence_ms=400, min_speech_ms=300, max_speech_ms=4000, detector=None):
        self.transcribe_clip, self.on_wake, self.detector = transcribe_clip, on_wake, detector
        self.rate, self.frame_ms, self.threshold = rate, frame_ms, threshold
        self._end_frames = max(1, end_silence_ms // frame_ms)
        self._min_frames = max(1, min_speech_ms // frame_ms)
        self._max_frames = max(1, max_speech_ms // frame_ms)
        self._clip, self._silent, self._active, self.stopped = [], 0, False, False
        self._speech = 0

    @staticmethod
    def _rms(frame) -> float:
        import numpy as np
        a = np.asarray(frame, dtype="float64")
        return float(np.sqrt(np.mean(a * a))) if a.size else 0.0

    def feed(self, frame):
        """Process one frame. Returns the command text when the wake word fired, else None."""
        if self.detector is not None and self.detector(frame):
            self.on_wake("")
            return ""
        loud = self._rms(frame) >= self.threshold
        if loud:
            self._active, self._silent = True, 0
            self._speech += 1
            self._clip.append(frame)
        elif self._active:
            self._silent += 1
            self._clip.append(frame)
        if self._active and (self._silent >= self._end_frames or len(self._clip) >= self._max_frames):
            clip, speech = self._clip, self._speech
            self._clip, self._active, self._silent, self._speech = [], False, 0, 0
            if speech >= self._min_frames:
                cmd = detect_wake_word(self.transcribe_clip(clip))
                if cmd is not None:
                    self.on_wake(cmd)
                    return cmd
        return None

    def stop(self):
        self.stopped = True

    def run_microphone(self):  # pragma: no cover - needs a real microphone
        import sounddevice as sd
        block = int(self.rate * self.frame_ms / 1000)
        with sd.InputStream(samplerate=self.rate, channels=1, dtype="int16", blocksize=block) as stream:
            while not self.stopped:
                data, _ = stream.read(block)
                self.feed(data[:, 0])
