"""Unit tests for retrieval: clause matching edge cases, Vertex AI Search request/response mapping, the local
fallback's shape, and the clause index in stub mode. Offline (THULA_MODE=local, THULA_AI_MODE=stub)."""

import pytest
from google.cloud import discoveryengine_v1 as de

from thula.compiler.ocr import load_fixture
from thula.compiler.segment import segment
from thula.config import REPO, settings
from thula.retrieval import archive as archive_mod
from thula.retrieval import clauses as clauses_mod
from thula.retrieval.archive import archive_search, build_search_request, parse_search_response, serving_config
from thula.retrieval.clauses import (MIN_SCORE, NEAR_BEST, attach_clauses, circular_clauses, known_stems,
                                     match_clauses, result_citations, stem_for)
from thula.retrieval.index import index_clauses, search_clauses
from thula.store import MemoryStore

EN, SI, TA = "NTTP-20-2007-en", "NTTP-20-2007-si", "NTTP-20-2007-ta"
OVER_55 = "Teachers who are over 55 years of age should not be transferred other than upon their requests"


def _cl(clause, text, pages=(1,)):
    """A clause record shaped like circular_clauses() output, built with the module's own tokeniser."""
    return {"clause": clause, "pages": tuple(pages), "words": frozenset(clauses_mod._words(text))}


def _clause_text(stem, clause):
    segs = segment(load_fixture(REPO / "data" / "circulars" / f"{stem}.pages.json"))
    return next(c["text"] for c in segs if c["clause"] == clause)


@pytest.fixture()
def live(monkeypatch):
    monkeypatch.setenv("THULA_AI_MODE", "live")
    settings.cache_clear()
    yield
    settings.cache_clear()


# ---------------------------------------------------------------- clauses.py: match_clauses


def test_thresholds_are_the_documented_values():
    """MIN_SCORE is half the snippet's words and NEAR_BEST keeps clauses within 85% of the best."""
    assert MIN_SCORE == 0.5 and NEAR_BEST == 0.85


def test_fewer_than_three_content_words_never_match():
    """Stopwords, digits and one-letter tokens do not count, so a snippet with two content words gets no clause."""
    cls = (_cl("1", "teachers years age transferred"),)
    assert match_clauses("55 of the years a age 2007 i", cls) == []


def test_three_content_words_are_enough_to_match():
    """Exactly three content words fully inside a clause map to it."""
    cls = (_cl("1", "appeal board composition officers"),)
    assert match_clauses("appeal board composition", cls) == ["1"]


def test_exactly_half_the_words_is_a_match_and_less_is_not():
    """A clause holding exactly MIN_SCORE of the snippet's words matches; 3 of 7 does not."""
    cls = (_cl("1", "appeal board composition officers"),)
    assert match_clauses("appeal board weather cricket", cls) == ["1"]  # 2/4
    assert match_clauses("appeal board composition rain cricket tomato onion", cls) == []  # 3/7


def test_html_tags_in_snippets_are_ignored():
    """Tag names and attributes in highlighted snippets do not dilute the match."""
    cls = (_cl("1", "appeal board composition"),)
    snippet = '<strong class="snippet-highlight">appeal</strong> <b>board</b> <i>composition</i>'
    assert match_clauses(snippet, cls) == ["1"]


def test_matching_is_case_insensitive():
    """Upper-case snippets match lower-case clause text."""
    cls = (_cl("2.5", "the appeal board should consist of one officer"),)
    assert match_clauses("APPEAL BOARD CONSIST OFFICER", cls) == ["2.5"]


def test_straddling_snippet_returns_both_clauses_best_first():
    """A snippet spanning two clauses returns both, the one holding more of it first."""
    cls = (_cl("A", "alpha bravo charlie delta echo hotel"), _cl("B", "alpha bravo charlie delta echo foxtrot golf"),
           _cl("C", "alpha zulu"))
    words = "alpha bravo charlie delta echo foxtrot golf hotel"
    assert match_clauses(words, cls) == ["B", "A"]  # Six shared words are within 85% of seven.


