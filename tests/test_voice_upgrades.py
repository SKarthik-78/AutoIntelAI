import numpy as np
from voice.speech_to_text import recognise_audio, transcribe
from voice.text_to_speech import piper_speak, speak
from voice.wake_word import StreamingWakeListener


class Rec:
    def __init__(self, whisper=None, google="google text", w_fail=False):
        self.w, self.g, self.f, self.calls = whisper, google, w_fail, []
        if whisper is not None or w_fail:
            self.recognize_whisper = self._w
    def _w(self, audio, **k):
        self.calls.append("whisper")
        if self.f: raise RuntimeError("not installed")
        return self.w
    def recognize_google(self, audio):
        self.calls.append("google"); return self.g


def test_whisper_is_tried_first_and_offline():
    r = Rec(whisper=" battery low ")
    assert recognise_audio(r, b"x") == "battery low" and r.calls == ["whisper"]


def test_falls_back_to_google_when_whisper_missing_or_fails():
    assert recognise_audio(Rec(w_fail=True), b"x") == "google text"
    assert recognise_audio(Rec(), b"x") == "google text"


def test_forced_engines():
    assert recognise_audio(Rec(whisper="w"), b"x", "google") == "google text"
    assert recognise_audio(Rec(w_fail=True), b"x", "whisper") == ""


def test_piper_not_installed_falls_back(monkeypatch):
    monkeypatch.setenv("PIPER_EXE", "nope.exe")
    assert piper_speak("hello") is False
    said = []
    class E:
        def say(self, t): said.append(t)
        def runAndWait(self): pass
    assert speak("hello", engine=E()) and said == ["hello"]


def test_piper_runs_and_plays(tmp_path, monkeypatch):
    exe, model = tmp_path / "p.exe", tmp_path / "m.onnx"
    exe.write_text("x"); model.write_text("x")
    monkeypatch.setenv("PIPER_EXE", str(exe)); monkeypatch.setenv("PIPER_MODEL", str(model))
    ran, played = [], []
    ok = piper_speak("hi", runner=lambda cmd, **k: ran.append((cmd, k["input"])), player=played.append)
    assert ok and ran[0][1] == b"hi" and played


def _frames(n, loud):
    return [np.full(480, 3000 if loud else 0, dtype="int16") for _ in range(n)]


def test_streaming_wake_fires_after_utterance_ends():
    got = []
    s = StreamingWakeListener(lambda clip: "hey autointel check brakes", got.append)
    fired = [s.feed(f) for f in _frames(3, False) + _frames(15, True) + _frames(20, False)]
    assert got == ["check brakes"] and [x for x in fired if x is not None] == ["check brakes"]


def test_streaming_ignores_other_speech_and_noise():
    got = []
    s = StreamingWakeListener(lambda clip: "good morning", got.append)
    for f in _frames(15, True) + _frames(20, False): s.feed(f)
    assert got == []
    s2 = StreamingWakeListener(lambda clip: "hey autointel", got.append)
    for f in _frames(2, True) + _frames(20, False): s2.feed(f)   # too short: a click, not speech
    assert got == []


def test_streaming_acoustic_detector_hook():
    got = []
    s = StreamingWakeListener(lambda c: "", got.append, detector=lambda f: True)
    assert s.feed(_frames(1, False)[0]) == "" and got == [""]
