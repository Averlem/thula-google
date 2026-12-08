""""Why not my first choice?" and appeal simulation by forced re-solve.

If the move was ruled out, the answer is the rule. If it was allowed, we force it, re-solve all stages from the
base plan as a hint, and report what got worse, stage by stage, in the order the plan cares about.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from thula.solver.engine import Infeasible, PlanResult, solve
from thula.solver.model import Instance, Scenario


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
    return {"answer": "cost", "school_id": school_id, "rank": rank,
            **force_and_compare(inst, base, scn, {teacher_id: target}, stage_time_s=stage_time_s)}


def force_and_compare(inst: Instance, base: PlanResult, scn: Scenario, force: dict[str, str],
                      *, stage_time_s: float = 10.0) -> dict[str, Any]:
    """Used by why-not and by the Appeals agent (grant an appeal, show the knock-on effects)."""
    fast = replace(scn, stage_time_s=stage_time_s, deterministic_time=min(scn.deterministic_time, stage_time_s * 2))
    try:
        alt = solve(inst, base.policy, fast, force=force, hint=base)  # base.policy already has scenario overrides
    except Infeasible as e:
        return {"feasible": False, "detail": str(e)}

    deltas = []
    for b, a in zip(base.stages, alt.stages):
        worse = (a.value > b.value) if b.sense == "min" else (a.value < b.value)
        deltas.append({"stage": b.name, "base": b.value, "forced": a.value, "worse": worse})
    first_worse = next((d["stage"] for d in deltas if d["worse"]), None)

    newly_empty = []
    for pid, s in alt.short.items():
        if s > base.short.get(pid, 0):
            post = inst.posts[pid]
            newly_empty.append({"post_id": pid, "school_id": post.school_id, "school": inst.schools[post.school_id].name,
                                "subject": post.subject, "medium": post.medium, "level": post.level,
                                "places": s - base.short.get(pid, 0)})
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