def test_clause_below_near_best_is_dropped():
    """A second clause scoring under NEAR_BEST of the best is not returned."""
    cls = (_cl("A", "w1 w2 w3 w4 w5 w6 w7 w8 w9 w10"), _cl("B", "w1 w2 w3 w4 w5 w6 w7 w8"))
    assert match_clauses("w1 w2 w3 w4 w5 w6 w7 w8 w9 w10", cls) == ["A"]  # 0.8 < 0.85
    cls2 = (_cl("A", "w1 w2 w3 w4 w5 w6 w7 w8 w9 w10"), _cl("B", "w1 w2 w3 w4 w5 w6 w7 w8 w9"))
    assert match_clauses("w1 w2 w3 w4 w5 w6 w7 w8 w9 w10", cls2) == ["A", "B"]  # 0.9 >= 0.85


def test_never_more_than_two_clauses():
    """Three equally good clauses still yield at most two."""
    cls = tuple(_cl(n, "appeal board composition officers") for n in ("1", "2", "3"))
    assert len(match_clauses("appeal board composition", cls)) == 2


def test_page_breaks_a_tie_either_way():
    """With equal scores the clause on the result's page comes first, whichever page that is."""
    cls = (_cl("p1", "appeal board composition", pages=(1,)), _cl("p2", "appeal board composition", pages=(2,)))
    assert match_clauses("appeal board composition", cls, page=1)[0] == "p1"
    assert match_clauses("appeal board composition", cls, page=2)[0] == "p2"
    assert match_clauses("appeal board composition", cls, page=2) == ["p2", "p1"]


def test_page_never_beats_a_higher_score():
    """A clause on the result's page that holds less of the snippet still ranks below the better clause."""
    cls = (_cl("on", "w1 w2 w3 w4 w5 w6 w7 w8 w9", pages=(4,)), _cl("off", "w1 w2 w3 w4 w5 w6 w7 w8 w9 w10",
                                                                     pages=(5,)))
    assert match_clauses("w1 w2 w3 w4 w5 w6 w7 w8 w9 w10", cls, page=4) == ["off", "on"]


def test_clause_spanning_pages_counts_as_on_each_page():
    """A clause whose pages include the result's page wins the tie."""
    cls = (_cl("x", "appeal board composition", pages=(1,)), _cl("y", "appeal board composition", pages=(2, 3)))
    assert match_clauses("appeal board composition", cls, page=3)[0] == "y"


def test_no_clauses_means_no_match():
    """An empty clause list (unknown circular) yields no clause."""
    assert match_clauses("appeal board composition officers", ()) == []


def test_real_circular_snippet_on_wrong_page_still_maps_by_text():
    """Text decides; a wrong page number does not move a clear match to another clause."""
    assert match_clauses(OVER_55, circular_clauses(EN), page=1)[0] == "3.4 (i)"


@pytest.mark.parametrize("stem,clause", [(SI, "2.5"), (TA, "3.1"), (SI, "1.2"), (TA, "1.4")])
def test_sinhala_and_tamil_snippets_map_to_their_own_clause(stem, clause):
    """A slice of a Sinhala or Tamil clause maps back to that clause of its own circular."""
    text = _clause_text(stem, clause)
    snippet = text[:160]
    found = match_clauses(snippet, circular_clauses(stem))
    assert found and found[0] == clause


def test_subclause_marker_alone_keeps_only_the_page_citation():
    """A bare list marker supplies too little text to identify any clause on the cited page."""
    results = attach_clauses([{"title": TA, "page": "4", "snippets": ["(i)"]}])
    [citation] = result_citations(results)
    assert citation["document"] == TA and citation["page"] == 4 and citation["clause"] is None


@pytest.mark.parametrize("stem,snippet", [
    pytest.param(TA, "இன்று காலை மழை பெய்ததால் கிரிக்கெட் போட்டி ரத்து செய்யப்பட்டது", id="ta-cricket"),
    pytest.param(TA, "சந்தையில் தக்காளி மற்றும் வெங்காயத்தின் விலை உயர்ந்துள்ளது", id="ta-prices"),
    pytest.param(SI, "පරිගණක විද්‍යාව සහ කෘත්‍රිම බුද්ධිය පිළිබඳ පර්යේෂණ ලිපියක් අද ප්‍රකාශයට පත් විය", id="si-computing"),
])
def test_unrelated_sinhala_and_tamil_text_gets_no_clause(stem, snippet):
    """Unrelated news text supplies no grounds for citing a transfer clause."""
    assert match_clauses(snippet, circular_clauses(stem)) == []


