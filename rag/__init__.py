"""AutoIntel AI - retrieval-augmented answers from local service knowledge."""

from rag.AutoIntel_RAG_Files.rag_pipeline import ask_question, rebuild_index, search

__all__ = ["ask_question", "rebuild_index", "search"]
