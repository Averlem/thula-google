"""The Figure 1 replacement chain, the baseline, why-not and determinism, on hand-built fixtures."""

import json
from pathlib import Path

import pytest

from thula.rules.rulebook import compile_policy
from thula.solver.baseline import seniority_baseline
from thula.solver.chains import extract_chains
from thula.solver.counterfactual import why_not
from thula.solver.engine import solve
from thula.solver.metrics import plan_metrics
from thula.solver.model import Instance, Post, Recruit, Request, Scenario, School, Teacher

GOLD = json.loads((Path(__file__).resolve().parents[2] / "data/rulebooks/nttp-2007.gold.json").read_text("utf-8"))["rules"]
POLICY = compile_policy(GOLD, include_status=("draft", "needs_interpretation"))
SCN = Scenario(stage_time_s=10, workers=4)

ALM = ("al_maths", "ta", "al")


def post(sid, req=1, subj=ALM):
    return Post(sid, *subj, required=req, students_served=120)


def chain_instance(extra_teachers=(), extra_schools=(), extra_posts=()):
    schools = {s.id: s for s in [
        School("A", "School A (remote)", "Hatton", "very_difficult", 6.80, 80.55),
        School("B", "School B", "Nuwara Eliya", "popular", 6.97, 80.77),
        School("C", "School C", "Nuwara Eliya", "popular", 6.95, 80.79),
        *extra_schools]}
    posts = {p.id: p for p in [post("A"), post("B"), post("C"), *extra_posts]}
    teachers = [
        Teacher("kavitha", post("A").id, 11, home=(6.975, 80.775), request=Request(("B",), "spouse", True, 6), service_years=14),
        Teacher("suresh", post("B").id, 9, home=(6.951, 80.791), request=Request(("C",), "other", True, 9), service_years=12),
        *extra_teachers,
    ]
    recruits = [Recruit("recruit1", *ALM, home=(6.9, 80.7), merit=70)]
    return Instance("test", schools, posts, teachers, recruits)


def test_figure1_chain_is_found():
    inst = chain_instance()
    plan = solve(inst, POLICY, SCN)
    assert plan.assignment["recruit1"] == post("A").id
    assert plan.assignment["kavitha"] == post("B").id
    assert plan.assignment["suresh"] == post("C").id
    assert plan.granted == {"kavitha", "suresh"}
    assert sum(plan.short.values()) == 0
    assert all(s.optimal for s in plan.stages)

    chains = extract_chains(inst, plan.assignment, plan.priority)
    assert len(chains) == 1
    c = chains[0]
    assert c.kind == "recruit_chain"
    assert [l.person_id for l in c.links] == ["recruit1", "kavitha", "suresh"]
    assert [l.replaces for l in c.links] == ["kavitha", "suresh", None]
    assert c.people_placed == 3 and c.teachers_released == 2


def test_baseline_cannot_release_without_chain():
    inst = chain_instance()
    asg, granted = seniority_baseline(inst, POLICY, SCN)
    # Recruits may not go to popular schools (NTTP 3.4 iii), so neither request can be refilled directly.
    assert granted == set()
    assert asg["recruit1"] is None
    m_base = plan_metrics(inst, asg, granted, POLICY, SCN)
    plan = solve(inst, POLICY, SCN)
    m_thula = plan_metrics(inst, plan.assignment, plan.granted, POLICY, SCN)
    assert m_thula["vacancies"] < m_base["vacancies"]
    assert m_thula["released_10plus"] == 1 and m_base["released_10plus"] == 0


def test_why_not_names_the_rule():
    newbie = Teacher("nimal", post("A", subj=("science", "ta", "secondary")).id, 2, home=(6.97, 80.77),
                     request=Request(("B",), "other", True, 1))
    inst = chain_instance(extra_teachers=[newbie],
                          extra_posts=[post("A", subj=("science", "ta", "secondary")), post("B", subj=("science", "ta", "secondary"))])
    plan = solve(inst, POLICY, SCN)
    ans = why_not(inst, plan, SCN, "nimal")
    assert ans["answer"] == "ruled_out"
    assert ans["rule_id"] == "NTTP2007-3.2-min-service-difficult"


