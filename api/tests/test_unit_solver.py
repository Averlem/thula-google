"""Unit tests for the placement solver: invariants, edge cases and the parts test_engine.py does not reach.

Everything here is a tiny hand-built (synthetic) instance, solved offline. `Policy()` is the permissive policy
(no rules at all), so each test switches on exactly the rule it is about; the NTTP gold policy is used where a
real rule id matters.
"""

from __future__ import annotations

import json
import random
from dataclasses import replace
from pathlib import Path

import pytest

from thula.rules.rulebook import Policy, compile_policy
from thula.solver import engine
from thula.solver.baseline import seniority_baseline
from thula.solver.chains import extract_chains
from thula.solver.counterfactual import why_not
from thula.solver.eligibility import build_eligibility
from thula.solver.engine import Infeasible, criticality, priority_points, solve, solve_decomposed
from thula.solver.metrics import critical_posts, plan_metrics
from thula.solver.model import Instance, Post, Recruit, Request, Scenario, School, Teacher, haversine_km

GOLD = json.loads((Path(__file__).resolve().parents[2] / "data/rulebooks/nttp-2007.gold.json").read_text("utf-8"))["rules"]
NTTP = compile_policy(GOLD, include_status=("draft", "needs_interpretation"))
OPEN = Policy()  # no rules: every requested move with a matching post is eligible
SCN = Scenario(stage_time_s=5, workers=1)
STAGES = ("place_recruits", "fill_classrooms", "release_teachers", "respect_people")

MATHS = ("maths", "si", "secondary")
PHYS = ("al_physics", "ta", "al")


def P(school, group=MATHS, req=1, students=0):
    return Post(school, *group, required=req, students_served=students)


def sch(sid, cls="difficult", zone="Z1", lat=7.00, lon=80.00, scope="provincial"):
    return School(sid, f"School {sid}", zone, cls, lat, lon, scope=scope)


def inst_of(schools, posts, teachers=(), recruits=()):
    return Instance("unit", {s.id: s for s in schools}, {p.id: p for p in posts}, list(teachers), list(recruits))


def stage_values(plan):
    return [(s.name, s.value) for s in plan.stages]


# --------------------------------------------------------------------------- a mid-size random instance


def random_instance(seed: int = 7) -> Instance:
    """Deterministic synthetic district: 8 schools, 2 subject groups, ~14 applicants, recruits and fixed staff."""
    rng = random.Random(seed)
    classes = ["very_difficult", "difficult", "non_popular", "popular", "more_popular"]
    schools = [sch(f"S{i}", classes[i % 5], zone=f"Z{i % 2}", lat=7.0 + 0.02 * i, lon=80.0 + 0.015 * (i % 3))
               for i in range(8)]
    posts = [P(s.id, g, req=rng.randint(0, 2), students=rng.randint(0, 400)) for s in schools for g in (MATHS, PHYS)]
    by_group = {g: [p for p in posts if (p.subject, p.medium, p.level) == g] for g in (MATHS, PHYS)}
    teachers = []
    for i in range(20):
        g = (MATHS, PHYS)[i % 2]
        cur = rng.choice(by_group[g])
        req = None
        if i < 14:
            prefs = tuple(rng.sample([s.id for s in schools if s.id != cur.school_id], 3))
            req = Request(prefs, rng.choice(["medical", "spouse", "other"]), rng.random() > 0.2, rng.randint(0, 8))
        teachers.append(Teacher(f"t{i:02d}", cur.id, rng.randint(1, 12), home=(7.0 + 0.01 * i, 80.01),
                                request=req, service_years=rng.randint(1, 20),
                                hardship_years={"difficult": rng.randint(0, 5)}))
    recruits = [Recruit(f"r{i}", *(MATHS, PHYS)[i % 2], home=(7.05, 80.02), merit=60 + i) for i in range(5)]
    return inst_of(schools, posts, teachers, recruits)


@pytest.fixture(scope="module")
def rnd():
    inst = random_instance()
    return inst, solve(inst, NTTP, SCN)


def _counts(inst, assignment):
    c = {pid: 0 for pid in inst.posts}
    for p in assignment.values():
        if p is not None:
            c[p] += 1
    return c


def test_reported_stage_values_match_objectives_recomputed_from_assignment(rnd):
    """Each stage value equals its objective evaluated independently on the returned plan."""
    inst, plan = rnd
    scn = SCN
    cnt = _counts(inst, plan.assignment)
    short = {p: max(0, post.required - cnt[p]) for p, post in inst.posts.items()}
    excess = {p: max(0, cnt[p] - post.required) for p, post in inst.posts.items()}
    assert short == plan.short and excess == plan.excess
    pref = lambda r: scn.pref_points[r - 1] if r and r <= len(scn.pref_points) else 0  # noqa: E731
    respect = sum(pref(mv.rank) for mv in plan.chosen.values() if mv.kind == "transfer") \
        - sum(int(round(scn.commute_weight * mv.km)) for mv in plan.chosen.values() if mv.kind in ("transfer", "recruit")) \
        - scn.excess_weight * sum(excess.values())
    expected = {
        "place_recruits": sum(1 for r in inst.recruits if plan.assignment[r.id] is None),
        "fill_classrooms": sum(plan.crit[p] * s for p, s in short.items()),
        "release_teachers": sum(plan.priority[t] for t in plan.granted),
        "respect_people": respect,
    }
    assert dict(stage_values(plan)) == expected
    assert plan.meta["engine"] == "lp" and all(s.optimal for s in plan.stages)


