"""eval/assistant_grounding: stub run end to end (no model, no Vertex call), local checks, Vertex result mapping."""

import importlib.util
import json
from types import SimpleNamespace

import pytest

from thula.config import REPO, settings
from thula.store import get_store

_spec = importlib.util.spec_from_file_location("eval_assistant_grounding", REPO / "eval/assistant_grounding/run.py")
ag = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ag)


def test_clause_refs_and_abstention():
    assert ag.clause_refs("See clause 3.2 (page 4) and clauses 3.4(v) and 3.4 ( VII ).") == ["3.2", "3.4 (v)", "3.4 (vii)"]
    assert ag.clause_refs('Section 4.1 says: "in accordance with sections 3.1 and 3.2 in Chapter III"') == ["4.1"]
    assert ag.clause_refs("You must serve 3 years; see 01.01.2007.") == []
    assert ag.abstains("Circular 20/2007 does not mention a transport allowance.")
    assert ag.abstains("I could not find this in the circular.")
    assert ag.abstains("Offline demo mode: no matching clause found in the indexed circulars.")
    assert not ag.abstains('Teachers over 55 "should not be transferred other than upon their requests" (clause 3.4 (i)).')


def test_stub_run_is_labelled_and_never_scores(tmp_path, monkeypatch):
    if settings().ai_live:
        pytest.skip("stub-mode test")

    def boom(*a, **k):
        raise AssertionError("Vertex scoring must not run in stub mode")

    monkeypatch.setattr(ag, "vertex_grounding", boom)
    before = get_store()
    out = tmp_path / "ag.json"
    res = ag.run(out=out)
    assert get_store() is before  # the eval restores the global store
    saved = json.loads(out.read_text("utf-8"))
    assert saved["eval"] == "assistant_grounding" and saved["mode"] == "stub"
    assert saved["warning"].startswith("STUB") and saved["summary"]["warning"].startswith("STUB")
    assert saved["grounding"] is None and saved["summary"]["grounding_mean"] is None
    loc = res["local"]
    assert res["request_errors"] == 0 and loc["answerable"] >= 25 and loc["unanswerable"] >= 3
    assert loc["has_citation_rate"] == 1.0 and loc["citations_valid_rate"] == 1.0  # offline path cites real clauses
    rows = {r["id"]: r for r in saved["rows"]}
    assert rows["ag-01"]["offline"] and rows["ag-01"]["cites_gold"] and rows["ag-01"]["context_source"].startswith("cited_clauses")
    assert "03 years" in rows["ag-01"]["context"]  # context is the cited clause text from the circular


def test_context_falls_back_to_retrieved_snippets():
    clauses = ag.load_clauses()
    resp = {"answer": "Three years in a difficult school.", "citations": [{"title": "NTTP", "uri": "gs://x"}],
            "tool_results": [{"tool": "archive_search", "response": {"results": [
                {"snippets": ["In a very difficult or difficult school -03 years"], "extractive_answers": []}]}}]}
    row = ag.local_row({"id": "x", "question": "q", "answerable": True, "gold_clauses": ["3.2"]}, resp, clauses)
    assert row["context_source"] == "retrieved_snippets" and "03 years" in row["context"]
    assert row["has_citation"] and not row["cites_gold"] and not row["citations_valid"]
    bare = ag.local_row({"id": "y", "question": "q", "answerable": True, "gold_clauses": ["3.2"]},
                        {"answer": "Three years."}, clauses)
    assert bare["context_source"] == "none" and not bare["has_citation"]


def test_parse_vertex_result_maps_cases_in_order():
    mr = lambda s, e=None: {"grounding_v1": SimpleNamespace(score=s, explanation="why", error_message=e)}  # noqa: E731
    cand = lambda m: SimpleNamespace(response_candidate_results=[SimpleNamespace(metric_results=m)])  # noqa: E731
    result = SimpleNamespace(
        summary_metrics=[SimpleNamespace(mean_score=0.5)],
        eval_case_results=[SimpleNamespace(eval_case_index=1, **vars(cand(mr(0.0)))),
                           SimpleNamespace(eval_case_index=0, **vars(cand(mr(1.0))))])
    per, mean = ag.parse_vertex_result(result, 3)
    assert [p["score"] for p in per] == [1.0, 0.0, None] and per[2]["error"] == "no result" and mean == 0.5


