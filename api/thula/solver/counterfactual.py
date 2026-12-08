""""Why not my first choice?" and appeal simulation by forced re-solve.

If the move was ruled out, the answer is the rule. If it was allowed, we force it, re-solve all stages from the
base plan as a hint, and report what got worse, stage by stage, in the order the plan cares about.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from thula.solver.engine import Infeasible, PlanResult, SolveTimeout, solve
from thula.solver.model import Instance, Scenario, group_key, subinstance


def why_not(inst: Instance, base: PlanResult, scn: Scenario, teacher_id: str, school_id: str | None = None,
            *, stage_time_s: float = 10.0) -> dict[str, Any]:
    t = inst.teacher_by_id[teacher_id]
    if t.request is None or not t.request.preferred_schools:
        return {"answer": "no_request"}
    school_id = school_id or t.request.preferred_schools[0]
    rank = t.request.preferred_schools.index(school_id) + 1 if school_id in t.request.preferred_schools else None
    got = base.assignment.get(teacher_id)
    if got and inst.posts[got].school_id == school_id:
        return {"answer": "granted", "school_id": school_id, "rank": rank}

    ruled = [r for r in base.eligibility.ruled_out_for(teacher_id) if r.school_id == school_id]
    if ruled:
        r = ruled[0]
        return {"answer": "ruled_out", "school_id": school_id, "rank": rank, "rule_id": r.rule_id, "reason": r.reason}

    target = next((mv.post_id for mv in base.eligibility.moves
                   if mv.person_id == teacher_id and mv.kind == "transfer" and inst.posts[mv.post_id].school_id == school_id), None)
    if target is None:
        return {"answer": "not_requested", "school_id": school_id}
    try:
        res = force_and_compare(inst, base, scn, {teacher_id: target}, stage_time_s=stage_time_s)
    except SolveTimeout as e:
        return {"answer": "undetermined", "school_id": school_id, "rank": rank,
                "reason": "the re-solve did not finish in time, so no cost can be stated; an officer can rerun it",
                "detail": str(e)}
    answer = "cost" if res.get("feasible") else "blocked_capacity"
    return {"answer": answer, "school_id": school_id, "rank": rank, **res}


def force_and_compare(inst: Instance, base: PlanResult, scn: Scenario, force: dict[str, str],
                      *, stage_time_s: float = 10.0) -> dict[str, Any]:
    """Used by why-not and by the Appeals agent (grant an appeal, show the knock-on effects).

    Stages are re-solved in order with the forced move. At the first stage that gets worse we stop, and
    solve for the plan closest to the base plan with the same stage values, so the reported knock-on
    effects are the smallest real ones rather than an arbitrary reshuffle.
    """
    fast = replace(scn, stage_time_s=stage_time_s, deterministic_time=min(scn.deterministic_time, stage_time_s * 2))
    if not scn.coverage_floor:
        # Exact decomposition: only the forced person's (subject, medium, level) group can change.
        keys = {group_key(post) for post in force.values()}
        if len(keys) == 1:
            sub = subinstance(inst, keys.pop())
            sub_base = solve(sub, base.policy, replace(fast, policy_overrides={}), hint=base,
                             stages=tuple(s.name for s in base.stages), stay_close_to=base)
            sub_base.granted = {t for t in sub_base.granted}
            inst, base = sub, _rebased(sub_base, base)
    order = [s.name for s in base.stages]
    deltas: list[dict[str, Any]] = []
    alt = None
    for i, name in enumerate(order):
        try:
            # base.policy already carries any scenario overrides
            trial = solve(inst, base.policy, replace(fast, policy_overrides={}), force=force, hint=base, stages=tuple(order[: i + 1]))
        except Infeasible as e:
            return _capacity_answer(inst, base, force, str(e))
        a, b = trial.stages[-1], base.stages[i]
        worse = (a.value > b.value) if b.sense == "min" else (a.value < b.value)
        deltas.append({"stage": name, "base": b.value, "forced": a.value, "worse": worse})
        if worse or i == len(order) - 1:
            alt = solve(inst, base.policy, replace(fast, policy_overrides={}), force=force, hint=base,
                        stages=tuple(order[: i + 1]) + ("stay_close",), stay_close_to=base)
            break
    assert alt is not None
    first_worse = next((d["stage"] for d in deltas if d["worse"]), None)

    newly_empty = []
    for pid, sh in alt.short.items():
        if sh > base.short.get(pid, 0):
            post = inst.posts[pid]
            newly_empty.append({"post_id": pid, "school_id": post.school_id, "school": inst.schools[post.school_id].name,
                                "subject": post.subject, "medium": post.medium, "level": post.level,
                                "places": sh - base.short.get(pid, 0)})
    lost = sorted(base.granted - alt.granted)
    changed = sorted(p for p in alt.assignment if alt.assignment[p] != base.assignment.get(p) and p not in force)
    return {
        "feasible": True,
        "first_worse_stage": first_worse,
        "stage_deltas": deltas,
        "newly_empty_posts": newly_empty,
        "teachers_losing_transfer": lost,
        "others_moved": changed,
        "plan": alt,
    }


def _capacity_answer(inst: Instance, base: PlanResult, force: dict[str, str], detail: str) -> dict[str, Any]:
    """A forced move made the model infeasible: with these rules it can only fail on capacity."""
    pid, post = next(iter(force.items()))
    p = inst.posts[post]
    rid = base.policy.rule_for("no_excess_creation") if base.policy.no_excess_creation else None
    return {"feasible": False, "rule_id": rid,
            "reason": f"{inst.schools[p.school_id].name} has no free {p.subject} ({p.medium}) place and nobody there "
                      f"is leaving, so placing you would create an excess of teachers",
            "detail": detail}


def _rebased(sub_base: PlanResult, base: PlanResult) -> PlanResult:
    """Group-level base plan: optimal for the group and closest to the global plan."""
    sub_base.stages = [st for st in sub_base.stages if st.name != "stay_close"]
    return sub_base