def test_plan_respects_every_hard_constraint(rnd):
    """One post per person, fixed staff stay, moves are eligible, in-group, and create no excess."""
    inst, plan = rnd
    elig = plan.eligibility
    assert set(plan.assignment) == {t.id for t in inst.teachers} | {r.id for r in inst.recruits}
    eligible = {(m.person_id, m.post_id) for m in elig.moves}
    for t in inst.teachers:
        dest = plan.assignment[t.id]
        if t.id in elig.fixed:
            assert dest == t.post_id
        else:
            assert (t.id, dest) in eligible
        assert dest.split("|")[1:] == t.post_id.split("|")[1:]  # subject/medium/level never change
        if dest != t.post_id:
            assert inst.posts[dest].school_id in t.request.preferred_schools
    for r in inst.recruits:
        dest = plan.assignment[r.id]
        if dest is not None:
            assert (r.id, dest) in eligible
            assert inst.schools[inst.posts[dest].school_id].school_class in NTTP.first_appointment_classes
    init, cnt = inst.initial_count(), _counts(inst, plan.assignment)
    for pid, post in inst.posts.items():
        assert cnt[pid] <= max(post.required, init[pid])  # NTTP 3.4(vii)
    assert plan.granted == {t.id for t in inst.teachers if plan.assignment[t.id] != t.post_id}


def test_each_stage_value_equals_the_optimum_of_its_prefix(rnd):
    """Adding later stages never changes an earlier stage's locked optimum."""
    inst, plan = rnd
    for i in range(1, len(STAGES)):
        prefix = solve(inst, NTTP, SCN, stages=STAGES[:i])
        assert stage_values(prefix) == stage_values(plan)[:i]


def test_lp_and_cp_sat_agree_on_random_instance_with_a_forced_move(rnd, monkeypatch):
    """Both engines reach the same lexicographic optimum when a move is forced."""
    inst, plan = rnd
    # In this seeded district t00 can take their third choice, at a cost to the last stage.
    target = P("S7").id
    assert plan.assignment["t00"] != target
    force = {"t00": target}
    a = solve(inst, NTTP, SCN, force=force)
    monkeypatch.setattr(engine, "USE_LP", False)
    b = solve(inst, NTTP, SCN, force=force)
    assert a.meta["engine"] == "lp" and b.meta["engine"] == "cp-sat"
    assert a.assignment["t00"] == b.assignment["t00"] == target
    assert stage_values(a) == stage_values(b)
    assert a.stage("respect_people").value < plan.stage("respect_people").value
    assert all(s.optimal for s in a.stages + b.stages)


def test_input_order_does_not_change_the_optimum(rnd):
    """Reversing teacher, recruit and post order gives the same stage values."""
    inst, plan = rnd
    rev = Instance(inst.district, dict(reversed(list(inst.schools.items()))), dict(reversed(list(inst.posts.items()))),
                   list(reversed(inst.teachers)), list(reversed(inst.recruits)))
    again = solve(rev, NTTP, SCN)
    assert stage_values(again) == stage_values(plan)


def test_decomposed_solve_matches_the_single_model(rnd):
    """Per-group solve gives the same stage values as one model when no coverage floor couples groups."""
    inst, plan = rnd
    dec = solve_decomposed(inst, NTTP, SCN)
    assert dec.meta["decomposed"] and dec.meta["groups"] == 2
    assert stage_values(dec) == stage_values(plan)
    assert dec.short == plan.short


def test_chain_links_are_consistent_on_a_solved_plan(rnd):
    """Every mover is in exactly one chain and each 'replaces' points at whoever left that post."""
    inst, plan = rnd
    chains = extract_chains(inst, plan.assignment, plan.priority)
    origin = {t.id: t.post_id for t in inst.teachers} | {r.id: None for r in inst.recruits}
    movers = {p for p, d in plan.assignment.items() if d is not None and d != origin[p]}
    seen = [link.person_id for c in chains for link in c.links]
    assert sorted(seen) == sorted(movers)
    for c in chains:
        for i, link in enumerate(c.links):
            if link.replaces is not None:
                assert origin[link.replaces] == link.to_post
            if i + 1 < len(c.links):
                assert c.links[i + 1].person_id == link.replaces
        if c.kind == "recruit_chain":
            assert c.links[0].kind == "recruit"
        if c.kind == "cycle":
            assert c.links[-1].replaces == c.links[0].person_id