def test_vertex_grounding_with_a_fake_sdk(monkeypatch):
    """The live scoring path against a stand-in SDK: what is sent, how scores come back. No network."""
    import sys

    sent = {}

    class Evals:
        def evaluate(self, *, dataset, metrics):
            sent.update(df=dataset.eval_dataset_df, metrics=metrics)
            mr = SimpleNamespace(score=1.0, explanation="supported", error_message=None)
            return SimpleNamespace(summary_metrics=[SimpleNamespace(mean_score=1.0)], eval_case_results=[
                SimpleNamespace(eval_case_index=0,
                                response_candidate_results=[SimpleNamespace(metric_results={"grounding": mr})])])

    class Client:
        def __init__(self, *, project, location):
            sent.update(project=project, location=location)
            self.evals = Evals()

    fake = SimpleNamespace(Client=Client, types=SimpleNamespace(
        EvaluationDataset=lambda eval_dataset_df: SimpleNamespace(eval_dataset_df=eval_dataset_df),
        RubricMetric=SimpleNamespace(GROUNDING="RUBRIC_GROUNDING"), PrebuiltMetric=SimpleNamespace()))
    monkeypatch.setitem(sys.modules, "vertexai", fake)
    monkeypatch.setitem(sys.modules, "agentplatform", None)  # import fails -> vertexai.Client

    clauses = ag.load_clauses()
    rows = [ag.local_row({"id": "a", "question": "Minimum years in a difficult school?", "answerable": True,
                          "gold_clauses": ["3.2"]}, {"answer": "Three years (clause 3.2)."}, clauses),
            ag.local_row({"id": "b", "question": "q", "answerable": True, "gold_clauses": ["3.2"]},
                         {"answer": "Three years."}, clauses),
            ag.local_row({"id": "c", "question": "Maternity leave?", "answerable": False, "gold_clauses": []},
                         {"answer": "The circular does not cover maternity leave."}, clauses)]
    g = ag.vertex_grounding(rows, ["GROUNDING"], "p1", "us-central1")
    assert sent["metrics"] == ["RUBRIC_GROUNDING"] and (sent["project"], sent["location"]) == ("p1", "us-central1")
    assert len(sent["df"]) == 1 and "03 years" in sent["df"].iloc[0]["context"]  # only the row with context is sent
    assert rows[0]["grounding"]["score"] == 1.0 and rows[1]["grounding"]["score"] == 0.0  # uncited answer scores 0
    assert "grounding" not in rows[2] and rows[2]["abstained"]
    assert g["grounding_mean"] == 0.5 and g["meets_target"] is False and g["target"] == 0.9


def test_abstention_phrasings_seen_live():
    m = ag
    assert m.abstains("I do not know the specific penalty for refusing to report to a new school after a transfer, "
                      "as the circular archive returned no matching policy rules or citations on this topic.")
    assert not m.abstains("Teachers over 55 should not be transferred other than upon their requests (clause 3.4 (i)).")
    ctx = m.retrieved_snippets({"tool_results": [{"tool": "archive_search", "response": {"results": [
        {"title": "NTTP-20-2007-en", "page": 4, "snippets": ["<b>Pregnant</b> teachers should not be&nbsp;moved"],
         "extractive_answers": []},
        {"title": "NTTP-20-2007-si", "page": 2, "snippets": ["No snippet is available for this page."]}]}}]})
    assert ctx == ["[NTTP-20-2007-en page 4] Pregnant teachers should not be moved"]


def test_citations_from_the_sinhala_or_tamil_issue_are_not_checked_against_the_english_clauses():
    resp = {"answer": "See clause 3.2.", "citations": [
        {"document": "NTTP-20-2007-ta", "clause": "3.2 (i)"},
        {"document": "NTTP-20-2007-en", "clause": "3.4 (i)"},
        {"document": "nttp-2007-en", "clause": "2.5"}]}
    assert ag.cited_clauses(resp) == ["3.4 (i)", "2.5", "3.2"]
