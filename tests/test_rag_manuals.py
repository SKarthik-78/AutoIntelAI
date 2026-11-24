from pathlib import Path

from rag.AutoIntel_RAG_Files import rag_pipeline as rag


def test_pdf_manual_is_indexed_and_answers():
    idx = rag.build_index()
    titles = {t for t, _ in idx["chunks"]}
    assert any("Service Manual" in t for t in titles)
    ans = rag.search("my gears slip and shifting is delayed", index=idx)
    assert ans and "transmission" in ans[0][2].lower()


def test_text_manual_and_bad_pdf_are_handled(tmp_path):
    (tmp_path / "Tyre_Notes.txt").write_text("Retread tyres are not recommended for highways. Check sidewalls for cracks.")
    (tmp_path / "broken.pdf").write_bytes(b"not a pdf")
    idx = rag.build_index(manuals_dir=tmp_path)
    assert any("Tyre Notes" == t for t, _ in idx["chunks"])


def test_chatbot_style_parse_still_works_for_pdf_answer():
    ans = rag.ask_question("clutch slipping grinding noise")
    body = [ln for ln in ans.splitlines()[1:] if ln.strip()]
    assert body and "clutch" in " ".join(ans.lower().split())


def test_desktop_modules_import():
    import importlib, os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import pytest
    pytest.importorskip("PySide6")
    for mod in ("frontend.pyside_dashboard",):
        assert importlib.import_module(mod)
