"""Clause-level index for the Policy Compiler and Sahaya: Gemini Embedding vectors in Firestore (`clauses`).

Document id: "{circular_id}:{clause}". Fields: circular_id, clause, title, page, pages, bbox, text, language,
circular_no, document, embedding (768-d, normalised). The Firestore vector index (infra/firestore.tf) is on
(language ASC, embedding) so filtering by language is index-backed; other filters are applied after the query.
"""

from __future__ import annotations

from typing import Any

from thula.ai import get_ai
from thula.store import Store, get_store

_PUBLIC = ("circular_id", "clause", "title", "page", "pages", "bbox", "text", "language", "circular_no", "document")


def _embed_text(c: dict[str, Any]) -> str:
    return f"{c.get('document', '')} clause {c['clause']}: {c['text']}"


def index_clauses(clauses: list[dict[str, Any]], *, circular_id: str, store: Store | None = None) -> int:
    store = store or get_store()
    body = [c for c in clauses if c.get("text")]
    vectors = get_ai().embed([_embed_text(c) for c in body], task_type="RETRIEVAL_DOCUMENT")
    for c, v in zip(body, vectors, strict=True):
        doc = {k: c.get(k) for k in _PUBLIC if k != "circular_id"} | {"circular_id": circular_id, "embedding": v}
        store.put("clauses", f"{circular_id}:{c['clause']}", doc)
    return len(body)


def search_clauses(query: str, *, language: str | None = None, circular_id: str | None = None, k: int = 5,
                   store: Store | None = None) -> list[dict[str, Any]]:
    """Nearest clauses by cosine similarity. Returns public fields + score (no vectors)."""
    store = store or get_store()
    qv = get_ai().embed([query], task_type="RETRIEVAL_QUERY")[0]
    where = [("language", "==", language)] if language else []
    fetch = k * 4 if circular_id else k
    hits = store.nearest("clauses", "embedding", qv, k=fetch, where=where)
    out = []
    for doc, score in hits:
        if circular_id and doc.get("circular_id") != circular_id:
            continue
        out.append({f: doc.get(f) for f in _PUBLIC} | {"id": doc.get("id"), "score": round(float(score), 4)})
        if len(out) == k:
            break
    return out