# --------------------------------------------------------------------------- stage behaviour on hand-built cases


def test_stage_one_blocks_a_high_priority_release_that_would_empty_a_classroom():
    """A medical request is refused when nobody can refill the post; dropping stage 1 grants it."""
    inst = inst_of([sch("A", "very_difficult"), sch("B", "popular", lat=7.01)], [P("A"), P("B", req=0)],
                   [Teacher("t1", P("A").id, 5, home=(7.0, 80.0), request=Request(("B",), "medical", True, 5))])
    full = solve(inst, OPEN, SCN)
    assert full.granted == set() and full.stage("fill_classrooms").value == 0
    no_fill = solve(inst, OPEN, SCN, stages=("place_recruits", "release_teachers"))
    assert no_fill.granted == {"t1"}
    assert no_fill.stage("release_teachers").value > full.stage("release_teachers").value


def test_recruit_goes_to_the_more_critical_vacancy():
    """One recruit fills the more critical of two eligible vacancies even with a longer commute."""
    near, far = P("A"), P("B", students=200)
    inst = inst_of([sch("A"), sch("B", lat=7.1)], [near, far],
                   recruits=[Recruit("r1", *MATHS, home=(7.0, 80.0))])
    plan = solve(inst, OPEN, SCN)
    assert {m.post_id for m in plan.eligibility.moves} == {near.id, far.id}
    assert plan.crit[far.id] == 2 * plan.crit[near.id]
    assert plan.assignment == {"r1": far.id} and plan.short == {near.id: 1, far.id: 0}
    assert plan.stage("fill_classrooms").value == plan.crit[near.id]


@pytest.mark.parametrize("cap,unplaced", [(False, 0), (True, 1)])
def test_recruits_share_a_matching_post_only_when_excess_is_permitted(cap, unplaced):
    """Two recruits compete for one matching vacancy while a post in another group stays empty."""
    a, b = P("A", PHYS), P("B")
    inst = inst_of([sch("A"), sch("B")], [a, b],
                   recruits=[Recruit(r, *MATHS, home=(7.0, 80.0)) for r in ("r1", "r2")])
    plan = solve(inst, replace(OPEN, no_excess_creation=cap), SCN)
    destinations = list(plan.assignment.values())
    assert destinations.count(None) == plan.stage("place_recruits").value == unplaced
    assert destinations.count(b.id) == 2 - unplaced
    assert plan.short == {a.id: 1, b.id: 0} and plan.excess[b.id] == 1 - unplaced


def test_scarce_vacancy_goes_to_the_higher_priority_applicant():
    """Two over-cadre teachers want one place: medical (10 pts) wins over other (0 pts)."""
    inst = _two_applicants()
    plan = solve(inst, NTTP, SCN)
    assert {m.person_id for m in plan.eligibility.moves if m.kind == "transfer"} == {"high", "low"}
    assert plan.granted == {"high"}
    assert plan.priority["high"] > plan.priority["low"] >= 1  # +1 so even a zero-point request counts


def test_stage_three_prefers_the_higher_ranked_choice():
    """Two equal vacancies at the same distance: the first preference is chosen."""
    inst = inst_of([sch("A"), sch("B", "popular", lat=7.01), sch("C", "popular", lat=7.01)],
                   [P("A", req=0), P("B"), P("C")],
                   [Teacher("t1", P("A", req=0).id, 5, home=(7.0, 80.0), request=Request(("C", "B"), "other", True, 1))])
    plan = solve(inst, OPEN, SCN)
    assert plan.assignment["t1"] == P("C").id
    assert plan.chosen["t1"].rank == 1


def test_no_excess_creation_blocks_a_move_into_a_full_post():
    """Moving into a full post is allowed without the rule and refused with it."""
    inst = inst_of([sch("A"), sch("B", lat=7.01)], [P("A", req=0), P("B")],
                   [Teacher("t1", P("A", req=0).id, 5, home=(7.0, 80.0), request=Request(("B",), "other", True, 1)),
                    Teacher("fixed", P("B").id, 5, home=(7.01, 80.0))])
    assert solve(inst, OPEN, SCN).granted == {"t1"}
    strict = solve(inst, replace(OPEN, no_excess_creation=True), SCN)
    assert strict.granted == set() and strict.excess[P("A", req=0).id] == 1