@pytest.mark.parametrize("stem", [SI, TA])
def test_a_sinhala_or_tamil_clause_passage_maps_back_to_its_clause(stem):
    """A passage copied from a Sinhala or Tamil clause is matched to that clause (whole words, not letters)."""
    clauses = circular_clauses(stem)
    from thula.compiler.ocr import load_fixture
    from thula.compiler.segment import segment
    from thula.retrieval.clauses import CIRCULARS

    texts = {c["clause"]: c["text"] for c in segment(load_fixture(CIRCULARS / f"{stem}.pages.json"))}
    hits = 0
    for c in clauses:
        words = texts[c["clause"]].split()
        if len(words) < 12:
            continue
        passage = " ".join(words[2:14])
        hits += c["clause"] in match_clauses(passage, clauses)
    assert hits >= 10


# ---------------------------------------------------------------- clauses.py: stems


def test_known_stems_are_the_three_issues_longest_first():
    """The repo holds the en, si and ta issues; stems are sorted longest first."""
    stems = known_stems()
    assert set(stems) == {EN, SI, TA}
    assert [len(s) for s in stems] == sorted((len(s) for s in stems), reverse=True)


def test_stem_from_id_when_link_and_title_name_nothing():
    """The result id is the last place the file name is looked for."""
    assert stem_for({"uri": "gs://b/x.pdf", "title": "Circular", "id": "nttp-20-2007-ta"}) == TA


def test_stem_link_is_checked_before_title():
    """When link and title name different issues, the link wins."""
    assert stem_for({"uri": "gs://b/NTTP-20-2007-si.pdf", "title": "NTTP-20-2007-en"}) == SI


def test_stem_is_case_insensitive_and_ignores_language():
    """Upper/lower case in the link does not matter, and the question's language is never used."""
    assert stem_for({"uri": "GS://B/nttp-20-2007-EN.PDF"}, "ta") == EN


def test_stem_with_missing_or_none_fields_is_none():
    """A result with None or absent link, title and id has no circular."""
    assert stem_for({"uri": None, "title": None, "id": None}) is None
    assert stem_for({}) is None


# ---------------------------------------------------------------- clauses.py: attach_clauses


def test_unknown_document_never_gets_this_circulars_clause_numbers():
    """A verbatim snippet of clause 3.4 (i) from another circular file stays without a clause."""
    res = attach_clauses([{"id": "d9", "title": "Circular 2019-15", "uri": "gs://b/2019-15-en.pdf", "page": 4,
                           "snippets": [OVER_55], "extractive_answers": []}], "en")
    assert res[0]["document"] is None and res[0]["clauses"] == [] and res[0]["clause"] is None


def test_attach_keeps_fields_dedups_and_puts_answers_first():
    """Extractive answers are matched before snippets, clauses are not repeated, and input dicts are not mutated."""
    appeal = _clause_text(EN, "2.5")
    r = {"id": "d1", "title": EN, "uri": "gs://b/x.pdf", "page": "3", "extra": 1,
         "extractive_answers": [appeal], "snippets": [OVER_55, appeal]}
    out = attach_clauses([r])[0]
    assert out["clauses"][0] == "2.5" and out["clause"] == "2.5"
    assert "3.4 (i)" in out["clauses"] and len(out["clauses"]) == len(set(out["clauses"]))
    assert out["extra"] == 1 and out["document"] == EN
    assert "clauses" not in r and "document" not in r


def test_attach_tolerates_bad_page_and_missing_lists():
    """A non-numeric page and None snippet lists neither crash nor block a match."""
    out = attach_clauses([{"title": EN, "page": "iv", "snippets": None, "extractive_answers": [OVER_55]},
                          {"title": EN, "page": None}])
    assert out[0]["clause"] == "3.4 (i)"
    assert out[1]["clauses"] == [] and out[1]["clause"] is None and out[1]["document"] == EN


def test_attach_uses_each_results_own_circular():
    """Results from the Sinhala and English issues are matched against their own clause lists."""
    si_text = _clause_text(SI, "2.5")[:160]
    out = attach_clauses([{"uri": "gs://b/NTTP-20-2007-si.pdf", "snippets": [si_text]},
                          {"uri": "gs://b/NTTP-20-2007-en.pdf", "snippets": [OVER_55]}])
    assert (out[0]["document"], out[0]["clause"]) == (SI, "2.5")
    assert (out[1]["document"], out[1]["clause"]) == (EN, "3.4 (i)")


def test_attach_empty_list():
    """No results in, no results out."""
    assert attach_clauses([]) == []


# ---------------------------------------------------------------- clauses.py: result_citations


