"""Tests for the local RAG pipeline, the voice helpers and the chatbot fallback chain."""
from backend import voice as backend_voice
from backend.chatbot import ask_ai
from rag.AutoIntel_RAG_Files import rag_pipeline
from voice import speech_to_text, text_to_speech


def test_rag_finds_relevant_passage():
    assert rag_pipeline.rebuild_index() >= 9
    assert "coolant" in rag_pipeline.ask_question("why is my engine overheating").lower()
    assert "pad" in rag_pipeline.ask_question("brake squealing noise").lower()


def test_rag_returns_empty_for_unrelated_question():
    assert rag_pipeline.ask_question("what is the capital of france") == ""
    assert rag_pipeline.ask_question("") == ""


def test_rag_picks_up_new_files(tmp_path, monkeypatch):
    kb = tmp_path / "knowledge"
    kb.mkdir()
    (kb / "wipers.md").write_text("# Wipers\nReplace windscreen wiper blades every year.", encoding="utf-8")
    monkeypatch.setattr(rag_pipeline, "KNOWLEDGE_DIR", kb)
    monkeypatch.setattr(rag_pipeline, "MANUALS_DIR", tmp_path / "none")
    assert "wiper" in rag_pipeline.ask_question("how often replace wiper blades").lower()


def test_chatbot_uses_rag_when_no_llm(monkeypatch):
    import backend.chatbot as c
    monkeypatch.setattr(c, "_try_gemini_api", lambda *a, **k: None)
    monkeypatch.setattr(c, "_try_openai_api", lambda *a, **k: None)
    monkeypatch.setattr(c, "_try_ollama_llm", lambda *a, **k: None)
    assert "knowledge base" in ask_ai("how often should I change engine oil").lower()


def test_voice_commands():
    ex = backend_voice.execute_command
    assert ex("show battery") == "Showing battery health."
    assert ex("Book service please") == "Opening booking page."
    assert ex("open alerts") == "Opening alerts."
    assert ex("exit") == "Closing AutoIntel AI."
    assert ex("") == "Command not recognized."
    assert ex("banana") == "Command not recognized."


def test_voice_helpers_never_crash_without_hardware():
    assert text_to_speech.clean_for_speech("**Battery** < 70% 🤖") == "Battery below 70%"
    assert isinstance(speech_to_text.listen(timeout=1), str)
    assert text_to_speech.text_to_speech("") is None


def test_each_question_gets_its_own_answer_even_with_vehicle_details_in_the_prompt(monkeypatch):
    from backend import chatbot as c        # no real AI engine (a running Ollama / a Gemini key would give a different wording)
    monkeypatch.setattr(c, "_try_gemini_api", lambda *a, **k: None)
    monkeypatch.setattr(c, "_try_openai_api", lambda *a, **k: None)
    monkeypatch.setattr(c, "_try_ollama_llm", lambda *a, **k: None)
    def prompt(q):
        return ("You are AutoIntel AI.\n\nVehicle: BMW X5\nPredicted Issue: Brake\nRisk Level: High\n"
                "Recommended Action: Immediate Service\nBattery Health: 98 %\nBrake Wear: 84 %\n\n"
                f"Customer Question:\n{q}\n\nAnswer clearly and concisely.")
    battery = ask_ai(prompt("what is the battery status"))
    engine = ask_ai(prompt("why is my engine overheating"))
    assert battery != engine
    assert "battery" in battery.lower() and "98 %" in battery          # topic answer + this vehicle's own reading
    assert "coolant" in engine.lower()