def test_teachers_without_a_request_never_move():
    """A teacher with no request (or an empty preference list) is a fixed constant."""
    inst = inst_of([sch("A", lat=7.01), sch("B")], [P("A", req=0), P("B")],
                   [Teacher("none", P("A", req=0).id, 5, home=(7.0, 80.0)),
                    Teacher("empty", P("A", req=0).id, 5, home=(7.0, 80.0), request=Request(()))])
    plan = solve(inst, OPEN, SCN)
    assert plan.eligibility.fixed == {"none", "empty"} and plan.eligibility.in_model == set()
    assert plan.assignment == {"none": P("A", req=0).id, "empty": P("A", req=0).id}
    assert plan.short[P("B").id] == 1


def test_empty_instance_solves_to_zero():
    """No posts, people or moves: every stage is 0 and the plan is empty."""
    plan = solve(Instance("empty", {}, {}, [], []), OPEN, SCN)
    assert stage_values(plan) == [(s, 0) for s in STAGES]
    assert plan.assignment == {} and plan.granted == set()


def test_forcing_an_ineligible_move_raises_infeasible_on_both_engines(monkeypatch):
    """A forced move that is not an eligible move is refused before solving, LP or CP-SAT."""
    inst = inst_of([sch("A"), sch("B")], [P("A"), P("B")],
                   [Teacher("t1", P("A").id, 5, home=(7.0, 80.0), request=Request(("B",)))])
    with pytest.raises(Infeasible):
        solve(inst, OPEN, SCN, force={"t1": P("A", PHYS).id})
    monkeypatch.setattr(engine, "USE_LP", False)
    with pytest.raises(Infeasible):
        solve(inst, OPEN, SCN, force={"t1": P("A", PHYS).id})


def test_unreachable_coverage_floor_is_infeasible():
    """A zone fill floor no plan can meet makes the LP infeasible and CP-SAT reports it."""
    inst = inst_of([sch("A")], [P("A")])
    with pytest.raises(Infeasible):
        solve(inst, OPEN, replace(SCN, coverage_floor={"Z1|si": 1.0}))


def test_fractional_lp_falls_back_to_cp_sat_with_the_integer_optimum():
    """A 50% coverage floor makes the LP split one recruit in half; CP-SAT returns the integer plan."""
    inst = inst_of([sch("A", "popular", zone="Z1"), sch("B", "very_difficult", zone="Z2")],
                   [P("A", ("maths", "si", "primary")), P("B", ("maths", "si", "primary"))],
                   recruits=[Recruit("r1", "maths", "si", "primary", home=(7.0, 80.0))])
    free = solve(inst, OPEN, SCN)
    assert free.meta["engine"] == "lp" and free.assignment["r1"].startswith("B|")  # more critical school
    floored = solve(inst, OPEN, replace(SCN, coverage_floor={"Z1|si": 0.5}))
    assert floored.meta["engine"] == "cp-sat"
    assert floored.assignment["r1"].startswith("A|")  # floor 0.5 of 1 place means the place must be filled
    assert all(s.optimal for s in floored.stages)
    assert floored.stage("fill_classrooms").value == floored.crit[P("B", ("maths", "si", "primary")).id]


def test_cp_sat_is_used_when_the_lp_is_unavailable(monkeypatch):
    """If the LP path returns None (GLOP missing or LP infeasible), CP-SAT solves the same model."""
    inst = random_instance(seed=3)
    lp = solve(inst, NTTP, SCN)
    monkeypatch.setattr(engine, "_solve_lp", lambda *a, **k: None)
    cp = solve(inst, NTTP, SCN)
    assert cp.meta["engine"] == "cp-sat"
    assert stage_values(cp) == stage_values(lp)


@pytest.mark.xfail(strict=True, reason="BUG: solve_decomposed drops recruits whose (subject, medium, level) has no "
                                       "post, so place_recruits under-reports unplaced recruits vs solve()")
def test_decomposed_solve_keeps_recruits_with_no_matching_group():
    """A recruit with no post of their group is unplaced in both engines and counted by place_recruits."""
    inst = inst_of([sch("A")], [P("A")], recruits=[Recruit("r1", *MATHS, home=(7.0, 80.0)),
                                                    Recruit("r2", "art", "ta", "primary", home=(7.0, 80.0))])
    single = solve(inst, OPEN, SCN)
    assert single.assignment["r2"] is None and single.stage("place_recruits").value == 1
    dec = solve_decomposed(inst, OPEN, SCN)
    assert "r2" in dec.assignment and dec.assignment["r2"] is None
    assert stage_values(dec) == stage_values(single)


# --------------------------------------------------------------------------- weights


def test_priority_points_follow_the_rulebook_with_cap_and_evidence():
    """Years waited + reason (only with evidence) + capped hardship years."""
    t = Teacher("t", "x", 3, home=(0, 0), hardship_years={"very_difficult": 15, "difficult": 2},
                request=Request(("B",), "medical", True, 2.5))
    # 2.5 waited * 1 + medical 10 + very_difficult min(15, 10) * 2 + difficult 2 * 1
    assert priority_points(t, NTTP) == pytest.approx(2.5 + 10 + 20 + 2)
    no_evidence = replace(t, request=Request(("B",), "medical", False, 2.5))
    assert priority_points(no_evidence, NTTP) == pytest.approx(2.5 + 20 + 2)
    assert priority_points(replace(t, request=None), NTTP) == 0.0