def test_one_citation_per_clause_in_order():
    """A result matched to two clauses is cited twice, best clause first, with the same snippet and page."""
    cites = result_citations([{"document": EN, "title": "t", "uri": "u", "page": "5", "clauses": ["3.4 (v)", "3.4"],
                               "snippets": ["s1"], "extractive_answers": []}])
    assert [c["clause"] for c in cites] == ["3.4 (v)", "3.4"]
    assert all(c["page"] == 5 and c["snippet"] == "s1" and c["document"] == EN for c in cites)


def test_unmatched_result_cited_by_page_with_title_as_document():
    """No clause: one citation with clause None, the page as an int and the title standing in for the document."""
    cites = result_citations([{"title": "Circular 2019-15", "uri": "gs://b/y.pdf", "page": "7", "document": None,
                               "clauses": [], "snippets": ["x"]}])
    assert cites == [{"title": "Circular 2019-15", "uri": "gs://b/y.pdf", "document": "Circular 2019-15",
                      "clause": None, "page": 7, "snippet": "x"}]


def test_citation_snippet_prefers_answer_strips_tags_and_truncates():
    """The snippet is the first extractive answer, without HTML tags, at most 300 characters."""
    long = "<b>word</b> " * 100
    cites = result_citations([{"title": "t", "extractive_answers": [long], "snippets": ["other"]}])
    assert cites[0]["snippet"].startswith("word word") and "<" not in cites[0]["snippet"]
    assert len(cites[0]["snippet"]) == 300


def test_citation_without_text_or_page():
    """No snippets, no answers and a non-numeric page give an empty snippet and page None."""
    cites = result_citations([{"title": "t", "page": "n/a"}])
    assert cites[0]["snippet"] == "" and cites[0]["page"] is None and cites[0]["clause"] is None


# ---------------------------------------------------------------- archive.py: request and client


def test_serving_config_path():
    """The serving config names project, location and engine in the Discovery Engine path."""
    assert serving_config("p", "eu", "e") == ("projects/p/locations/eu/collections/default_collection/engines/e"
                                              "/servingConfigs/default_search")


def test_request_without_language_and_k_bounds(monkeypatch):
    """No language sends empty language codes; k sets both the page size and the summary result count."""
    monkeypatch.setenv("THULA_SEARCH_ENGINE", "eng-x")
    monkeypatch.setenv("THULA_SEARCH_LOCATION", "eu")
    settings.cache_clear()
    try:
        req = build_search_request("appeal board", None, 7)
        assert "/locations/eu/" in req.serving_config and "/engines/eng-x/" in req.serving_config
        assert req.query == "appeal board" and req.page_size == 7 and req.language_code == ""
        css = req.content_search_spec
        assert css.summary_spec.summary_result_count == 7 and css.summary_spec.language_code == ""
        assert css.snippet_spec.return_snippet and css.extractive_content_spec.max_extractive_segment_count == 1
        assert css.summary_spec.ignore_adversarial_query and css.summary_spec.ignore_jail_breaking_query
        assert css.summary_spec.ignore_non_summary_seeking_query
        assert build_search_request("q", "si").page_size == 5  # default k
    finally:
        settings.cache_clear()


@pytest.mark.parametrize("location,endpoint", [("global", None), ("eu", "eu-discoveryengine.googleapis.com")])
def test_client_endpoint_follows_search_location(monkeypatch, location, endpoint):
    """The global engine uses the default endpoint; a regional engine uses its regional endpoint."""
    seen = {}

    class FakeClient:
        def __init__(self, client_options=None):
            seen["opts"] = client_options

    monkeypatch.setattr(de, "SearchServiceClient", FakeClient)
    monkeypatch.setenv("THULA_SEARCH_LOCATION", location)
    settings.cache_clear()
    try:
        archive_mod._client()
    finally:
        settings.cache_clear()
    got = seen["opts"].api_endpoint if seen["opts"] is not None else None
    assert got == endpoint


# ---------------------------------------------------------------- archive.py: response parsing


def _result(rid, derived):
    from google.protobuf import struct_pb2

    s = struct_pb2.Struct()
    s.update(derived)
    doc = de.Document(id=rid)
    doc._pb.derived_struct_data.CopyFrom(s)
    return de.SearchResponse.SearchResult(id=rid, document=doc)


def test_parse_without_summary_or_results():
    """An empty response has no answer, no skipped reasons, no references and no citations."""
    out = parse_search_response(de.SearchResponse())
    assert out == {"answer": None, "summary_skipped": [], "citations": [], "summary_references": [], "results": []}


