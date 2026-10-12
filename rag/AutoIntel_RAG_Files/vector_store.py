"""
rag/AutoIntel_RAG_Files/vector_store.py - persistent dense-vector store for the RAG knowledge base.

* Embeddings: LSA (TruncatedSVD of the TF-IDF matrix) - dense semantic vectors that need no download and no
  internet. If `sentence-transformers` is installed and RAG_EMBEDDER=sbert is set in .env, real neural
  embeddings are used instead (the model is downloaded once by that package).
* Index: FAISS (IndexFlatIP) when `faiss-cpu` is installed, otherwise an exact NumPy cosine search - same
  results, just without FAISS. Vectors are persisted in vector_database/ (vectors.npy, + faiss.index).
* ChromaDB: when `chromadb` is installed and RAG_STORE=chroma, passages are also mirrored into a persistent
  Chroma collection (vector_database/chroma/) - the existing chroma.sqlite3 file is its database.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, List, Tuple

import numpy as np


def _normalise(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (m / norms).astype("float32")


class DenseIndex:
    """Dense vectors + nearest-neighbour search (FAISS if available)."""

    def __init__(self) -> None:
        self.svd: Any = None            # LSA projector (None when neural embeddings are used)
        self.sbert: Any = None
        self.vectors: np.ndarray | None = None
        self.backend = "numpy"
        self._faiss: Any = None

    # ---- building -------------------------------------------------
    def build(self, tfidf_matrix: Any, texts: List[str]) -> None:
        if os.getenv("RAG_EMBEDDER", "").lower() == "sbert":
            try:
                from sentence_transformers import SentenceTransformer
                self.sbert = SentenceTransformer("all-MiniLM-L6-v2")
                self.vectors = _normalise(np.asarray(self.sbert.encode(texts)))
                self._make_faiss()
                return
            except Exception:
                self.sbert = None                    # fall back to LSA
        from sklearn.decomposition import TruncatedSVD
        n_docs, n_feat = tfidf_matrix.shape
        k = min(48, n_docs - 1, n_feat - 1)
        if k < 2:
            self.vectors = None
            return
        self.svd = TruncatedSVD(n_components=k, random_state=42)
        self.vectors = _normalise(self.svd.fit_transform(tfidf_matrix))
        self._make_faiss()

    def _make_faiss(self) -> None:
        self._faiss = None
        self.backend = "numpy"
        try:
            import faiss
            index = faiss.IndexFlatIP(self.vectors.shape[1])
            index.add(self.vectors)
            self._faiss = index
            self.backend = "faiss"
        except Exception:
            pass

    # ---- searching ------------------------------------------------
    def embed_query(self, query: str, tfidf_vectorizer: Any) -> np.ndarray | None:
        if self.sbert is not None:
            return _normalise(np.asarray(self.sbert.encode([query])))
        if self.svd is None:
            return None
        return _normalise(self.svd.transform(tfidf_vectorizer.transform([query])))

    def scores(self, query_vec: np.ndarray | None) -> np.ndarray:
        if self.vectors is None or query_vec is None:
            return np.zeros(0)
        if self._faiss is not None:
            sims, ids = self._faiss.search(query_vec, self.vectors.shape[0])
            out = np.zeros(self.vectors.shape[0], dtype="float32")
            out[ids[0]] = sims[0]
            return out
        return (self.vectors @ query_vec.T).ravel()

    # ---- persistence ----------------------------------------------
    def save(self, folder: Path, chunks: List[Tuple[str, str]]) -> None:
        folder.mkdir(exist_ok=True)
        if self.vectors is not None:
            np.save(folder / "vectors.npy", self.vectors)
        if self._faiss is not None:
            try:
                import faiss
                faiss.write_index(self._faiss, str(folder / "faiss.index"))
            except Exception:
                pass
        if os.getenv("RAG_STORE", "").lower() == "chroma" and self.vectors is not None:
            try:                                      # optional mirror into ChromaDB
                import chromadb
                client = chromadb.PersistentClient(path=str(folder / "chroma"))
                try:
                    client.delete_collection("autointel_manuals")
                except Exception:
                    pass
                col = client.create_collection("autointel_manuals", metadata={"hnsw:space": "cosine"})
                col.add(ids=[str(i) for i in range(len(chunks))], embeddings=self.vectors.tolist(),
                        documents=[c[0] for c in chunks], metadatas=[{"source": c[1]} for c in chunks])
            except Exception:
                pass

    def __getstate__(self) -> dict:                  # FAISS objects are not picklable; rebuilt on load
        state = self.__dict__.copy()
        state["_faiss"] = None
        state["sbert"] = None
        return state

    def __setstate__(self, state: dict) -> None:
        self.__dict__.update(state)
        if self.vectors is not None:
            self._make_faiss()
