"""Clause numbers for Vertex AI Search results.

Vertex AI Search indexes each circular as one PDF, so its results say which page a snippet came from but not which
clause. Sahaya must cite clauses as printed ("clause 3.4 (ii)"), and the web app shows citations by clause, so each
result's snippet text is matched back to the clauses segmented from the same circular (data/circulars/*.pages.json,
the transcription the clause index is built from). Matching is lexical: the share of the snippet's words that the
clause contains, with a clause on the result's page preferred on a tie. A snippet that matches no clause well enough
gets no clause rather than a guess.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from thula.config import REPO

CIRCULARS = REPO / "data" / "circulars"
MIN_SCORE = 0.5  # at least half the snippet's words are in the clause
NEAR_BEST = 0.85  # other clauses this close to the best are returned too (a snippet can straddle two clauses)

# Sinhala and Tamil vowel signs are combining marks, which \w does not match: \w+ split their words into letters
# and fragments (Sinhala text never matched a clause; Tamil fragments matched unrelated clauses). The ranges and the
# zero-width joiner (Sinhala conjuncts) keep each word whole.
_WORD = re.compile(r"[\w\u0D80-\u0DFF\u0B80-\u0BFF\u200c\u200d]+", re.UNICODE)
_TAGS = re.compile(r"<[^>]+>")
_STOP = frozenset("""a an and are as at be been by for from has have in is it its may of on or should the this to
was were which will with who whom shall that than not any all such per""".split())


def _words(text: str) -> set[str]:
    text = _TAGS.sub(" ", text or "").lower()
    return {w for w in _WORD.findall(text) if len(w) > 1 and not w.isdigit() and w not in _STOP}


@lru_cache(maxsize=8)
def circular_clauses(stem: str) -> tuple[dict[str, Any], ...]:
    """Segmented clauses of one circular file (stem like 'NTTP-20-2007-en'); empty if the file is not in the repo."""
    from thula.compiler.ocr import load_fixture
    from thula.compiler.segment import segment

    path = CIRCULARS / f"{stem}.pages.json"
    if not path.exists():
        return ()
    out = []
    for c in segment(load_fixture(path)):
        if c.get("clause") == "preamble" or not c.get("text"):
            continue
        out.append({"clause": c["clause"], "pages": tuple(c.get("pages") or [c.get("page")]),
                    "words": frozenset(_words(c["text"]))})
    return tuple(out)


@lru_cache(maxsize=1)
def known_stems() -> tuple[str, ...]:
    """Circular files whose transcription is in the repo, longest first (so 'X-en' is tried before a prefix of it)."""
    return tuple(sorted((p.name.removesuffix(".pages.json") for p in CIRCULARS.glob("*.pages.json")), key=len,
                        reverse=True))


def stem_for(result: dict[str, Any], language: str | None = None) -> str | None:
    """Which transcribed circular a search result is from, by its file name in the result's link, title or id.

    No guess from the question's language: the archive can hold other circulars, and a snippet from one of them must
    not be cited with this circular's clause numbers. `language` is accepted for callers but not used.
    """
    for key in ("uri", "title", "id"):
        val = str(result.get(key) or "").lower()
        for stem in known_stems():
            if stem.lower() in val:
                return stem
    return None


def match_clauses(text: str, clauses: tuple[dict[str, Any], ...], page: int | None = None) -> list[str]:
    """Clauses whose text holds most of `text`'s words, best first; [] when none holds at least MIN_SCORE of them."""
    words = _words(text)
    if len(words) < 3 or not clauses:
        return []
    scored = []
    for c in clauses:
        score = len(words & c["words"]) / len(words)
        on_page = 1 if page is not None and page in c["pages"] else 0
        scored.append((score, on_page, c["clause"]))
    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    best = scored[0][0]
    if best < MIN_SCORE:
        return []
    return [cl for s, _, cl in scored if s >= best * NEAR_BEST][:2]


def _page(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def attach_clauses(results: list[dict[str, Any]], language: str | None = None) -> list[dict[str, Any]]:
    """Add `clauses` (best first) and `clause` (the best) to each Vertex AI Search result."""
    out = []
    for r in results:
        stem = stem_for(r, language)
        clauses = circular_clauses(stem) if stem else ()
        found: list[str] = []
        for text in [*(r.get("extractive_answers") or []), *(r.get("snippets") or [])]:
            for cl in match_clauses(text, clauses, _page(r.get("page"))):
                if cl not in found:
                    found.append(cl)
        out.append(r | {"document": stem, "clauses": found, "clause": found[0] if found else None})
    return out


def result_citations(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One citation per (result, clause), with the fields the local clause index returns; a result with no clause
    match is still cited, by page."""
    cites = []
    for r in results:
        snippet = _TAGS.sub("", ((r.get("extractive_answers") or []) + (r.get("snippets") or []) or [""])[0])[:300]
        doc = r.get("document") or r.get("title")
        for cl in r.get("clauses") or [None]:  # the web app adds clause and page to the title it shows
            cites.append({"title": doc, "uri": r.get("uri"), "document": doc, "clause": cl,
                          "page": _page(r.get("page")), "snippet": snippet})
    return cites