def test_why_not_reports_cost_of_allowed_move():
    # Only one ICT teacher at a difficult school, no ICT recruit: letting her go empties the post.
    ict = ("ict", "si", "secondary")
    schools = [School("D", "School D", "Walapane", "difficult", 7.08, 80.86), School("E", "School E", "Walapane", "popular", 7.07, 80.85)]
    posts = [post("D", 1, ict), post("E", 1, ict)]
    t = Teacher("anoma", post("D", 1, ict).id, 6, home=(7.07, 80.85), request=Request(("E",), "other", True, 6))
    inst = chain_instance(extra_teachers=[t], extra_schools=schools, extra_posts=posts)
    plan = solve(inst, POLICY, SCN)
    assert "anoma" not in plan.granted
    ans = why_not(inst, plan, SCN, "anoma")
    assert ans["answer"] == "cost"
    assert ans["first_worse_stage"] == "fill_classrooms"
    assert [p["school_id"] for p in ans["newly_empty_posts"]] == ["D"]


def test_same_inputs_same_plan():
    inst = chain_instance()
    a = solve(inst, POLICY, SCN)
    b = solve(inst, POLICY, SCN)
    assert a.assignment == b.assignment
    assert [s.value for s in a.stages] == [s.value for s in b.stages]


def test_policy_lab_override_changes_plan():
    inst = chain_instance()
    lab = Scenario(stage_time_s=10, workers=4, policy_overrides={"distance_max_km": 0.1, "distance_from": "home"})
    plan = solve(inst, POLICY, lab)
    assert plan.granted == set()
    assert {r.rule_id for r in plan.eligibility.ruled_out} == {"scenario:distance_limit"}  # credited to the scenario, not the rulebook


def test_lp_path_matches_cp_sat_on_district_groups():
    """The LP-first engine must give the same stage values as CP-SAT, proven optimal, on real-size groups."""
    from thula.service import data as data_svc
    from thula.service import rulebooks as rb_svc
    from thula.solver import engine
    from thula.solver.model import subinstance
    from thula.store import MemoryStore

    st = MemoryStore()
    data_svc.seed_demo(st)
    inst = data_svc.load_instance(st)
    pol, _ = rb_svc.policy_for(st, "nttp-2007")
    for key in [("maths", "ta", "secondary"), ("science", "si", "al"), ("english", "ta", "secondary")]:
        sub = subinstance(inst, key)
        a = engine.solve(sub, pol, SCN)
        assert a.meta["engine"] == "lp" and all(s.optimal for s in a.stages)
        try:
            engine.USE_LP = False
            from dataclasses import replace

            b = engine.solve(sub, pol, replace(SCN, stage_time_s=60, deterministic_time=1e9, workers=8))
        finally:
            engine.USE_LP = True
        assert all(s.optimal for s in b.stages), key
        assert [s.value for s in a.stages] == [s.value for s in b.stages], key
        again = engine.solve(sub, pol, SCN)
        assert again.assignment == a.assignment  # deterministic


def test_plan_is_identical_across_processes():
    """Audit reproducibility: same inputs, same plan, whatever Python's per-process string hash order is."""
    import os
    import subprocess
    import sys

    code = ("import hashlib, json\n"
            "from thula.store import MemoryStore\n"
            "from thula.service import data as d, rulebooks as rb\n"
            "from thula.solver.engine import solve\n"
            "from thula.solver.model import Scenario, subinstance\n"
            "st = MemoryStore(); d.seed_demo(st); inst = d.load_instance(st)\n"
            "pol, _ = rb.policy_for(st, 'nttp-2007')\n"
            "r = solve(subinstance(inst, ('maths', 'ta', 'secondary')), pol, Scenario())\n"
            "print(hashlib.sha256(json.dumps(sorted(r.assignment.items(), key=str)).encode()).hexdigest())\n")
    out = set()
    for seed in ("1", "2"):
        env = dict(os.environ, PYTHONHASHSEED=seed, THULA_MODE="local")
        res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=300)
        assert res.returncode == 0, res.stderr[-500:]
        out.add(res.stdout.strip().splitlines()[-1])
    assert len(out) == 1
