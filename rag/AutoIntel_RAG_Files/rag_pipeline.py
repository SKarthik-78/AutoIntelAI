"""
rag/AutoIntel_RAG_Files/rag_pipeline.py
AutoIntel AI - local Retrieval-Augmented Generation (no internet, no API key).

Knowledge sources (all optional, any mix):
  knowledge/*.txt|*.md   short service notes written for AutoIntel AI
  manuals/*.pdf          your own service manuals (needs `pip install pypdf`)
Documents are cut into passages, indexed with TF-IDF (scikit-learn) and the
best-matching passages are returned with their source names.

ask_question(question) -> str   answer text, or "" when nothing relevant is found
                                (backend/chatbot.py then moves on to its next tier)
"""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Dict, List, Tuple

HERE = Path(__file__).resolve().parent
KNOWLEDGE_DIR = HERE / "knowledge"
MANUALS_DIR = HERE / "manuals"
VECTOR_DIR = HERE / "vector_database"   # persisted TF-IDF index (loaded at start-up)
EMBED_DIR = HERE / "embeddings"         # readable copy of the indexed passages

MIN_SCORE = 0.12      # below this a passage is not considered relevant
TOP_K = 2
MAX_CHARS = 1000      # per passage in the answer

_lock = threading.Lock()

_SYNONYMS = {"tire": "tyre", "mileage": "efficiency", "kmpl": "efficiency", "squeal": "squealing", "gearbox": "transmission",
             "gear": "transmission", "shifts": "transmission", "overheat": "overheating", "voltage": "voltage"}


def _stem(word: str) -> str:
    """Tiny suffix stripper (no extra packages): squealing/squeals -> squeal, brakes -> brake."""
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _analyzer(text: str):
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
    words = [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in ENGLISH_STOP_WORDS]
    stems = [_stem(_SYNONYMS.get(w, w)) for w in words]
    return stems + [f"{a} {b}" for a, b in zip(stems, stems[1:])]
_state: Dict[str, object] = {"sig": None, "vec": None, "matrix": None, "chunks": [], "dense": None}
DENSE_WEIGHT = 0.5   # share of the semantic (dense-vector) score in the hybrid ranking


def _read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        return "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)
    except Exception:
        return ""


def _split(text: str, source: str) -> List[Tuple[str, str]]:
    """Cut text into passages at blank lines / '#' headings, merging tiny pieces."""
    parts = [p.strip() for p in re.split(r"\n\s*\n|\n(?=#+ )", text) if p.strip()]
    out: List[Tuple[str, str]] = []
    buf = ""
    for p in parts:
        if len(buf) + len(p) < 800:
            buf = (buf + "\n" + p).strip()
            continue
        if buf:
            out.append((buf, source))
        buf = p
    if buf:
        out.append((buf, source))
    return out


def _signature() -> Tuple:
    files = []
    for folder, pattern in ((KNOWLEDGE_DIR, "*"), (MANUALS_DIR, "*.pdf")):
        if folder.exists():
            for f in sorted(folder.glob(pattern)):
                if f.is_file():
                    files.append((f.name, f.stat().st_mtime_ns, f.stat().st_size))
    return tuple(files)


def _load_chunks() -> List[Tuple[str, str]]:
    chunks: List[Tuple[str, str]] = []
    if KNOWLEDGE_DIR.exists():
        for f in sorted(KNOWLEDGE_DIR.iterdir()):
            if f.suffix.lower() in (".txt", ".md") and f.is_file():
                chunks += _split(f.read_text(encoding="utf-8", errors="ignore"), f.stem.replace("_", " "))
    if MANUALS_DIR.exists():
        for f in sorted(MANUALS_DIR.glob("*.pdf")):
            chunks += _split(_read_pdf(f), f.name)
    return chunks


