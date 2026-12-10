"""Archive Q&A for Sahaya: Vertex AI Search over the circular archive, with a local fallback.

Project doc §5.2: Vertex AI Search supports Sinhala and Tamil for search and answers, but not the grounded-generation
API. So this returns the search summary (when the engine produces one) plus ranked results with citations. Sahaya
then answers with Gemini, citing these results. Vertex AI Search knows pages, not clauses, so each result is matched
back to the circular's clauses (retrieval/clauses.py) and cited by clause. When search is unavailable (stub mode, or
an error), it falls back to the clause index and says so in `engine`.
"""

from __future__ import annotations

import logging
from typing import Any

from thula.config import settings
from thula.retrieval.clauses import attach_clauses, result_citations
from thula.retrieval.index import search_clauses
from thula.store import Store

log = logging.getLogger("thula.retrieval")


def serving_config(project: str, location: str, engine: str) -> str:
    return (f"projects/{project}/locations/{location}/collections/default_collection/engines/{engine}"
            "/servingConfigs/default_search")


def build_search_request(query: str, language: str | None, k: int = 5):
    """The SearchRequest sent to Vertex AI Search (separate for testing)."""
    from google.cloud import discoveryengine_v1 as de

    s = settings()
    CSS = de.SearchRequest.ContentSearchSpec
    return de.SearchRequest(
        serving_config=serving_config(s.project, s.search_location, s.search_engine),
        query=query,
        page_size=k,
        language_code=language or "",
        content_search_spec=CSS(
            snippet_spec=CSS.SnippetSpec(return_snippet=True),
            extractive_content_spec=CSS.ExtractiveContentSpec(max_extractive_answer_count=1,
                                                              max_extractive_segment_count=1),
            summary_spec=CSS.SummarySpec(summary_result_count=k, include_citations=True,
                                         ignore_adversarial_query=True, ignore_non_summary_seeking_query=True,
                                         ignore_jail_breaking_query=True, language_code=language or ""),
        ),
    )


def _client():
    from google.api_core.client_options import ClientOptions
    from google.cloud import discoveryengine_v1 as de

    loc = settings().search_location
    opts = None if loc == "global" else ClientOptions(api_endpoint=f"{loc}-discoveryengine.googleapis.com")
    return de.SearchServiceClient(client_options=opts)


def parse_search_response(resp, language: str | None = None) -> dict[str, Any]:
    from google.cloud import discoveryengine_v1 as de

    results = []
    for r in resp.results:
        d = de.Document.to_dict(r.document) if r.document else {}
        derived = d.get("derived_struct_data") or {}
        snippets = [s.get("snippet") for s in derived.get("snippets", []) if s.get("snippet")]
        answers = [a.get("content") for a in derived.get("extractive_answers", []) if a.get("content")]
        pages = [a.get("pageNumber") or a.get("page_number") for a in derived.get("extractive_answers", [])]
        results.append({"id": r.id, "title": derived.get("title"), "uri": derived.get("link"),
                        "snippets": snippets, "extractive_answers": answers,
                        "page": next((p for p in pages if p), None)})
    results = attach_clauses(results, language)
    summary = resp.summary
    refs = []
    if summary and summary.summary_with_metadata:
        for ref in summary.summary_with_metadata.references:
            refs.append({"title": ref.title, "uri": ref.uri, "document": ref.document})
    text = summary.summary_text if summary else ""
    skipped = [str(x) for x in summary.summary_skipped_reasons] if summary else []
    return {"answer": text or None, "summary_skipped": skipped, "citations": result_citations(results),
            "summary_references": refs, "results": results}


def archive_search(query: str, *, language: str | None = None, k: int = 5, store: Store | None = None) -> dict[str, Any]:
    s = settings()
    if s.ai_live:
        try:
            pager = _client().search(request=build_search_request(query, language, k))
            first = next(iter(pager.pages))
            return parse_search_response(first, language) | {"engine": "vertex_ai_search", "query": query, "language": language}
        except Exception as e:  # noqa: BLE001 - degrade to the clause index, and say so
            log.warning("Vertex AI Search failed, using clause index: %s", e)
            fallback_reason = f"vertex_ai_search unavailable: {type(e).__name__}"
    else:
        fallback_reason = "stub mode"
    hits = search_clauses(query, language=language, k=k, store=store)
    return {
        "answer": None,
        "citations": [{"title": f"{h['document']} clause {h['clause']}", "uri": None, "document": h["circular_id"],
                       "clause": h["clause"], "page": h["page"]} for h in hits],
        "results": [{"id": h["id"], "title": f"{h['document']} - {h['clause']}", "uri": None, "snippets": [h["text"]],
                     "extractive_answers": [], "page": h["page"], "score": h["score"]} for h in hits],
        "engine": "local_clause_index", "fallback_reason": fallback_reason, "query": query, "language": language,
    }