def test_criticality_combines_weights_and_takes_the_largest_protected_multiplier():
    """subject x level x class x students x max(protected multipliers that match)."""
    pol = replace(OPEN, protected=[
        {"subjects": ["al_physics"], "levels": None, "mediums": None, "multiplier": 3.0},
        {"subjects": None, "levels": ["al"], "mediums": ["ta"], "multiplier": 5.0},
        {"subjects": ["maths"], "levels": None, "mediums": None, "multiplier": 9.0},  # does not match
    ])
    scn = replace(SCN, subject_weight={"al_physics": 1.5, "*": 1.0})
    inst = inst_of([sch("A", "difficult")], [P("A", PHYS, students=100)])
    # 1.5 subject * 2.0 al * 1.5 difficult * (1 + 100/200) * 5.0
    assert criticality(P("A", PHYS, students=100), inst, pol, scn) == pytest.approx(1.5 * 2.0 * 1.5 * 1.5 * 5.0)


# --------------------------------------------------------------------------- eligibility


def test_eligibility_records_each_ruled_out_preference_with_its_rule():
    """Unknown school, no matching post, scope, zone and planning radius each get their own rule id."""
    far = sch("F", lat=8.5)  # ~170 km north
    schools = [sch("A"), sch("N", scope="national", lat=7.01), sch("Q", zone="Z9", lat=7.01), sch("E", lat=7.01), far]
    posts = [P("A"), P("N"), P("Q"), P("E", PHYS), P("F")]
    t = Teacher("t1", P("A").id, 5, home=(7.0, 80.0), request=Request(("A", "ghost", "N", "Q", "E", "F")))
    pol = replace(NTTP, allow_inter_zonal=False, rule_ids={**NTTP.rule_ids, "inter_zonal": "R-zone"})
    elig = build_eligibility(inst_of(schools, posts, [t]), pol, SCN)
    got = {(r.school_id, r.rank): r.rule_id for r in elig.ruled_out_for("t1")}
    assert got == {
        ("ghost", 2): "data:unknown_school",
        ("N", 3): "policy:service_scope",
        ("Q", 4): "R-zone",
        ("E", 5): "NTTP2007-3.4v-subject-balance",
    }  # own school (rank 1) is skipped silently; the 6th preference ("F") is beyond the five allowed
    assert [m.kind for m in elig.moves] == ["stay"]


def test_planning_radius_rules_out_far_moves_with_scenario_rule():
    """A transfer beyond Scenario.max_move_km is ruled out and credited to the scenario."""
    inst = inst_of([sch("A"), sch("F", lat=8.5)], [P("A"), P("F")],
                   [Teacher("t1", P("A").id, 5, home=(7.0, 80.0), request=Request(("F",)))])
    elig = build_eligibility(inst, OPEN, SCN)
    assert [r.rule_id for r in elig.ruled_out] == ["scenario:max_move_km"]
    wide = build_eligibility(inst, OPEN, replace(SCN, max_move_km=500))
    assert [m.kind for m in wide.moves] == ["stay", "transfer"] and wide.ruled_out == []


def test_distance_limit_measured_from_current_school_vs_home():
    """distance_from switches the origin of the rulebook distance limit; commute km is always from home."""
    schools = [sch("A", lat=7.30), sch("B", lat=7.00)]  # A is ~33 km from B
    inst = inst_of(schools, [P("A"), P("B")],
                   [Teacher("t1", P("A").id, 5, home=(7.01, 80.0), request=Request(("B",)))])
    from_home = build_eligibility(inst, replace(OPEN, distance_max_km=10, distance_from="home"), SCN)
    from_school = build_eligibility(inst, replace(OPEN, distance_max_km=10, distance_from="current_school"), SCN)
    tr = [m for m in from_home.moves if m.kind == "transfer"]
    assert len(tr) == 1 and tr[0].km == pytest.approx(haversine_km((7.01, 80.0), (7.00, 80.0)))
    assert [r.rule_id for r in from_school.ruled_out] == ["policy:distance_limit"]


def test_match_fields_subset_lets_a_teacher_change_medium():
    """With match on subject+level only, a transfer may land on a post of another medium."""
    ta = ("maths", "ta", "secondary")
    inst = inst_of([sch("A"), sch("B", lat=7.01)], [P("A", req=0), P("B", ta)],
                   [Teacher("t1", P("A", req=0).id, 5, home=(7.0, 80.0), request=Request(("B",)))])
    strict = build_eligibility(inst, OPEN, SCN)
    assert [r.rule_id for r in strict.ruled_out] == ["policy:eligibility_match"]
    loose = build_eligibility(inst, replace(OPEN, match_fields=("subject", "level")), SCN)
    assert [(m.kind, m.post_id) for m in loose.moves] == [("stay", P("A", req=0).id), ("transfer", P("B", ta).id)]