def _save_index(sig, vec, matrix, chunks, dense=None) -> None:
    """Persist the index so the next start-up does not have to rebuild it (best effort)."""
    try:
        import json
        import pickle

        VECTOR_DIR.mkdir(exist_ok=True)
        EMBED_DIR.mkdir(exist_ok=True)
        with open(VECTOR_DIR / "tfidf_index.pkl", "wb") as fh:
            pickle.dump({"sig": sig, "vec": vec, "matrix": matrix, "chunks": chunks, "dense": dense}, fh)
        if dense is not None:
            dense.save(VECTOR_DIR, chunks)
        rows = [{"id": i, "source": src, "text": txt} for i, (txt, src) in enumerate(chunks)]
        (EMBED_DIR / "passages.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _load_index() -> bool:
    """Load the persisted index when it still matches the files on disk."""
    try:
        import pickle

        with open(VECTOR_DIR / "tfidf_index.pkl", "rb") as fh:
            data = pickle.load(fh)
        if data["sig"] != _signature():
            return False
        _state.update(data)
        return True
    except Exception:
        return False


def store_info() -> Dict[str, object]:
    """Which vector backend is active (shown in the admin/README): faiss | numpy, embedder, vector count."""
    dense = _state.get("dense")
    if dense is None or getattr(dense, "vectors", None) is None:
        return {"backend": "tfidf-only", "vectors": 0}
    return {"backend": dense.backend, "embedder": "sbert" if dense.sbert is not None else "lsa",
            "vectors": int(dense.vectors.shape[0]), "dimensions": int(dense.vectors.shape[1])}


def rebuild_index() -> int:
    """(Re)build the index; returns the number of passages."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    with _lock:
        chunks = _load_chunks()
        _state["sig"] = _signature()
        _state["chunks"] = chunks
        if not chunks:
            _state["vec"] = _state["matrix"] = _state["dense"] = None
            return 0
        vec = TfidfVectorizer(analyzer=_analyzer, sublinear_tf=True)
        _state["matrix"] = vec.fit_transform([c[0] for c in chunks])
        _state["vec"] = vec
        dense = None
        try:
            from .vector_store import DenseIndex
            dense = DenseIndex()
            dense.build(_state["matrix"], [c[0] for c in chunks])
        except Exception:
            dense = None
        _state["dense"] = dense
        _save_index(_state["sig"], vec, _state["matrix"], chunks, dense)
        return len(chunks)


def search(question: str, k: int = TOP_K) -> List[Tuple[float, str, str]]:
    """Return up to k (score, passage, source) tuples, best first."""
    question = (question or "").strip()
    if not question:
        return []
    if _state["sig"] != _signature():  # files added/edited -> re-index automatically
        if not _load_index():
            rebuild_index()
    vec, matrix, chunks = _state["vec"], _state["matrix"], _state["chunks"]
    if vec is None or matrix is None:
        return []
    from sklearn.metrics.pairwise import linear_kernel

    scores = linear_kernel(vec.transform([question]), matrix).ravel()  # type: ignore[attr-defined]
    dense = _state.get("dense")
    if dense is not None:
        try:
            sem = dense.scores(dense.embed_query(question, vec))      # type: ignore[attr-defined]
            if sem.shape == scores.shape and scores.max() > 0:
                # hybrid ranking: keyword match gates relevance, semantic similarity re-ranks / lifts near matches
                scores = (1 - DENSE_WEIGHT) * scores + DENSE_WEIGHT * scores.max() * (sem.clip(min=0) / max(sem.max(), 1e-9))
        except Exception:
            pass
    order = scores.argsort()[::-1][:k]
    return [(float(scores[i]), chunks[i][0], chunks[i][1]) for i in order if scores[i] >= MIN_SCORE]  # type: ignore[index]


def ask_question(question: str) -> str:
    try:
        hits = search(question)
    except Exception:
        return ""
    if not hits:
        return ""
    lines = ["📚 **From the AutoIntel AI service knowledge base**:\n"]
    for _, passage, source in hits:
        text = re.sub(r"^#+\s*", "", passage.strip())
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS].rsplit(" ", 1)[0] + " …"
        lines.append(f"{text}\n_(source: {source})_\n")
    return "\n".join(lines).strip()


if __name__ == "__main__":
    import sys

    print(f"{rebuild_index()} passages indexed")
    print(ask_question(" ".join(sys.argv[1:]) or "What causes engine overheating?") or "(no relevant passage)")
