"""Scale demo: a second service (Sri Lanka Administrative Service) on the same rule schema and solver.

The rules (data/rulebooks/slas-demo.json) are hand-written and ILLUSTRATIVE, not compiled from a real SLAS circular.
The officers and stations (data/demo/slas/slas-demo.data.json) are synthetic. See docs/scale-demo.md.

The path is the app's own: seed_demo(data=...) -> rulebook add_rules + approve (schema validation and rule tests)
-> create_plan (the function behind POST /plans) -> solve_decomposed. Nothing is monkeypatched and no solver or
rules code was changed for this; `test_no_new_engine_code` checks the imports of this demo.
"""

import ast
import importlib.util
import json
from pathlib import Path

import pytest

from thula.rules.rulebook import run_rule_tests, validate_rule
from thula.service import data as data_svc
from thula.service import plans as plan_svc
from thula.service import rulebooks as rb_svc
from thula.store import MemoryStore

REPO = Path(__file__).resolve().parents[2]
RULEBOOK = REPO / "data" / "rulebooks" / "slas-demo.json"
DATA = REPO / "data" / "demo" / "slas" / "slas-demo.data.json"
GENERATOR = REPO / "data" / "demo" / "slas" / "generate.py"
RID = "slas-demo"

BOOK = json.loads(RULEBOOK.read_text("utf-8"))
RULES = BOOK["rules"]
MIN_YEARS = {"difficult": 2.0, "very_difficult": 2.0}  # SLASDEMO-min-service-hardship-2y
MIN_YEARS_DEFAULT = 3.0  # SLASDEMO-min-service-3y
FIRST_APPOINTMENT = {"non_popular", "difficult", "very_difficult"}  # SLASDEMO-first-appointment


@pytest.fixture(scope="module")
def built():
    st = MemoryStore()
    data_svc.seed_demo(st, data=json.loads(DATA.read_text("utf-8")))
    rb_svc.add_rules(st, RID, RULES, actor="scale-demo")
    for r in RULES:
        rb_svc.approve(st, RID, r["rule_id"], actor="demo-officer (scale demo)", note="illustrative, scale demo only")
    plan = plan_svc.create_plan(st, "scale-demo", rulebook_id=RID)  # default scenario, as the app uses
    res, inst, _ = plan_svc.result_for(st, plan["plan_id"])
    return st, plan, res, inst


# --------------------------------------------------------------------------- rulebook and data


def test_rulebook_is_labelled_illustrative_and_valid():
    assert BOOK["origin"] == "hand-written-illustrative"
    assert "not compiled from" in BOOK["note"] or "NOT compiled from" in BOOK["note"]
    assert 4 <= len(RULES) <= 8
    for r in RULES:
        assert validate_rule(r) == [], r["rule_id"]
        assert r["rule_id"].startswith("SLASDEMO-")
        assert r["applies_to"]["service"] == "Sri Lanka Administrative Service"
        assert r["title"].startswith("[Illustrative]")
        assert "illustrative" in r["interpretation_note"].lower()
        src = r["source"]
        assert "no source circular" in src["document"] and "no source circular" in src["quote"]
        assert "circular_no" not in src and "document_uri" not in src  # no invented circular reference
        assert all(t["pass"] for t in run_rule_tests(r)), r["rule_id"]


def test_dataset_is_synthetic_deterministic_and_teacher_shaped():
    spec = importlib.util.spec_from_file_location("slas_generate", GENERATOR)
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    assert gen.dump(gen.generate()) == DATA.read_text("utf-8")  # checked-in fixture == generator output

    d = json.loads(DATA.read_text("utf-8"))
    assert d["synthetic"] is True
    assert len(d["posts"]) == 40 and len(d["schools"]) == 20
    assert 50 <= len(d["teachers"]) <= 70
    for t in d["teachers"]:
        assert set(t) <= {"id", "post_id", "years_at_station", "home", "age", "pregnant", "hardship_years",
                          "service_years", "request", "home_area", "audit"}  # ids only, no names
        assert t["id"].startswith("O") and t["audit"] == {}
    assert all("(synthetic" in s["name"] and "(synthetic)" in s["zone"] for s in d["schools"])


# --------------------------------------------------------------------------- plan