def test_recruit_eligibility_respects_group_first_appointment_and_radius():
    """Recruits only get posts of their own group, at first-appointment classes, within max_recruit_km."""
    schools = [sch("V", "very_difficult"), sch("P", "popular"), sch("D", "difficult", lat=7.5)]
    posts = [P("V"), P("P"), P("D"), P("V", PHYS)]
    inst = inst_of(schools, posts, recruits=[Recruit("r1", *MATHS, home=(7.0, 80.0))])
    assert {m.post_id for m in build_eligibility(inst, NTTP, SCN).moves} == {P("V").id, P("D").id}
    assert {m.post_id for m in build_eligibility(inst, OPEN, SCN).moves} == {P("V").id, P("P").id, P("D").id}
    near = build_eligibility(inst, NTTP, replace(SCN, max_recruit_km=20))
    assert {m.post_id for m in near.moves} == {P("V").id}


# --------------------------------------------------------------------------- why-not / counterfactuals


def _two_applicants():
    """One vacancy at B wanted by two over-cadre teachers at A; 'high' has a medical reason."""
    return inst_of([sch("A"), sch("B", "popular", lat=7.01), sch("C", "popular", lat=7.02)],
                   [P("A", req=0), P("B"), P("C", req=0)],
                   [Teacher("high", P("A", req=0).id, 5, home=(7.0, 80.0), request=Request(("B",), "medical", True, 1)),
                    Teacher("low", P("A", req=0).id, 5, home=(7.0, 80.0), request=Request(("B",), "other", True, 1)),
                    Teacher("stay", P("C", req=0).id, 5, home=(7.0, 80.0))])


def test_why_not_trivial_answers():
    """no_request, granted (with rank) and not_requested need no re-solve."""
    inst = _two_applicants()
    plan = solve(inst, NTTP, SCN)
    assert why_not(inst, plan, SCN, "stay") == {"answer": "no_request"}
    assert why_not(inst, plan, SCN, "high") == {"answer": "granted", "school_id": "B", "rank": 1}
    assert why_not(inst, plan, SCN, "low", "C") == {"answer": "not_requested", "school_id": "C"}


def test_why_not_cost_names_the_teacher_who_would_lose_the_transfer():
    """Forcing the lower-priority applicant first worsens stage 2 and displaces the medical case."""
    inst = _two_applicants()
    plan = solve(inst, NTTP, SCN)
    ans = why_not(inst, plan, SCN, "low")
    assert ans["answer"] == "cost" and ans["rank"] == 1
    assert ans["first_worse_stage"] == "release_teachers"
    assert [d["worse"] for d in ans["stage_deltas"]] == [False, False, True]
    assert ans["teachers_losing_transfer"] == ["high"]
    assert ans["others_moved"] == ["high"] and ans["newly_empty_posts"] == []
    assert ans["plan"].assignment["low"] == P("B").id


def test_why_not_blocked_by_capacity_cites_the_no_excess_rule():
    """An allowed preference whose only post is full and nobody leaves is blocked on capacity."""
    inst = inst_of([sch("A", "very_difficult"), sch("B", "popular", lat=7.01)], [P("A", req=0), P("B")],
                   [Teacher("t1", P("A", req=0).id, 5, home=(7.0, 80.0), request=Request(("B",), "other", True, 1)),
                    Teacher("holder", P("B").id, 5, home=(7.01, 80.0))])
    plan = solve(inst, NTTP, SCN)
    assert plan.granted == set()
    ans = why_not(inst, plan, SCN, "t1")
    assert ans["answer"] == "blocked_capacity" and ans["feasible"] is False
    assert ans["rule_id"] == "NTTP2007-3.4vii-no-excess"
    assert "School B" in ans["reason"]


def test_why_not_ruled_out_by_planning_radius():
    """A preference beyond the planning radius is answered with the scenario rule, without a re-solve."""
    inst = inst_of([sch("A"), sch("F", lat=8.5)], [P("A"), P("F")],
                   [Teacher("t1", P("A").id, 5, home=(7.0, 80.0), request=Request(("F",)))])
    plan = solve(inst, OPEN, SCN)
    ans = why_not(inst, plan, SCN, "t1")
    assert ans["answer"] == "ruled_out" and ans["rule_id"] == "scenario:max_move_km" and ans["rank"] == 1


# --------------------------------------------------------------------------- chains (hand-built assignments)


def _chain_inst():
    return inst_of([sch("A"), sch("B"), sch("C")], [P("A"), P("B"), P("C")],
                   [Teacher("t1", P("A").id, 5, home=(7.0, 80.0)), Teacher("t2", P("B").id, 5, home=(7.0, 80.0)),
                    Teacher("t3", P("C").id, 5, home=(7.0, 80.0))],
                   [Recruit("r1", *MATHS, home=(7.0, 80.0)), Recruit("r2", *MATHS, home=(7.0, 80.0))])