def test_parse_drops_empty_snippets_and_reads_snake_case_page():
    """Empty snippets and answers are dropped; the page comes from the first answer that has one."""
    resp = de.SearchResponse(results=[_result("d1", {
        "title": "Some file", "link": "gs://b/NTTP-20-2007-en.pdf",
        "snippets": [{"snippet": ""}, {"snippet": OVER_55}, {"status": "NO_SNIPPET"}],
        "extractive_answers": [{"content": ""}, {"content": "an answer", "page_number": "4"}]})])
    r = parse_search_response(resp)["results"][0]
    assert r["snippets"] == [OVER_55] and r["extractive_answers"] == ["an answer"] and r["page"] == "4"
    assert r["document"] == EN and r["clause"] == "3.4 (i)"  # file name in the link, not the title


def test_parse_result_without_derived_data():
    """A result whose document carries no derived data is kept, with no page, no text and no clause."""
    resp = de.SearchResponse(results=[de.SearchResponse.SearchResult(id="d2", document=de.Document(id="d2"))])
    out = parse_search_response(resp)
    r = out["results"][0]
    assert r["id"] == "d2" and r["snippets"] == [] and r["page"] is None and r["clause"] is None
    assert out["citations"][0]["clause"] is None and out["citations"][0]["snippet"] == ""


def test_parse_preserves_summary_skipped_reasons():
    """A skipped summary preserves each distinct reason from the response in order."""
    S = de.SearchResponse
    reason = S.Summary.SummarySkippedReason
    reasons = [reason.ADVERSARIAL_QUERY_IGNORED, reason.NON_SUMMARY_SEEKING_QUERY_IGNORED]
    resp = S(summary=S.Summary(summary_skipped_reasons=reasons))
    out = parse_search_response(resp)
    assert out["answer"] is None
    assert out["summary_skipped"] == [str(r) for r in reasons]


# ---------------------------------------------------------------- archive.py: archive_search


def _hit(clause="2.5", page=3):
    return {"id": f"nttp-2007-en:{clause}", "circular_id": "nttp-2007-en", "clause": clause, "document": "NTTP",
            "page": page, "text": "The Appeal Board should consist of", "score": 0.91}


def test_stub_fallback_forwards_arguments_and_shapes_output(monkeypatch):
    """Stub mode searches the clause index with the language, k and store given, and maps hits to citations."""
    calls = []
    sentinel = object()
    monkeypatch.setattr(archive_mod, "search_clauses", lambda q, **kw: calls.append((q, kw)) or [_hit()])
    out = archive_search("appeal board", language="si", k=3, store=sentinel)
    assert calls == [("appeal board", {"language": "si", "k": 3, "store": sentinel})]
    assert out["engine"] == "local_clause_index" and out["fallback_reason"] == "stub mode"
    assert out["query"] == "appeal board" and out["language"] == "si" and out["answer"] is None
    assert out["citations"] == [{"title": "NTTP clause 2.5", "uri": None, "document": "nttp-2007-en",
                                 "clause": "2.5", "page": 3}]
    assert out["results"] == [{"id": "nttp-2007-en:2.5", "title": "NTTP - 2.5", "uri": None,
                               "snippets": ["The Appeal Board should consist of"], "extractive_answers": [],
                               "page": 3, "score": 0.91}]


def test_stub_mode_never_calls_vertex(monkeypatch):
    """Without live AI the Vertex client is not even created."""
    monkeypatch.setattr(archive_mod, "_client", lambda: pytest.fail("Vertex client created in stub mode"))
    monkeypatch.setattr(archive_mod, "search_clauses", lambda q, **kw: [])
    out = archive_search("q")
    assert out["engine"] == "local_clause_index" and out["citations"] == [] and out["results"] == []


def test_live_search_sends_language_and_k(monkeypatch, live):
    """Live mode sends the question's language and k to Vertex AI Search and reports the engine used."""
    sent = []

    class Pager:
        pages = iter([de.SearchResponse()])

    class Client:
        def search(self, request):
            sent.append(request)
            return Pager()

    monkeypatch.setattr(archive_mod, "_client", lambda: Client())
    out = archive_search("q?", language="ta", k=2)
    assert sent[0].language_code == "ta" and sent[0].page_size == 2
    assert out["engine"] == "vertex_ai_search" and out["language"] == "ta" and out["query"] == "q?"
    assert "fallback_reason" not in out


