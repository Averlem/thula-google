"""Unit tests: MemoryStore semantics, demo data service, plan service, synthetic generator and the AI client.

Offline only (THULA_MODE=local THULA_AI_MODE=stub). The genai client is faked; FirestoreStore is never exercised.
"""
from __future__ import annotations

import copy
import json
import re
from collections import OrderedDict
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from google.genai import errors

from thula import ai as ai_mod
from thula import store as store_module
from thula import synth
from thula.config import settings
from thula.service import data as data_svc
from thula.service import plans as plans_svc
from thula.store import MemoryStore, cosine
from test_core_api import TINY, post, teacher


@pytest.fixture()
def st(monkeypatch):
    """A fresh MemoryStore seeded with the tiny district, with empty in-process caches."""
    monkeypatch.setattr(data_svc, "_cache", {})
    monkeypatch.setattr(plans_svc, "_cache", OrderedDict())
    s = MemoryStore()
    monkeypatch.setattr(store_module, "_store", s)
    data_svc.seed_demo(s, data=copy.deepcopy(TINY))
    return s


# =========================================================================== store


def test_audit_log_refuses_put_put_many_and_add():
    """put, put_many and add on audit_log raise PermissionError and write nothing."""
    s = MemoryStore()
    with pytest.raises(PermissionError):
        s.put("audit_log", "x", {"a": 1})
    with pytest.raises(PermissionError):
        s.put_many("audit_log", {"x": {"a": 1}})
    with pytest.raises(PermissionError):
        s.add("audit_log", {"a": 1})
    assert s.query("audit_log") == []


@pytest.mark.xfail(strict=True, reason="BUG: MemoryStore.clear() deletes audit_log; docs/security.md and "
                                       "FirestoreStore.clear skip it (append-only)")
def test_clear_skips_audit_log():
    """clear(["audit_log", ...]) leaves audit entries in place, as FirestoreStore.clear does."""
    s = MemoryStore()
    s.audit("u", "act", "t")
    s.put("plans", "p", {"x": 1})
    s.clear(["audit_log", "plans"])
    assert s.get("plans", "p") is None
    assert len(s.query("audit_log")) == 1


@pytest.mark.xfail(strict=True, reason="BUG: MemoryStore.audit() stores the caller's detail dict by reference, so "
                                       "later mutation rewrites the logged entry")
def test_audit_entry_is_not_changed_by_mutating_the_callers_detail():
    """An audit entry records detail as it was at audit() time."""
    s = MemoryStore()
    detail = {"note": "ok"}
    aid = s.audit("u", "approve_plan", "plan:P1", detail)
    detail["note"] = "rewritten"
    assert s.get("audit_log", aid)["detail"] == {"note": "ok"}


def test_audit_entries_keep_append_order_and_fields():
    """Audit entries come back in append order with actor, action, target, detail and a timestamp."""
    s = MemoryStore()
    ids = [s.audit("u", f"a{i}", f"t{i}", {"i": i} if i else None) for i in range(5)]
    rows = s.query("audit_log")
    assert [r["id"] for r in rows] == ids
    assert rows[0]["detail"] == {} and rows[3]["detail"] == {"i": 3}
    assert all(set(r) == {"id", "at", "actor", "action", "target", "detail"} for r in rows)
    assert len(set(ids)) == 5 and all(re.fullmatch(r"[0-9a-f]{20}", i) for i in ids)


def test_get_returns_a_copy_with_id_and_put_strips_id():
    """get() adds the id to a copy; put() never stores an 'id' field; top-level edits of a read do not leak back."""
    s = MemoryStore()
    s.put("c", "d1", {"id": "ignored", "v": 1})
    got = s.get("c", "d1")
    assert got == {"id": "d1", "v": 1}
    got["v"] = 99
    assert s.get("c", "d1")["v"] == 1
    assert "id" not in s._d["c"]["d1"]
    assert s.get("c", "missing") is None and s.get("nocoll", "x") is None


def test_put_merge_versus_replace():
    """merge=True updates fields in place; the default replaces the whole document."""
    s = MemoryStore()
    s.put("c", "d", {"a": 1, "b": 2})
    s.put("c", "d", {"b": 3, "c": 4}, merge=True)
    assert s.get("c", "d") == {"id": "d", "a": 1, "b": 3, "c": 4}
    s.put("c", "d", {"z": 0})
    assert s.get("c", "d") == {"id": "d", "z": 0}
    s.put("c", "new", {"k": 1}, merge=True)  # merge onto a missing document creates it
    assert s.get("c", "new") == {"id": "new", "k": 1}


