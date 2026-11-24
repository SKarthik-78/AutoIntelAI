"""Offline RAG: retrieves the best passages from rag/docs/*.md (TF-IDF, pure Python).

ask_question(question) -> str   returns "" when nothing relevant is found,
so backend.chatbot falls through to the next provider.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import List, Tuple

DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"
MANUALS_DIR = Path(__file__).resolve().parent.parent / "manuals"
_STOP = set("a an the is are was be to of and or in on for with my me i it this that what how why when do does can should your you at as by from".split())
_index = None


def _tokens(text: str) -> List[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in _STOP:
            continue
        for suf in ("ing", "es", "s"):
            if len(w) > 4 and w.endswith(suf):
                w = w[: -len(suf)]
                break
        out.append(w)
    return out


def load_chunks(docs_dir: Path = DOCS_DIR) -> List[Tuple[str, str]]:
    chunks: List[Tuple[str, str]] = []
    for f in sorted(Path(docs_dir).glob("*.md")):
        text = f.read_text(encoding="utf-8", errors="ignore").strip()
        title, _, body = text.partition("\n")
        sentences = re.split(r"(?<=[.!?])\s+", body.strip())
        for i in range(0, len(sentences), 3):
            part = " ".join(sentences[i:i + 3]).strip()
            if part:
                chunks.append((title.strip(), part))
    return chunks


def _split(title: str, body: str) -> List[Tuple[str, str]]:
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", body).strip())
    return [(title, " ".join(sentences[i:i + 3]).strip()) for i in range(0, len(sentences), 3) if sentences[i:i + 3]]


def load_manual_chunks(manuals_dir: Path = MANUALS_DIR) -> List[Tuple[str, str]]:
    """Index every PDF (needs the pypdf package) and .txt file in rag/manuals/."""
    out: List[Tuple[str, str]] = []
    folder = Path(manuals_dir)
    if not folder.is_dir():
        return out
    for f in sorted(folder.iterdir()):
        title = f.stem.replace("_", " ")
        try:
            if f.suffix.lower() == ".pdf":
                from pypdf import PdfReader
                text = " ".join((pg.extract_text() or "") for pg in PdfReader(str(f)).pages)
            elif f.suffix.lower() == ".txt":
                text = f.read_text(encoding="utf-8", errors="ignore")
            else:
                continue
        except Exception:
            continue  # unreadable file or pypdf missing: skip it, the built-in guides still work
        out.extend(_split(title, text))
    return out


def build_index(docs_dir: Path = DOCS_DIR, manuals_dir: Path = MANUALS_DIR) -> dict:
    chunks = load_chunks(docs_dir) + load_manual_chunks(manuals_dir)
    toks = [_tokens(t + " " + p) for t, p in chunks]
    df: Counter = Counter()
    for t in toks:
        df.update(set(t))
    n = max(len(chunks), 1)
    idf = {w: math.log((n + 1) / (c + 1)) + 1 for w, c in df.items()}
    vecs = []
    for t in toks:
        tf = Counter(t)
        v = {w: c * idf[w] for w, c in tf.items()}
        vecs.append((v, math.sqrt(sum(x * x for x in v.values())) or 1.0))
    return {"chunks": chunks, "idf": idf, "vecs": vecs}


def search(question: str, k: int = 2, index: dict | None = None, min_score: float = 0.12):
    idx = index or _get_index()
    q = Counter(_tokens(question))
    qv = {w: c * idx["idf"][w] for w, c in q.items() if w in idx["idf"]}
    qn = math.sqrt(sum(x * x for x in qv.values()))
    if not qv or not qn:
        return []
    scored = []
    for (title, part), (v, vn) in zip(idx["chunks"], idx["vecs"]):
        score = sum(x * v.get(w, 0.0) for w, x in qv.items()) / (qn * vn)
        if score >= min_score:
            scored.append((score, title, part))
    scored.sort(reverse=True)
    return scored[:k]


def _get_index() -> dict:
    global _index
    if _index is None:
        _index = build_index()
    return _index


def ask_question(question: str) -> str:
    hits = search(question or "")
    if not hits:
        return ""
    best_title = hits[0][1]
    parts = [p for _, t, p in hits if t == best_title] or [hits[0][2]]
    # first line = label, second line = topic heading, then the text (the format backend.chatbot parses)
    return f"Answer from the service guides:\n{best_title}\n" + " ".join(parts)
