"""Gemini schema derivation, quote verification, postprocessing guards, stub compile + persistence."""

import json

import pytest

from thula.compiler.compile import (GOLD_PATH, gemini_rule_schema, new_job, postprocess, register_repo_circular,
                                    run_compile, verify_quote)
from thula.compiler.ocr import load_fixture
from thula.compiler.segment import segment
from thula.config import REPO, settings
from thula.rules.rulebook import validate_rule
from thula.store import MemoryStore, set_store

GOLD = json.loads(GOLD_PATH.read_text("utf-8"))["rules"]


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("THULA_MODE", "local")
    monkeypatch.setenv("THULA_LOCAL_DATA", str(tmp_path))
    settings.cache_clear()
    s = MemoryStore()
    set_store(s)
    yield s
    settings.cache_clear()


@pytest.fixture(scope="module")
def ocr_and_clauses():
    ocr = load_fixture(REPO / "data/circulars/NTTP-20-2007-en.pages.json")
    ocr.update(language="en", circular_no="20/2007", document="National Teacher Transfer Policy (2007)")
    return ocr, {c["clause"]: c for c in segment(ocr)}


def _keys(node, acc):
    if isinstance(node, dict):
        acc.update(node.keys())
        for v in node.values():
            _keys(v, acc)
    elif isinstance(node, list):
        for v in node:
            _keys(v, acc)
    return acc


def test_gemini_schema_is_gemini_friendly():
    """Flat (no per-kind anyOf): Vertex AI rejected the 15-way union with 400 INVALID_ARGUMENT (found live)."""
    import json

    sch = gemini_rule_schema()
    keys = _keys(sch, set())
    assert not keys & {"if", "then", "const", "$ref", "$defs", "allOf", "anyOf", "propertyNames", "$schema", "pattern"}
    rule = sch["properties"]["rules"]["items"]
    assert len(rule["properties"]["kind"]["enum"]) == 15
    params = rule["properties"]["params"]["properties"]
    assert set(params["points_per_year"]["properties"]) == {
        "more_popular", "popular", "non_popular", "difficult", "very_difficult"}
    assert "type" in rule["properties"]["strength"]
    assert len(json.dumps(sch)) < 12000


def test_params_of_another_kind_are_dropped_not_rejected(ocr_and_clauses):
    """The flat schema lets the model fill params of other kinds; they are dropped (and noted), never stored."""
    ocr, clauses = ocr_and_clauses
    g = next(x for x in GOLD if x["kind"] == "max_service_at_station")
    cand = {**g, "params": {**g["params"], "zone_overrides": {}}}
    accepted, rejected = postprocess([cand], clauses, ocr, "T")
    assert not rejected and "zone_overrides" not in accepted[0]["params"]
    assert "zone_overrides" in accepted[0]["interpretation_note"]


def test_every_gold_rule_quote_verifies(ocr_and_clauses):
    _, clauses = ocr_and_clauses
    for g in GOLD:
        ok, score = verify_quote(g["source"]["quote"], clauses[g["source"]["clause"]]["text"])
        assert ok, (g["rule_id"], score)


def test_quote_check_downgrades_paraphrase(ocr_and_clauses):
    ocr, clauses = ocr_and_clauses
    cand = json.loads(json.dumps(next(g for g in GOLD if g["rule_id"] == "NTTP2007-3.4i-over-55")))
    cand["source"]["quote"] = "Teachers older than 55 may only move if they ask."
    cand["status"] = "draft"
    acc, rej = postprocess([cand], clauses, ocr, "NTTP2007")
    assert not rej and acc[0]["status"] == "needs_interpretation"
    assert acc[0]["source"]["quote_verified"] is False and "Quote not found" in acc[0]["interpretation_note"]


def test_postprocess_rejects_bad_candidates_and_never_approves(ocr_and_clauses):
    ocr, clauses = ocr_and_clauses
    good = json.loads(json.dumps(GOLD[1])) | {"status": "approved", "approved_by": "x", "approved_at": "2026-01-01T00:00:00Z"}
    bad_clause = json.loads(json.dumps(GOLD[1]))
    bad_clause["source"]["clause"] = "9.9"
    bad_params = json.loads(json.dumps(GOLD[1])) | {"params": {"years": "three"}}
    acc, rej = postprocess([good, bad_clause, bad_params], clauses, ocr, "NTTP2007")
    assert [r["status"] for r in acc] == ["draft"] and "approved_by" not in acc[0]
    assert len(rej) == 2 and any("unknown clause" in e for e in rej[0]["errors"])
    assert all(validate_rule(r) == [] for r in acc)


def test_stub_compile_persists_drafts_and_job(store):
    cid = register_repo_circular(store)
    job = new_job(store, cid, "nttp-2007", "board-officer-01")
    out = run_compile(job, store=store)
    assert out["status"] == "done" and out["engine"] == "stub (gold labels)"
    assert out["counts"] == {"candidates": 14, "accepted": 14, "rejected": 0, "needs_interpretation": 4,
                             "quotes_verified": 14}
    rules = store.query("rules", [("rulebook_id", "==", "nttp-2007")])
    assert len(rules) == 14 and all(r["status"] != "approved" for r in rules)
    assert store.get("rules", "nttp-2007:NTTP2007-3.4vii-no-excess:v1")["source"]["page"] == 5
    assert store.get("circular_pages", f"{cid}:4")["lines"][0]["text"] == "3.2 Period of Service"
    assert len(store.query("clauses")) == 37
    assert any(a["action"] == "compile_circular" for a in store.query("audit_log"))
    # recompiling creates version 2 that supersedes version 1
    run_compile(new_job(store, cid, "nttp-2007", "board-officer-01"), store=store)
    v2 = store.get("rules", "nttp-2007:NTTP2007-3.4vii-no-excess:v2")
    assert v2["version"] == 2 and v2["supersedes"] == "nttp-2007:NTTP2007-3.4vii-no-excess:v1"


def test_compile_error_is_recorded(store):
    store.put("circulars", "c1", {"document": "X", "circular_no": "99/2099", "language": "en", "local_path": "/nope.pdf"})
    job = new_job(store, "c1", "rb", "t")
    with pytest.raises(FileNotFoundError):
        run_compile(job, store=store)
    assert store.get("jobs", job)["status"] == "error"


def test_age_rule_without_an_age_needs_interpretation(ocr_and_clauses):
    ocr, clauses = ocr_and_clauses
    g = next(x for x in GOLD if x["kind"] == "no_involuntary_transfer" and x["params"].get("condition") == "age_over")
    cand = {**g, "status": "draft", "params": {"condition": "age_over"}}
    accepted, _ = postprocess([cand], clauses, ocr, "T")
    assert accepted[0]["status"] == "needs_interpretation" and "age limit" in accepted[0]["interpretation_note"]


def test_system_prompt_defines_every_kind():
    """The model picked 'procedural' for enforceable clauses when kinds were only listed by name (9 Dec live run):
    the prompt must say what each kind is for, and stay free of the circular's own wording."""
    from thula.compiler.compile import _system
    from thula.rules.rulebook import schema as rule_schema

    text = _system()
    for kind in rule_schema()["$defs"]["kind"]["enum"]:
        assert f"  {kind}:" in text or f"  {kind} /" in text or f"/ {kind}:" in text, kind
    assert "over 55" not in text and "salary increment" not in text