def test_delete_and_clear_other_collections():
    """delete of a missing doc is a no-op; clear drops only the named collections."""
    s = MemoryStore()
    s.put("a", "1", {"v": 1})
    s.put("b", "1", {"v": 1})
    s.delete("a", "nope")
    s.delete("zzz", "nope")
    s.delete("a", "1")
    assert s.query("a") == []
    s.put("a", "2", {"v": 2})
    s.clear(["a", "never_existed"])
    assert s.query("a") == [] and len(s.query("b")) == 1


@pytest.mark.parametrize("where,expected", [
    ([("n", "==", 2)], {"b"}),
    ([("n", "!=", 2)], {"a", "c", "d"}),
    ([("n", "<", 2)], {"a"}),           # a document without the field never matches < <= > >=
    ([("n", "<=", 2)], {"a", "b"}),
    ([("n", ">", 1)], {"b", "c"}),
    ([("n", ">=", 3)], {"c"}),
    ([("n", "in", [1, 3])], {"a", "c"}),
    ([("tags", "array_contains", "x")], {"a", "c"}),
    ([("n", ">", 1), ("tags", "array_contains", "x")], {"c"}),  # conditions are ANDed
    ([("missing", "==", None)], {"a", "b", "c", "d"}),
])
def test_query_operators(where, expected):
    """Each where operator matches as documented, including missing fields."""
    s = MemoryStore()
    s.put_many("c", {"a": {"n": 1, "tags": ["x"]}, "b": {"n": 2, "tags": ["y"]}, "c": {"n": 3, "tags": ["x", "y"]},
                     "d": {"tags": "x"}})  # d: no n, tags not a list
    assert {r["id"] for r in s.query("c", where)} == expected


def test_query_unknown_operator_raises():
    """An unsupported operator is an error, not a silent match."""
    s = MemoryStore()
    s.put("c", "a", {"n": 1})
    with pytest.raises(KeyError):
        s.query("c", [("n", "~=", 1)])


def test_query_order_by_puts_missing_last_and_limit():
    """order_by sorts ascending with missing values last; descending reverses; limit truncates."""
    s = MemoryStore()
    s.put_many("c", {"a": {"n": 3}, "b": {"n": 1}, "c": {}, "d": {"n": 2}})
    assert [r["id"] for r in s.query("c", order_by="n")] == ["b", "d", "a", "c"]
    assert [r["id"] for r in s.query("c", order_by="n", descending=True)][1:] == ["a", "d", "b"]
    assert [r["id"] for r in s.query("c", order_by="n", limit=2)] == ["b", "d"]