def test_plan_solves_with_every_stage_optimal(built):
    _, plan, res, inst = built
    assert [s["name"] for s in plan["stages"]] == ["place_recruits", "fill_classrooms", "release_teachers",
                                                   "respect_people"]
    assert all(s["optimal"] for s in plan["stages"])
    assert all(s.optimal for s in res.stages)
    assert plan["stages"][0]["value"] == 0  # every new entrant placed
    assert plan["counts"]["granted"] > 0 and plan["counts"]["recruits_placed"] == len(inst.recruits) > 0
    # the plan used the SLAS rulebook only (the teachers' NTTP rulebook is also in the store, untouched)
    assert plan["rulebook_id"] == RID and len(plan["rule_keys"]) == len(RULES)
    assert all(k.startswith(f"{RID}:SLASDEMO-") for k in plan["rule_keys"])
    assert all(v.startswith("SLASDEMO-") for v in res.policy.rule_ids.values())


def test_every_rule_is_respected(built):
    _, plan, res, inst = built
    schools, posts = inst.schools, inst.posts
    moved = [t for t in inst.teachers if res.assignment[t.id] != t.post_id]
    assert moved and {t.id for t in moved} == res.granted

    for t in inst.teachers:
        dest = res.assignment[t.id]
        if t.request is None:
            assert dest == t.post_id  # no unrequested moves
            continue
        if dest == t.post_id:
            continue
        cur, new = posts[t.post_id], posts[dest]
        # SLASDEMO-same-role-language
        assert (new.subject, new.medium) == (cur.subject, cur.medium)
        # moves only to a station the officer asked for
        assert new.school_id in t.request.preferred_schools
        # SLASDEMO-min-service-3y / -hardship-2y, by the class of the station being left
        need = MIN_YEARS.get(schools[cur.school_id].school_class, MIN_YEARS_DEFAULT)
        assert t.years_at_station >= need, (t.id, t.years_at_station, need)

    # SLASDEMO-first-appointment: new entrants only at non-popular, difficult or very difficult stations
    for r in inst.recruits:
        dest = res.assignment[r.id]
        assert dest is not None
        assert schools[posts[dest].school_id].school_class in FIRST_APPOINTMENT
        assert (posts[dest].subject, posts[dest].medium) == (r.subject, r.medium)

    # SLASDEMO-reason-priority + SLASDEMO-hardship-credit: stage-2 points are exactly the rulebook's formula
    rp = next(r for r in RULES if r["rule_id"] == "SLASDEMO-reason-priority")["params"]
    hc = next(r for r in RULES if r["rule_id"] == "SLASDEMO-hardship-credit")["params"]
    for tid, got in res.priority.items():
        t = inst.teacher_by_id[tid]
        pts = rp["points_per_year_waited"] * t.request.years_waited
        if t.request.evidence_ok:
            pts += rp["points"].get(t.request.reason, 0)
        pts += sum(per * min(t.hardship_years.get(c, 0.0), hc["cap_years"]) for c, per in hc["points_per_year"].items())
        assert got == int(round(pts * 100)) + 1, tid

    # every refusal is explained by an SLAS rule, never by a teachers' rule or the scenario
    ruled = res.eligibility.ruled_out
    assert ruled, "the demo data should exercise at least one hard rule"
    assert all(r.rule_id.startswith("SLASDEMO-") for r in ruled)
    assert any(r.rule_id.startswith("SLASDEMO-min-service") for r in ruled)


def test_no_new_engine_code():
    """The demo reaches the engine only through existing public service functions: no new solver or rule code.

    Proof in git: the commit that adds this demo changes nothing under api/thula/solver or api/thula/rules
    (`git show --stat <commit> -- api/thula/solver api/thula/rules` is empty; see docs/scale-demo.md).
    """
    allowed = {"thula.rules.rulebook", "thula.service", "thula.service.data", "thula.service.plans",
               "thula.service.rulebooks", "thula.store"}
    for path in (Path(__file__), GENERATOR):
        tree = ast.parse(path.read_text("utf-8"))
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert {m for m in mods if m.startswith("thula")} <= allowed, path
        # no monkeypatching of engine internals (e.g. engine.USE_LP = ...)
        assert not any(isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) for n in ast.walk(tree)), path
    assert not list((REPO / "api" / "thula").rglob("*slas*"))  # no SLAS-specific module in the app
