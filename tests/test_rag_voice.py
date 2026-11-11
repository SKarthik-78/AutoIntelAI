from rag.AutoIntel_RAG_Files import rag_pipeline as rag
from voice import voice_session
from voice.speech_to_text import transcribe
from voice.text_to_speech import speak
from voice.wake_word import WakeWordListener, detect_wake_word


def test_rag_answers_different_questions_differently():
    a = rag.ask_question("my battery voltage is low")
    b = rag.ask_question("when should I replace brake pads")
    c = rag.ask_question("what tyre pressure is right")
    assert "Battery" in a and "Brakes" in b and "Tyres" in c
    assert len({a, b, c}) == 3


def test_rag_unknown_question_returns_empty():
    assert rag.ask_question("who won the cricket world cup") == ""
    assert rag.ask_question("") == ""


def test_wake_word_detection():
    assert detect_wake_word("Hey AutoIntel check my battery") == "check my battery"
    assert detect_wake_word("hey auto intel") == ""
    assert detect_wake_word("hey autointell what is risk") == "what is risk"
    assert detect_wake_word("good morning everyone") is None
    assert detect_wake_word("") is None


def test_listener_with_mock_microphone():
    heard = iter(["noise", "hey autointel brake", "random", "hey autointel"])
    got = []
    n = WakeWordListener(lambda: next(heard), got.append).run(max_cycles=4)
    assert n == 2 and got == ["brake", ""]


class _Mic:
    def __enter__(self): return self
    def __exit__(self, *a): return False


class _Rec:
    def __init__(self, text=None, fail=False): self.text, self.fail = text, fail
    def adjust_for_ambient_noise(self, *a, **k): pass
    def listen(self, *a, **k): return b"audio"
    def recognize_google(self, audio):
        if self.fail: raise RuntimeError("no internet")
        return self.text


def test_stt_mock_and_failure():
    assert transcribe(_Rec("  battery health "), _Mic()) == "battery health"
    assert transcribe(_Rec(fail=True), _Mic()) == ""


def test_tts_mock():
    said = []
    class E:
        def say(self, t): said.append(t)
        def runAndWait(self): pass
    assert speak("hello", engine=E()) is True and said == ["hello"]
    assert speak("", engine=E()) is False


def test_voice_session_end_to_end_mock():
    spoken = []
    r = voice_session(lambda: "check the battery", spoken.append)
    assert r == "Showing battery health." and spoken == [r]
    spoken.clear()
    assert voice_session(lambda: "", spoken.append) == "" and "could not hear" in spoken[0]
