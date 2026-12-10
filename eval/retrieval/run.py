"""Clause retrieval evaluation: is a gold clause in the top-k for each question? (project doc §8: >= 90% in top 5)

    THULA_MODE=local .venv/bin/python eval/retrieval/run.py     # stub: hashed bag-of-words vectors, NOT Gemini
    THULA_AI_MODE=live ... eval/retrieval/run.py                 # Gemini Embedding

Questions with status needs_native_review (Sinhala/Tamil placeholders) are skipped and counted. Each language's
questions are searched in that language's own issue of the circular (si and ta are separate PDFs, and their clause
numbering differs from the English one in places), so gold clauses must be the clause ids of that language's issue.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "api"))

from thula.ai import get_ai  # noqa: E402
from thula.compiler.ocr import ocr_circular  # noqa: E402
from thula.compiler.segment import segment  # noqa: E402
from thula.retrieval.index import index_clauses, search_clauses  # noqa: E402
from thula.store import MemoryStore  # noqa: E402


def evaluate(store, items: list[dict], k: int) -> dict:
    per_lang: dict[str, list[int]] = {}
    rows = []
    for it in items:
        hits = search_clauses(it["question"], language=it["language"], k=k, store=store)
        got = [h["clause"] for h in hits]
        hit = any(g in got for g in it["gold_clauses"])
        rank = next((i + 1 for i, c in enumerate(got) if c in it["gold_clauses"]), None)
        per_lang.setdefault(it["language"], []).append(int(hit))
        rows.append({"id": it["id"], "hit": hit, "rank": rank, "gold": it["gold_clauses"], "top": got})
    rate = {lang: round(sum(v) / len(v), 4) for lang, v in per_lang.items()}
    mrr = sum(1 / r["rank"] for r in rows if r["rank"]) / len(rows) if rows else None
    return {"k": k, "questions": len(rows), "hit_rate_at_k": rate, "mrr": round(mrr, 4) if mrr is not None else None,
            "rows": rows}


def index_languages(languages: list[str], engine: str | None = None, store=None):
    """Index the circular once per language that has questions to score. Before 10 Dec only the English issue was
    indexed, so Sinhala and Tamil questions would have searched an index with no clause in their language (and
    scored 0) once written."""
    store = store or MemoryStore()
    for lang in languages:
        ocr = ocr_circular(REPO / f"data/raw/circulars/NTTP-20-2007-{lang}.pdf", language=lang, circular_no="20/2007",
                           document="National Teacher Transfer Policy (2007)", engine=engine)
        index_clauses(segment(ocr), circular_id=f"nttp-2007-{lang}", store=store)
    return store


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--engine", default=None)
    ap.add_argument("--out", type=Path, default=REPO / "eval" / "results" / "retrieval.json")
    a = ap.parse_args()
    ai = get_ai()
    data = json.loads((REPO / "data/eval/retrieval_questions.json").read_text("utf-8"))["items"]
    ready = [it for it in data if it["status"] != "needs_native_review" and it["question"]]
    store = index_languages(sorted({it["language"] for it in ready}), a.engine)
    res = evaluate(store, ready, a.k)
    out = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "mode": "live" if ai.live else "stub",
           "warning": None if ai.live else "STUB: hashed bag-of-words vectors, not Gemini Embedding. Not a reportable number.",
           "embedding_model": ai.s.model_embed if ai.live else "hashed-bow-768",
           "skipped_needs_native_review": len(data) - len(ready), **res}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
