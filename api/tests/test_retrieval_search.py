"""Clause index + archive search (local fallback and the Vertex AI Search request/response mapping)."""

import pytest
from google.cloud import discoveryengine_v1 as de

from thula.compiler.ocr import load_fixture
from thula.compiler.segment import segment
from thula.config import REPO, settings
from thula.retrieval import archive as archive_mod
from thula.retrieval.archive import archive_search, build_search_request, parse_search_response
from thula.retrieval.index import index_clauses, search_clauses
from thula.store import MemoryStore


@pytest.fixture()
def store():
    s = MemoryStore()
    ocr = load_fixture(REPO / "data/circulars/NTTP-20-2007-en.pages.json")
    ocr.update(language="en", circular_no="20/2007", document="NTTP")
    assert index_clauses(segment(ocr), circular_id="nttp-2007-en", store=s) == 37
    return s


def test_search_ranks_the_right_clause(store):
    assert search_clauses("teachers over 55 years of age transferred", k=1, store=store)[0]["clause"] == "3.4 (i)"
    top3 = [h["clause"] for h in search_clauses("first appointment difficult schools", k=3, store=store)]
    assert "3.4 (iii)" in top3  # stub vectors are lexical; ranking quality is measured live in eval/retrieval
    assert search_clauses("anything", language="ta", store=store) == []  # language filter
    only = search_clauses("appeal board", circular_id="other", store=store)
    assert only == []


def test_archive_local_fallback(store):
    out = archive_search("Who is on the Appeal Board?", store=store)
    assert out["engine"] == "local_clause_index" and out["fallback_reason"] == "stub mode"
    assert out["answer"] is None and out["citations"][0]["clause"] == "2.5"


def test_vertex_request_shape(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "p1")
    settings.cache_clear()
    req = build_search_request("how long in a difficult school", "ta", 4)
    assert req.serving_config == ("projects/p1/locations/global/collections/default_collection/engines/"
                                  "thula-circular-archive/servingConfigs/default_search")
    assert req.page_size == 4 and req.language_code == "ta"
    css = req.content_search_spec
    assert css.summary_spec.include_citations and css.summary_spec.language_code == "ta"
    assert css.extractive_content_spec.max_extractive_answer_count == 1
    settings.cache_clear()


def _response():
    from google.protobuf import struct_pb2

    derived = struct_pb2.Struct()
    derived.update({"title": "NTTP 2007", "link": "gs://b/nttp.pdf",
                    "snippets": [{"snippet": "Appeal Board should consist of"}],
                    "extractive_answers": [{"content": "one officer who represented", "pageNumber": "3"}]})
    doc = de.Document(id="d1")
    doc._pb.derived_struct_data.CopyFrom(derived)
    S = de.SearchResponse
    return S(results=[S.SearchResult(id="d1", document=doc)],
             summary=S.Summary(summary_text="The Appeal Board has one officer ... [1]",
                               summary_with_metadata=S.Summary.SummaryWithMetadata(
                                   summary="x", references=[S.Summary.Reference(title="NTTP 2007", uri="gs://b/nttp.pdf",
                                                                                document="projects/p/doc/d1")])))


def test_vertex_response_parsing():
    out = parse_search_response(_response())
    assert out["answer"].startswith("The Appeal Board")
    assert out["summary_references"] == [{"title": "NTTP 2007", "uri": "gs://b/nttp.pdf",
                                          "document": "projects/p/doc/d1"}]
    r = out["results"][0]
    assert r["clause"] is None  # title names no circular file and no language was given: cited by page only
    assert out["citations"][0]["page"] == 3 and out["citations"][0]["clause"] is None
    assert r["title"] == "NTTP 2007" and r["snippets"] == ["Appeal Board should consist of"] and r["page"] == "3"


def test_live_archive_uses_vertex_and_falls_back(monkeypatch, store):
    monkeypatch.setenv("THULA_AI_MODE", "live")
    settings.cache_clear()

    class Pager:
        pages = iter([_response()])

    class Client:
        def search(self, request):
            assert request.query == "q?"
            return Pager()

    monkeypatch.setattr(archive_mod, "_client", lambda: Client())
    assert archive_search("q?")["engine"] == "vertex_ai_search"

    def boom():
        raise RuntimeError("no network")

    monkeypatch.setattr(archive_mod, "_client", boom)
    monkeypatch.setattr(archive_mod, "search_clauses", lambda q, **kw: [])
    out = archive_search("q?", store=store)
    assert out["engine"] == "local_clause_index" and "RuntimeError" in out["fallback_reason"]
    settings.cache_clear()


def test_retrieval_eval_indexes_each_language_it_scores():
    """eval/retrieval/run.py: Sinhala and Tamil questions are searched in their own issue of the circular."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("retrieval_run", REPO / "eval/retrieval/run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    s = mod.index_languages(["en", "ta"], engine="fixture")
    assert search_clauses("anything", language="ta", k=1, store=s)  # was empty: only English was indexed
    assert search_clauses("anything", language="en", k=1, store=s)
    assert search_clauses("anything", language="si", k=1, store=s) == []