def test_live_falls_back_when_search_errors_and_names_the_error(monkeypatch, live):
    """A Vertex error degrades to the clause index, which still answers, and the reason names the error type."""

    class Client:
        def search(self, request):
            raise PermissionError("denied")

    monkeypatch.setattr(archive_mod, "_client", lambda: Client())
    monkeypatch.setattr(archive_mod, "search_clauses", lambda q, **kw: [_hit("3.2", 4)])
    out = archive_search("q?", language="en")
    assert out["engine"] == "local_clause_index"
    assert out["fallback_reason"] == "vertex_ai_search unavailable: PermissionError"
    assert out["citations"][0]["clause"] == "3.2" and out["language"] == "en"


def test_live_falls_back_when_search_returns_no_pages(monkeypatch, live):
    """A pager with no pages is treated as unavailable rather than an empty answer."""

    class Pager:
        pages = iter([])

    class Client:
        def search(self, request):
            return Pager()

    monkeypatch.setattr(archive_mod, "_client", lambda: Client())
    monkeypatch.setattr(archive_mod, "search_clauses", lambda q, **kw: [])
    out = archive_search("q?")
    assert out["engine"] == "local_clause_index" and out["fallback_reason"].startswith("vertex_ai_search unavailable")


# ---------------------------------------------------------------- index.py (stub embeddings)


def _clauses(prefix, n, language="en"):
    return [{"clause": f"{i}", "text": f"{prefix} clause number {i} about appeal board and transfers",
             "language": language, "page": i, "document": prefix} for i in range(1, n + 1)]


def test_index_skips_textless_clauses_and_keys_by_circular():
    """Clauses without text are not indexed; ids are circular:clause and the given circular id wins."""
    s = MemoryStore()
    body = [{"clause": "1", "text": "appeal board", "circular_id": "wrong"}, {"clause": "2", "text": ""},
            {"clause": "3"}]
    assert index_clauses(body, circular_id="c1", store=s) == 1
    doc = s.get("clauses", "c1:1")
    assert doc["circular_id"] == "c1" and len(doc["embedding"]) == settings().embed_dim
    assert s.get("clauses", "c1:2") is None and s.get("clauses", "c1:3") is None


def test_reindexing_overwrites_instead_of_duplicating():
    """Indexing the same circular twice leaves one document per clause."""
    s = MemoryStore()
    index_clauses(_clauses("A", 3), circular_id="a", store=s)
    index_clauses(_clauses("A", 3), circular_id="a", store=s)
    assert len(search_clauses("appeal board", k=50, store=s)) == 3


def test_search_hits_have_public_fields_and_rounded_scores_best_first():
    """Hits carry id, public fields and a 4-dp score, best first, and never the embedding vector."""
    s = MemoryStore()
    index_clauses(_clauses("A", 4), circular_id="a", store=s)
    hits = search_clauses("appeal board transfers", k=4, store=s)
    assert all("embedding" not in h and h["id"].startswith("a:") and h["circular_id"] == "a" for h in hits)
    assert all(h["score"] == round(h["score"], 4) for h in hits)
    assert [h["score"] for h in hits] == sorted((h["score"] for h in hits), reverse=True)


@pytest.mark.parametrize("k,want", [(1, 1), (3, 3), (10, 4)])
def test_search_respects_k(k, want):
    """At most k hits, and all of them when k exceeds the index."""
    s = MemoryStore()
    index_clauses(_clauses("A", 4), circular_id="a", store=s)
    assert len(search_clauses("appeal board", k=k, store=s)) == want


def test_search_filters_by_circular_and_language():
    """The circular filter keeps only that circular's clauses (up to k); the language filter only that language."""
    s = MemoryStore()
    index_clauses(_clauses("A", 3), circular_id="a", store=s)
    index_clauses(_clauses("B", 3, language="si"), circular_id="b", store=s)
    only_b = search_clauses("appeal board", circular_id="b", k=2, store=s)
    assert len(only_b) == 2 and {h["circular_id"] for h in only_b} == {"b"}
    assert {h["circular_id"] for h in search_clauses("appeal board", language="si", k=10, store=s)} == {"b"}
    assert search_clauses("appeal board", language="si", circular_id="a", store=s) == []


def test_search_on_empty_index():
    """An empty clause index returns no hits."""
    assert search_clauses("anything", store=MemoryStore()) == []
