"""Vertex AI Search results are matched back to the circular's clauses, so Sahaya and the web app can cite clauses."""

from google.cloud import discoveryengine_v1 as de

from thula.retrieval.archive import parse_search_response
from thula.retrieval.clauses import attach_clauses, circular_clauses, match_clauses, result_citations, stem_for

EN = "NTTP-20-2007-en"


def test_clauses_load_from_the_repo_transcription():
    cl = {c["clause"] for c in circular_clauses(EN)}
    assert {"3.2", "3.4 (i)", "3.4 (vi)", "4.1"} <= cl and "preamble" not in cl
    assert circular_clauses("no-such-circular") == ()


def test_stem_from_the_file_name_in_title_or_link_never_from_the_language():
    assert stem_for({"title": "NTTP-20-2007-ta"}, None) == "NTTP-20-2007-ta"
    assert stem_for({"uri": "gs://b/circulars/NTTP-20-2007-si.pdf"}, "en") == "NTTP-20-2007-si"
    # another circular in the archive must not be cited with this circular's clause numbers
    assert stem_for({"title": "Circular 2019-15", "uri": "gs://b/circulars/2019-15-en.pdf"}, "en") is None
    assert stem_for({"title": "NTTP 2007"}, "en") is None


def test_snippets_map_to_the_clause_that_holds_them():
    # Snippet text as Vertex AI Search returned it in the 9 Dec live run (table columns split by OCR, <b> marks).
    cases = {
        "Teachers who are over 55 years of age should not be <b>transferred</b> except on their own request": "3.4 (i)",
        "In instances where a teacher who has obtained a transfers forwards an appeal against such transfer":
            "3.4 (vi)",
        "Namely , In a very difficult or difficult school In a Non - congenial school -03 years ( Minimum )": "3.2",
        "However in the case of a transfer to be made owing to any disciplinary": "2.4 (i)",
    }
    for text, want in cases.items():
        assert match_clauses(text, circular_clauses(EN))[0] == want, text


def test_weak_or_short_text_gets_no_clause():
    assert match_clauses("the of and", circular_clauses(EN)) == []
    assert match_clauses("quantum chromodynamics lattice gauge renormalisation", circular_clauses(EN)) == []


def test_page_breaks_a_tie_and_citations_carry_clause_and_page():
    res = attach_clauses([{"id": "d1", "title": EN, "uri": "gs://b/x.pdf", "page": "4", "extractive_answers": [],
                           "snippets": ["Teachers who are over 55 years of age should not be transferred"]}])
    assert res[0]["clause"] == "3.4 (i)" and res[0]["document"] == EN
    cite = result_citations(res)[0]
    assert cite == {"title": EN, "uri": "gs://b/x.pdf", "document": EN, "clause": "3.4 (i)",
                    "page": 4, "snippet": "Teachers who are over 55 years of age should not be transferred"}


def test_parse_response_cites_by_clause():
    from google.protobuf import struct_pb2

    derived = struct_pb2.Struct()
    derived.update({"title": EN, "link": "gs://b/NTTP-20-2007-en.pdf",
                    "snippets": [{"snippet": "In the case of a teacher completing the compulsory period of service in "
                                             "a difficult school an additional salary increment"}],
                    "extractive_answers": [{"content": "an additional salary increment annually", "pageNumber": "4"}]})
    doc = de.Document(id="d1")
    doc._pb.derived_struct_data.CopyFrom(derived)
    out = parse_search_response(de.SearchResponse(results=[de.SearchResponse.SearchResult(id="d1", document=doc)]))
    assert [c["clause"] for c in out["citations"]][0] == "3.3"
    assert out["results"][0]["clauses"][0] == "3.3"