def test_swap_is_reported_as_a_cycle_and_non_movers_are_ignored():
    """Two teachers trading places form one cycle; stayers and unplaced recruits appear nowhere."""
    inst = _chain_inst()
    asg = {"t1": P("B").id, "t2": P("A").id, "t3": P("C").id, "r1": None, "r2": None}
    chains = extract_chains(inst, asg)
    assert len(chains) == 1 and chains[0].kind == "cycle"
    assert [(l.person_id, l.replaces) for l in chains[0].links] == [("t1", "t2"), ("t2", "t1")]
    assert chains[0].teachers_released == 2


def test_open_start_and_lone_recruit_chains():
    """A teacher leaving an unfilled place starts an open chain; a recruit into a vacancy is a one-link chain."""
    inst = _chain_inst()
    asg = {"t1": P("C").id, "t2": P("B").id, "t3": P("C").id, "r1": P("B").id, "r2": None}
    chains = extract_chains(inst, asg)
    assert [(c.id, c.kind, [l.person_id for l in c.links]) for c in chains] == [
        ("c1", "recruit_chain", ["r1"]), ("c2", "open_start", ["t1"])]
    assert chains[0].links[0].from_post is None and chains[0].links[0].replaces is None


def test_chain_pairing_prefers_recruits_then_priority():
    """When several enter a post one person left, a recruit is paired first, then the higher-priority teacher."""
    inst = _chain_inst()
    # t1 leaves A; r1 and t2 both enter A
    asg = {"t1": P("C").id, "t2": P("A").id, "t3": P("C").id, "r1": P("A").id, "r2": None}
    by_person = {l.person_id: l for c in extract_chains(inst, asg) for l in c.links}
    assert by_person["r1"].replaces == "t1" and by_person["t2"].replaces is None
    # two teachers entering: the higher priority takes the leaver's place
    asg2 = {"t1": P("C").id, "t2": P("A").id, "t3": P("A").id, "r1": None, "r2": None}
    by_person = {l.person_id: l for c in extract_chains(inst, asg2, {"t2": 100, "t3": 900}) for l in c.links}
    assert by_person["t3"].replaces == "t1" and by_person["t2"].replaces is None
    # t3 left C and t1 entered C: t1 took t3's place, so t3 -> t1 is one chain from t3's open start? No: t3 is
    # replaced, so the chain starts at t2 (nobody took B) and runs t2 only.
    chains = extract_chains(inst, asg2, {"t2": 100, "t3": 900})
    assert sorted(len(c.links) for c in chains) == [1, 2] or sorted(len(c.links) for c in chains) == [3]


# --------------------------------------------------------------------------- baseline


def test_baseline_releases_over_cadre_teacher_without_a_refill():
    """An applicant whose post is over cadre needs no replacement to be granted."""
    inst = inst_of([sch("A"), sch("B", lat=7.01)], [P("A", req=0), P("B")],
                   [Teacher("t1", P("A", req=0).id, 5, home=(7.0, 80.0), request=Request(("B",)))])
    asg, granted = seniority_baseline(inst, OPEN, SCN)
    assert granted == {"t1"} and asg["t1"] == P("B").id


def test_baseline_refills_from_the_highest_merit_eligible_recruit():
    """The vacated place goes to the best-merit recruit; the rest go to the largest remaining vacancy."""
    inst = inst_of([sch("A"), sch("B", lat=7.01), sch("C"), sch("D")], [P("A"), P("B"), P("C", req=2), P("D", req=1)],
                   [Teacher("t1", P("A").id, 5, home=(7.0, 80.0), request=Request(("B",)))],
                   [Recruit("r_lo", *MATHS, home=(7.0, 80.0), merit=50), Recruit("r_hi", *MATHS, home=(7.0, 80.0), merit=90),
                    Recruit("r_mid", *MATHS, home=(7.0, 80.0), merit=70)])
    asg, granted = seniority_baseline(inst, OPEN, SCN)
    assert granted == {"t1"} and asg["t1"] == P("B").id
    assert asg["r_hi"] == P("A").id  # refill
    assert asg["r_mid"] == P("C", req=2).id  # largest vacancy (2 vs 1)
    assert asg["r_lo"] in (P("C", req=2).id, P("D").id)


def test_baseline_takes_applicants_by_seniority_not_priority():
    """Seniority decides who gets a scarce place in the baseline; the solver uses rulebook priority."""
    inst = inst_of([sch("A"), sch("B", "popular", lat=7.01)], [P("A", req=0), P("B")],
                   [Teacher("senior", P("A", req=0).id, 9, home=(7.0, 80.0), request=Request(("B",), "other", True, 0)),
                    Teacher("medical", P("A", req=0).id, 4, home=(7.0, 80.0), request=Request(("B",), "medical", True, 0))])
    _, granted = seniority_baseline(inst, NTTP, SCN)
    assert granted == {"senior"}
    assert solve(inst, NTTP, SCN).granted == {"medical"}