def test_nearest_ranks_by_cosine_filters_and_skips_missing_vectors():
    """nearest() returns the top-k by cosine similarity, honours where, and skips docs without the vector."""
    s = MemoryStore()
    s.put_many("v", {"x": {"e": [1.0, 0.0], "lang": "en"}, "y": {"e": [0.6, 0.8], "lang": "en"},
                     "z": {"e": [0.0, 1.0], "lang": "si"}, "w": {"lang": "en"}, "o": {"e": [-1.0, 0.0], "lang": "en"}})
    out = s.nearest("v", "e", [1.0, 0.0], k=2)
    assert [d["id"] for d, _ in out] == ["x", "y"]
    assert out[0][1] == pytest.approx(1.0) and out[1][1] == pytest.approx(0.6)
    out = s.nearest("v", "e", [1.0, 0.0], k=5, where=[("lang", "==", "en")])
    assert [d["id"] for d, _ in out] == ["x", "y", "o"]
    assert out[-1][1] == pytest.approx(-1.0)
    assert cosine([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_json_backed_store_persists_and_reloads(tmp_path):
    """With a path every write is flushed; a new MemoryStore on the same file sees the data, including the audit log."""
    p = tmp_path / "sub" / "store.json"
    s = MemoryStore(p)
    s.put("c", "d", {"v": "සිංහල"})
    aid = s.audit("u", "a", "t")
    assert p.exists() and not p.with_suffix(".tmp").exists()
    s2 = MemoryStore(p)
    assert s2.get("c", "d")["v"] == "සිංහල" and s2.get("audit_log", aid)["action"] == "a"


# =========================================================================== data service


def test_data_version_is_none_without_meta_and_bump_is_unique(monkeypatch):
    """data_version is 'none' before seeding; bump_version gives a new value every call and keeps meta fields."""
    s = MemoryStore()
    monkeypatch.setattr(data_svc, "now_iso", lambda: "2026-01-01T00:00:00Z")
    assert data_svc.data_version(s) == "none"
    s.put("meta", "demo", {"district": "Test", "seed": 1, "data_version": "v0"})
    seen = {"v0"}
    for _ in range(5):
        data_svc.bump_version(s)
        seen.add(data_svc.data_version(s))
    assert len(seen) == 6
    m = s.get("meta", "demo")
    assert m["district"] == "Test" and m["seed"] == 1


def test_ensure_seeded_only_seeds_when_meta_is_missing(monkeypatch):
    """ensure_seeded calls seed_demo on an empty store and is a no-op once meta exists."""
    calls = []
    monkeypatch.setattr(data_svc, "seed_demo", lambda store: calls.append(store))
    s = MemoryStore()
    data_svc.ensure_seeded(s)
    assert calls == [s]
    s.put("meta", "demo", {"data_version": "v"})
    data_svc.ensure_seeded(s)
    assert len(calls) == 1


def test_seed_custom_data_marks_requests_confirmed_and_synthetic(st):
    """Seeded requests are keyed by teacher, confirmed, source synthetic, language from the post's medium."""
    reqs = {r["id"]: r for r in st.query("requests")}
    assert set(reqs) == {"kavitha", "suresh", "nimal"}
    assert all(r["teacher_id"] == k and r["status"] == "confirmed" and r["source"] == "synthetic"
               and r["language"] == "ta" for k, r in reqs.items())
    assert "request" not in st.get("teachers", "kavitha")  # the request lives only in `requests`
    meta = st.get("meta", "demo")
    assert meta["district"] == "Test" and meta["seed"] == settings().seed and meta["synthetic"] is True


def test_seed_language_follows_sinhala_medium():
    """A teacher on a Sinhala-medium post gets a request in 'si'."""
    data = copy.deepcopy(TINY)
    data["posts"].append(post("C", ["science", "si", "secondary"]))
    data["teachers"].append(teacher("si1", "C|science|si|secondary", 5, (6.9, 80.7),
                                     {"preferred_schools": ["A"], "reason": "other", "evidence_ok": True,
                                      "years_waited": 1}))
    s = MemoryStore()
    data_svc.seed_demo(s, data=data)
    assert s.get("requests", "si1")["language"] == "si"


def test_reseeding_custom_data_twice_keeps_counts_clears_plans_and_keeps_audit(st):
    """Custom data clears every demo collection (core included); counts stay; plans go; audit entries accumulate."""
    st.put("plans", "Pold", {"kind": "plan"})
    first_meta = st.get("meta", "demo")
    cleared = []
    real = st.clear
    st.clear = lambda colls: (cleared.append(list(colls)), real(colls))  # instance attribute, this store only
    out = data_svc.seed_demo(st, seed=17, data=copy.deepcopy(TINY))
    assert out == {"district": "Test", "seed": 17, "schools": 3, "posts": 5, "teachers": 4, "requests": 3,
                   "recruits": 1}
    assert set(data_svc.CORE_COLLECTIONS) <= set(cleared[0]) and cleared[0][0] == "meta"
    assert len(st.query("teachers")) == 4 and st.get("plans", "Pold") is None
    meta = st.get("meta", "demo")
    assert meta["seed_id"] != first_meta["seed_id"]
    assert [a["action"] for a in st.query("audit_log")].count("seed_demo") == 2


def test_generated_reseed_keeps_core_only_for_same_district_and_seed(monkeypatch):
    """With generated data, an unchanged (district, seed) keeps core collections; a new seed clears them."""
    monkeypatch.setattr(synth, "generate", lambda district, seed: copy.deepcopy(TINY) | {"district": district})
    s = MemoryStore()
    data_svc.seed_demo(s, district="Test", seed=5)
    cleared = []
    real = s.clear
    s.clear = lambda colls: (cleared.append(list(colls)), real(colls))
    data_svc.seed_demo(s, district="Test", seed=5)
    assert not set(data_svc.CORE_COLLECTIONS) & set(cleared[-1]) and "requests" in cleared[-1]
    data_svc.seed_demo(s, district="Test", seed=6)
    assert set(data_svc.CORE_COLLECTIONS) <= set(cleared[-1])
    assert s.get("meta", "demo")["seed"] == 6 and len(s.query("teachers")) == 4


def test_ensure_seeded_recovers_after_an_interrupted_reset(st, monkeypatch):
    """An interrupted reset leaves meta absent, so the next ensure_seeded restores data and requests."""
    def interrupt_write(collection, docs):
        raise OSError("interrupted after clear")

    with monkeypatch.context() as failing:
        failing.setattr(st, "put_many", interrupt_write)
        with pytest.raises(OSError, match="interrupted after clear"):
            data_svc.seed_demo(st, data=TINY)
    assert st.get("meta", "demo") is None
    assert st.query("requests") == []

    monkeypatch.setattr(synth, "generate", lambda district, seed: copy.deepcopy(TINY))
    data_svc.ensure_seeded(st)
    assert st.get("meta", "demo")["district"] == TINY["district"]
    assert {row["id"] for row in st.query("teachers")} == {t["id"] for t in TINY["teachers"]}
    assert {row["teacher_id"] for row in st.query("requests")} == {t["id"] for t in TINY["teachers"] if t["request"]}


def test_load_instance_is_cached_per_data_version(st):
    """Same data_version: the same Instance object; a write without a bump is not seen; bump_version reloads."""
    a = data_svc.load_instance(st)
    assert data_svc.load_instance(st) is a
    st.put("requests", "old", {"teacher_id": "old", "status": "submitted", "preferred_schools": ["A"]})
    assert data_svc.load_instance(st) is a and a.teacher_by_id["old"].request is None
    data_svc.bump_version(st)
    b = data_svc.load_instance(st)
    assert b is not a and b.teacher_by_id["old"].request.preferred_schools == ("A",)


@pytest.mark.parametrize("status,active", [("submitted", True), ("confirmed", True), ("withdrawn", False),
                                           ("draft", False), (None, False)])
def test_only_submitted_or_confirmed_requests_reach_the_instance(st, status, active):
    """requests is the source of truth: only submitted/confirmed requests become Teacher.request."""
    doc = {"teacher_id": "old", "preferred_schools": ["A"], "reason": "medical", "evidence_ok": False,
           "years_waited": 2}
    if status:
        doc["status"] = status
    st.put("requests", "old", doc)
    data_svc.bump_version(st)
    req = data_svc.load_instance(st).teacher_by_id["old"].request
    if active:
        assert req.preferred_schools == ("A",) and req.reason == "medical" and req.evidence_ok is False \
            and req.years_waited == 2.0
    else:
        assert req is None


def test_request_defaults_and_five_preference_cap(st):
    """A request is capped at 5 preferences and defaults reason/evidence/years when absent."""
    st.put("requests", "old", {"teacher_id": "old", "status": "confirmed",
                               "preferred_schools": ["A", "C", "X1", "X2", "X3", "X4", "X5"]})
    data_svc.bump_version(st)
    req = data_svc.load_instance(st).teacher_by_id["old"].request
    assert req.preferred_schools == ("A", "C", "X1", "X2", "X3")
    assert (req.reason, req.evidence_ok, req.years_waited) == ("other", True, 0.0)


def test_deleting_a_request_removes_it_from_the_next_instance(st):
    """Withdrawing (deleting) a seeded request leaves that teacher without a request after the bump."""
    assert data_svc.load_instance(st).teacher_by_id["kavitha"].request is not None
    st.delete("requests", "kavitha")
    data_svc.bump_version(st)
    inst = data_svc.load_instance(st)
    assert inst.teacher_by_id["kavitha"].request is None and inst.district == "Test"
    assert [t.id for t in inst.teachers] == sorted(t.id for t in inst.teachers)


def test_teacher_json_never_exposes_protected_attributes(st):
    """teacher_json drops the audit (gender, ethnicity) attributes."""
    t = data_svc.load_instance(st).teacher_by_id["kavitha"]
    assert t.audit and "audit" not in data_svc.teacher_json(t)


# =========================================================================== plans service


def test_create_plan_stores_draft_with_snapshot_and_items(st):
    """A new plan is a draft tied to the current data_version; stayers without a request get no plan item."""
    p = plans_svc.create_plan(st, "officer1")
    assert p["status"] == "draft" and p["kind"] == "plan" and p["overrides"] == []
    assert p["data_version"] == data_svc.data_version(st) and p["rule_keys"]
    items = {i["person_id"]: i for i in st.query("plan_items", [("plan_id", "==", p["plan_id"])])}
    assert set(items) == {"kavitha", "suresh", "nimal", "R1"}  # "old" has no request and stays
    assert items["R1"]["kind"] == "recruit" and items["R1"]["granted"] is False
    assert any(a["action"] == "create_plan" and a["target"] == f"plan:{p['plan_id']}" for a in st.query("audit_log"))


def test_create_plan_without_approved_rules_is_refused(st):
    """A rulebook with no rules in force cannot be planned with (409)."""
    with pytest.raises(HTTPException) as e:
        plans_svc.create_plan(st, "o", rulebook_id="no-such-rulebook")
    assert e.value.status_code == 409


def test_unknown_scenario_fields_are_rejected(st):
    """Scenario keys outside the Scenario dataclass are a 422, not ignored."""
    with pytest.raises(HTTPException) as e:
        plans_svc.create_plan(st, "o", scenario={"bogus": 1})
    assert e.value.status_code == 422 and "bogus" in e.value.detail


def test_stale_plan_is_refused_after_data_change_on_a_cold_cache(st):
    """Once the data_version moves on, a plan not in the in-process cache cannot be re-solved (409)."""
    pid = plans_svc.create_plan(st, "o")["plan_id"]
    plans_svc._cache.clear()  # cold start
    plans_svc.result_for(st, pid)  # same data: re-solved deterministically
    plans_svc._cache.clear()
    data_svc.bump_version(st)
    with pytest.raises(HTTPException) as e:
        plans_svc.result_for(st, pid)
    assert e.value.status_code == 409
    with pytest.raises(HTTPException):
        plans_svc.why_not(st, pid, "nimal")


def test_cold_resolve_reproduces_the_plan(st):
    """A cold-cache re-solve on unchanged data gives the same assignment as the original solve."""
    pid = plans_svc.create_plan(st, "o")["plan_id"]
    warm = dict(plans_svc.result_for(st, pid)[0].assignment)
    plans_svc._cache.clear()
    assert dict(plans_svc.result_for(st, pid)[0].assignment) == warm


def test_missing_plan_is_404(st):
    """get_plan, approve and result_for on an unknown id raise 404."""
    for fn in (lambda: plans_svc.get_plan(st, "Pnone"), lambda: plans_svc.approve(st, "Pnone", "o", "n"),
               lambda: plans_svc.result_for(st, "Pnone")):
        with pytest.raises(HTTPException) as e:
            fn()
        assert e.value.status_code == 404


def test_approve_records_who_when_and_note_and_audits(st):
    """Approval sets status, approver, time and note on the plan and writes an approve_plan audit entry."""
    pid = plans_svc.create_plan(st, "o")["plan_id"]
    p = plans_svc.approve(st, pid, "board1", "agreed")
    assert p["status"] == "approved" and p["approved_by"] == "board1" and p["approval_note"] == "agreed"
    assert p["approved_at"] and p["metrics"]  # merge kept the rest of the plan
    log = [a for a in st.query("audit_log") if a["action"] == "approve_plan"]
    assert log and log[-1]["actor"] == "board1" and log[-1]["detail"] == {"note": "agreed"}


def test_override_needs_a_reason_and_an_existing_item(st):
    """Blank reasons are 422; a person without a plan item is 404; nothing is logged for either."""
    pid = plans_svc.create_plan(st, "o")["plan_id"]
    with pytest.raises(HTTPException) as e:
        plans_svc.override(st, pid, "nimal", "B|science|ta|secondary", "   ", "o")
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        plans_svc.override(st, pid, "old", "A|science|ta|secondary", "reason", "o")
    assert e.value.status_code == 404
    assert not [a for a in st.query("audit_log") if a["action"] == "override"]
    assert st.get("plans", pid)["overrides"] == []


def test_overrides_are_logged_appended_and_drop_the_cached_result(st):
    """Each override updates the item, appends to the plan's list, is audited, and invalidates the cached solve."""
    pid = plans_svc.create_plan(st, "o")["plan_id"]
    assert pid in plans_svc._cache
    before = st.get("plan_items", f"{pid}:nimal")["to_post"]
    plans_svc.override(st, pid, "nimal", "A|science|ta|secondary", "stays: exam year", "board1")
    assert pid not in plans_svc._cache
    item = st.get("plan_items", f"{pid}:nimal")
    assert item["to_post"] == "A|science|ta|secondary" and item["to_school"] == "A" and item["moved"] is False
    assert item["overridden"]["from"] == before and item["overridden"]["by"] == "board1"
    plans_svc.override(st, pid, "nimal", "B|science|ta|secondary", "reconsidered", "board1")
    ov = st.get("plans", pid)["overrides"]
    assert [o["reason"] for o in ov] == ["stays: exam year", "reconsidered"]
    assert ov[1]["from"] == "A|science|ta|secondary" and st.get("plan_items", f"{pid}:nimal")["moved"] is True
    assert [a["action"] for a in st.query("audit_log")].count("override") == 2
    wn = plans_svc.why_not(st, pid, "nimal")
    assert wn["board_override"]["reason"] == "reconsidered"


def test_simulate_appeal_answers_without_a_resolve_when_it_can(st):
    """No request -> no_request; a school without a matching post -> ruled_out with the reason."""
    pid = plans_svc.create_plan(st, "o")["plan_id"]
    assert plans_svc.simulate_appeal(st, pid, "old", "A") == {"answer": "no_request"}
    out = plans_svc.simulate_appeal(st, pid, "nimal", "C")  # C has no science/ta/secondary post
    assert out["answer"] == "ruled_out" and out["school_id"] == "C" and "no post" in out["reason"]


def test_why_not_unknown_teacher_is_404(st):
    """why_not for a person not in the instance is 404."""
    pid = plans_svc.create_plan(st, "o")["plan_id"]
    with pytest.raises(HTTPException) as e:
        plans_svc.why_not(st, pid, "nobody")
    assert e.value.status_code == 404


def test_public_results_only_approved_plans_and_zone_filter(st):
    """Drafts are never public; the approved plan's schools are listed, filtered by zone when asked."""
    pid = plans_svc.create_plan(st, "o")["plan_id"]
    assert plans_svc.public_results(st)["plan_id"] is None
    plans_svc.approve(st, pid, "b", "ok")
    out = plans_svc.public_results(st)
    assert out["plan_id"] == pid and {r["school_id"] for r in out["schools"]} == {"A", "B", "C"}
    hatton = plans_svc.public_results(st, zone="Hatton")
    assert [r["school_id"] for r in hatton["schools"]] == ["A"]


# =========================================================================== synth


@pytest.fixture(scope="module")
def gen():
    return synth.generate("Nuwara Eliya", 3, calibrated=False)


def test_synthetic_people_are_ids_only(gen):
    """Teachers and recruits carry synthetic ids and attributes, never name-like fields."""
    t_keys = {"id", "post_id", "years_at_station", "home", "age", "pregnant", "hardship_years", "service_years",
              "request", "home_area", "audit"}
    r_keys = {"id", "subject", "medium", "level", "home", "merit", "home_area", "audit"}
    assert all(set(t) == t_keys and re.fullmatch(r"T\d{5}", t["id"]) for t in gen["teachers"])
    assert all(set(r) == r_keys and re.fullmatch(r"R\d{4}", r["id"]) for r in gen["recruits"])
    assert len({t["id"] for t in gen["teachers"]}) == len(gen["teachers"])
    req_keys = {"preferred_schools", "reason", "evidence_ok", "years_waited"}
    assert all(set(t["request"]) == req_keys for t in gen["teachers"] if t["request"])
    blob = json.dumps([gen["teachers"][:200], gen["recruits"][:200]])
    assert "name" not in blob


def test_synthetic_requests_and_audit_attributes_are_well_formed(gen):
    """Preferences are unique, exclude the teacher's own school; reasons and audit values come from fixed sets."""
    reasons = {r for r, _ in synth.REASONS}
    reqs = [t for t in gen["teachers"] if t["request"]]
    assert reqs
    for t in reqs:
        prefs = t["request"]["preferred_schools"]
        assert len(prefs) == len(set(prefs)) and t["post_id"].split("|")[0] not in prefs
        assert t["request"]["reason"] in reasons
    for p in gen["teachers"] + gen["recruits"]:
        assert set(p["audit"]) == {"gender", "ethnicity"}
        assert p["audit"]["gender"] in {"f", "m"} and p["audit"]["ethnicity"] in {"tamil", "sinhala", "other"}


def test_largest_remainder_and_span_helpers():
    """_largest_remainder hits the total exactly and respects the minimum; _span parses grade spans."""
    out = synth._largest_remainder([1.0, 1.0, 1.0], 10)
    assert sum(out) == 10 and sorted(out) == [3, 3, 4]
    out = synth._largest_remainder([0.0, 5.0], 3, minimum=2)
    assert sum(out) == 4 and min(out) >= 2  # total raised to minimum * n
    assert synth._largest_remainder([], 5) == []
    assert synth._span("Grd 1-13") == (1, 13) and synth._span("6-11") == (6, 11) and synth._span("odd") == (1, 13)


# =========================================================================== AI client


class FakeModels:
    def __init__(self, fail=None, text='{"ok": true}'):
        self.calls, self.fail, self.text = [], dict(fail or {}), text

    def generate_content(self, model, contents, config):
        self.calls.append((model, config.http_options.timeout))
        e = self.fail.get(model)
        if e is not None:
            raise e
        return SimpleNamespace(text=self.text)


def _api_error(code):
    cls = errors.ServerError if code >= 500 else errors.ClientError
    return cls(code, {"error": {"code": code, "message": "x", "status": "X"}})


def _live_ai(models, primary="gemini-3.8-flash", fallback="gemini-3.5-flash"):
    a = ai_mod.AI.__new__(ai_mod.AI)
    a.s = SimpleNamespace(model_flash=primary, model_fallback=fallback, ai_live=True)
    a.live, a._client = True, SimpleNamespace(models=models)
    a.usage, a.last_model = ai_mod.Counter(), None
    return a


@pytest.fixture()
def breaker(monkeypatch):
    """A fresh, closed breaker per test and no real sleeps."""
    b = ai_mod.Breaker()
    monkeypatch.setattr(ai_mod, "BREAKER", b)
    monkeypatch.setattr(ai_mod.time, "sleep", lambda s: None)
    return b


@pytest.mark.parametrize("exc,expected", [
    (_api_error(429), True), (_api_error(500), True), (_api_error(503), True), (_api_error(400), False),
    (_api_error(403), False), (_api_error(404), False), (TimeoutError(), True), (ValueError("x"), False),
])
def test_capacity_error_classification(exc, expected):
    """Only 429, 5xx and timeouts count as capacity errors."""
    assert ai_mod.capacity_error(exc) is expected


def test_httpx_timeout_is_a_capacity_error():
    """An httpx timeout (the per-attempt limit firing) counts as capacity."""
    import httpx

    assert ai_mod.capacity_error(httpx.ReadTimeout("slow"))


def test_timeout_on_primary_goes_to_fallback_with_the_same_per_attempt_limit(breaker):
    """A timed-out primary trips the breaker; the fallback attempt gets the task's own timeout too."""
    import httpx

    m = FakeModels(fail={"gemini-3.8-flash": httpx.ReadTimeout("slow")})
    assert _live_ai(m).generate_json("compile_rules", "p", {}) == {"ok": True}
    assert m.calls == [("gemini-3.8-flash", 150_000), ("gemini-3.5-flash", 150_000)]
    assert not breaker.closed()


def test_breaker_opens_for_120_seconds(monkeypatch):
    """trip() opens the breaker for BREAKER_OPEN_S seconds of monotonic time, then it closes."""
    now = [1000.0]
    monkeypatch.setattr(ai_mod.time, "monotonic", lambda: now[0])
    b = ai_mod.Breaker()
    assert b.closed()
    b.trip()
    assert ai_mod.BREAKER_OPEN_S == 120.0 and b.open_until == 1120.0
    now[0] = 1119.9
    assert not b.closed()
    now[0] = 1120.0
    assert b.closed()


def test_open_breaker_does_not_redirect_an_explicit_model(breaker):
    """With the breaker open, a call naming its model still goes to that model."""
    breaker.trip()
    m = FakeModels()
    a = _live_ai(m)
    a.generate_text("t", "p", model="gemini-3.5-flash-lite")
    a.generate_text("t", "p")
    assert [c[0] for c in m.calls] == ["gemini-3.5-flash-lite", "gemini-3.5-flash"]


def test_fallback_equal_to_primary_means_no_fallback(breaker):
    """When the fallback is the primary itself, a capacity error surfaces and the breaker stays closed."""
    m = FakeModels(fail={"gemini-3.8-flash": _api_error(503)})
    with pytest.raises(errors.ServerError):
        _live_ai(m, fallback="gemini-3.8-flash").generate_text("t", "p")
    assert len(m.calls) == 1 and breaker.closed()


def test_fallback_failure_surfaces_and_breaker_stays_open(breaker):
    """If the fallback also fails, its error surfaces (no third model) and the breaker remains tripped."""
    m = FakeModels(fail={"gemini-3.8-flash": _api_error(429), "gemini-3.5-flash": _api_error(500)})
    a = _live_ai(m)
    with pytest.raises(errors.ServerError):
        a.generate_text("t", "p")
    assert [c[0] for c in m.calls] == ["gemini-3.8-flash", "gemini-3.5-flash"]
    assert not breaker.closed() and a.usage == {} and a.last_model is None


def test_generate_json_retries_a_bad_request_on_the_primary_then_raises(breaker):
    """A 400 never switches models: generate_json retries it on the primary, then raises AIError."""
    m = FakeModels(fail={"gemini-3.8-flash": _api_error(400)})
    with pytest.raises(ai_mod.AIError, match="^extract_request: "):
        _live_ai(m).generate_json("extract_request", "p", {}, retries=2)
    assert [c[0] for c in m.calls] == ["gemini-3.8-flash"] * 3 and breaker.closed()


def test_generate_json_invalid_json_is_retried_then_raised(breaker):
    """Unparseable model output is retried retries+1 times and surfaced as AIError."""
    m = FakeModels(text="not json")
    with pytest.raises(ai_mod.AIError):
        _live_ai(m).generate_json("t", "p", {}, retries=1)
    assert len(m.calls) == 2


def test_usage_counts_each_model_that_answered(breaker):
    """usage counts answers per model across a primary answer and a later fallback answer; last_model tracks the latest."""
    m = FakeModels()
    a = _live_ai(m)
    a.generate_text("t", "p")
    assert a.last_model == "gemini-3.8-flash"
    m.fail["gemini-3.8-flash"] = _api_error(503)
    a.generate_text("t", "p")
    a.generate_text("t", "p")
    assert a.models_used() == {"gemini-3.8-flash": 1, "gemini-3.5-flash": 2}
    assert a.last_model == "gemini-3.5-flash"


def test_generate_text_returns_empty_string_for_no_text(breaker):
    """A response with text None becomes an empty string."""
    m = FakeModels(text=None)
    assert _live_ai(m).generate_text("t", "p") == ""


def _stub_ai(dim=16):
    a = ai_mod.AI.__new__(ai_mod.AI)
    a.s = SimpleNamespace(embed_dim=dim)
    a.live, a.usage, a.last_model = False, ai_mod.Counter(), None

    class NoNetwork:
        def __getattr__(self, name):
            raise AssertionError("stub mode touched the client")

    a._client = NoNetwork()
    return a


@pytest.mark.skipif(not __import__("os").environ.get("THULA_AI_MODE") == "stub", reason="needs THULA_AI_MODE=stub")
def test_stub_env_builds_an_offline_client():
    """With THULA_AI_MODE=stub the AI client is not live."""
    assert ai_mod.AI().live is False


def test_stub_mode_dispatches_by_task_and_never_calls_the_model(monkeypatch):
    """Stub mode returns the registered handler's output, passing prompt and schema; list prompts are JSON-encoded."""
    seen = []
    monkeypatch.setitem(ai_mod._STUBS, "unit_task", lambda p, s: seen.append((p, s)) or {"v": 1})
    a = _stub_ai()
    assert a.generate_json("unit_task", "hello", {"type": "object"}) == {"v": 1}
    assert a.generate_text("unit_task", ["a", 2]) == '{"v": 1}'
    assert seen == [("hello", {"type": "object"}), (json.dumps(["a", "2"]), None)]
    assert a.usage == {} and a.last_model is None


def test_stub_mode_without_a_registered_task_raises():
    """An unregistered task in stub mode is an AIError naming the task."""
    with pytest.raises(ai_mod.AIError, match="no_such_task_xyz"):
        _stub_ai().generate_json("no_such_task_xyz", "p", {})


def test_stub_embeddings_translation_and_speech_are_offline_and_deterministic():
    """Stub embeddings are unit-norm hashed vectors; translate and tts return marked placeholders."""
    a = _stub_ai(dim=32)
    v1, v2, v0 = a.embed(["transfer to Hatton", "transfer to Hatton", ""])
    assert v1 == v2 and len(v1) == 32 and sum(x * x for x in v1) == pytest.approx(1.0)
    assert v0 == [0.0] * 32
    assert v1 == ai_mod.hashed_embedding("TRANSFER to hatton", 32)  # case-insensitive tokens
    assert a.translate(["hi"], "si") == ["[auto->si] hi"]
    assert a.translate(["hi"], "ta", source="en") == ["[en->ta] hi"]
    audio, mime = a.tts("x", "si")
    assert mime == "audio/wav" and audio[:4] == b"RIFF"