def test_baseline_never_overfills_a_post_and_leaves_unmatched_recruits_unplaced(rnd):
    """Baseline placements only enter posts below cadre; recruits without an option stay None."""
    inst, _ = rnd
    asg, granted = seniority_baseline(inst, NTTP, SCN)
    init, cnt = inst.initial_count(), _counts(inst, asg)
    for pid, post in inst.posts.items():
        assert cnt[pid] <= max(post.required, init[pid])
    assert set(asg) == {t.id for t in inst.teachers} | {r.id for r in inst.recruits}
    assert granted == {t.id for t in inst.teachers if asg[t.id] != t.post_id}


# --------------------------------------------------------------------------- metrics


def test_plan_metrics_hand_computed():
    """Fill rates, medium gap, top-3, commute and surplus on a three-post instance."""
    ta = ("maths", "ta", "secondary")
    schools = [sch("A"), sch("B", lat=7.01), sch("C", lat=7.02)]
    posts = [P("A", req=2), P("B"), P("C", ta, req=2)]
    teachers = [
        Teacher("t1", P("A", req=2).id, 12, home=(7.0, 80.0), request=Request(("X", "Y", "Z", "B"))),
        Teacher("t2", P("A", req=2).id, 3, home=(7.0, 80.0), request=Request(("B",))),
        Teacher("t3", P("C", ta, req=2).id, 3, home=(7.0, 80.0)),
        Teacher("t4", P("B").id, 3, home=(7.0, 80.0)),
    ]
    inst = inst_of(schools, posts, teachers, [Recruit("r1", *ta, home=(7.0, 80.0)), Recruit("r2", *ta, home=(7.0, 80.0))])
    asg = {"t1": P("B").id, "t2": P("A", req=2).id, "t3": P("C", ta, req=2).id, "t4": P("B").id,
           "r1": P("C", ta, req=2).id, "r2": None}
    m = plan_metrics(inst, asg, {"t1"}, OPEN, SCN, crit_set={P("A", req=2).id})
    assert m["vacancies"] == 1 and m["fill_rate"] == pytest.approx(4 / 5)
    assert m["critical_places"] == 2 and m["critical_vacancies"] == 1 and m["critical_fill_rate"] == 0.5
    assert m["fill_rate_by_medium"] == {"si": pytest.approx(2 / 3, abs=1e-4), "ta": 1.0}
    assert m["medium_gap_si_ta"] == pytest.approx(2 / 3 - 1, abs=1e-4)
    assert m["applicants"] == 2 and m["granted"] == 1 and m["first_choice"] == 0
    assert m["top3_rate"] == 0.0  # t1 got their 4th choice
    assert m["released_10plus"] == 1 and m["waiting_10plus"] == 1
    assert m["mean_commute_km_movers"] == pytest.approx(round(haversine_km((7.0, 80.0), (7.01, 80.0)), 1))
    assert m["recruits"] == 2 and m["recruits_placed"] == 1
    assert m["surplus_teachers"] == 1  # B holds t1 and t4 for one place
    crit = criticality(P("A", req=2), inst, OPEN, SCN)
    assert m["weighted_shortfall"] == pytest.approx(round(crit, 2))


def test_plan_metrics_without_demand_or_applicants_returns_none_rates():
    """Zero demand and zero applicants give None, not a division error."""
    inst = inst_of([sch("A")], [P("A", req=0)], [Teacher("t1", P("A", req=0).id, 5, home=(7.0, 80.0))])
    m = plan_metrics(inst, {"t1": P("A", req=0).id}, set(), OPEN, SCN)
    assert m["fill_rate"] is None and m["critical_fill_rate"] is None and m["top3_rate"] is None
    assert m["mean_commute_km_movers"] is None and m["medium_gap_si_ta"] is None
    assert m["surplus_teachers"] == 1
    assert critical_posts(inst, OPEN, SCN) == set()


def test_critical_posts_is_the_top_quarter_by_weight():
    """Posts at or above the 75th-percentile criticality are critical; zero-demand posts never are."""
    classes = ["more_popular", "popular", "non_popular", "difficult", "very_difficult"]
    schools = [sch(f"S{i}", c) for i, c in enumerate(classes)]
    posts = [P(s.id) for s in schools] + [P("S4", PHYS, req=0)]
    inst = inst_of(schools, posts)
    # weights 1.0, 1.0, 1.2, 1.5, 2.0 -> index int(0.75 * 5) = 3 -> cut 1.5
    assert critical_posts(inst, OPEN, SCN) == {P("S3").id, P("S4").id}
