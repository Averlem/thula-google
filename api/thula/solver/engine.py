"""Three-stage lexicographic placement with OR-Tools CP-SAT.

Stage 0  place every recruit (minimise unplaced)            -- feasibility slack, normally 0
Stage 1  fill classrooms: minimise sum crit[p] * short[p]
Stage 2  release teachers: maximise sum priority[i] * granted[i]
Stage 3  respect people: preference rank, commute, overstaffing

Each stage's value is locked as a constraint before the next stage runs, so a later goal can never undo an
earlier one. If a stage stops on its time limit, the lock is "no worse than the incumbent" and the result is
reported as not proven optimal.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ortools.sat.python import cp_model

from thula.rules.rulebook import Policy, apply_overrides
from thula.solver.eligibility import Eligibility, Move, build_eligibility
from thula.solver.model import Instance, Post, Scenario, Teacher

SCALE = 100  # weights are floats in policy; CP-SAT needs integers


# --------------------------------------------------------------------------- weights


def priority_points(t: Teacher, policy: Policy) -> float:
    """Stage-2 priority from the rulebook: years waited, approved reason, hardship service."""
    if t.request is None:
        return 0.0
    pts = policy.points_per_year_waited * t.request.years_waited
    if t.request.evidence_ok:
        pts += policy.reason_points.get(t.request.reason, 0.0)
    for cls, per_year in policy.hardship_points_per_year.items():
        yrs = t.hardship_years.get(cls, 0.0)
        if policy.hardship_cap_years is not None:
            yrs = min(yrs, policy.hardship_cap_years)
        pts += per_year * yrs
    return pts


def criticality(post: Post, inst: Instance, policy: Policy, scn: Scenario) -> float:
    """Stage-1 weight of one unfilled place in this post."""
    sw = scn.subject_weight.get(post.subject, scn.subject_weight.get("*", 1.0))
    lw = scn.level_weight.get(post.level, 1.0)
    cm = scn.class_multiplier.get(inst.schools[post.school_id].school_class, 1.0)
    students = 1.0 + post.students_served / 200.0
    pm = 1.0
    for prot in policy.protected:
        if (not prot["subjects"] or post.subject in prot["subjects"]) and \
                (not prot["levels"] or post.level in prot["levels"]) and \
                (not prot["mediums"] or post.medium in prot["mediums"]):
            pm = max(pm, prot["multiplier"])
    return sw * lw * cm * students * pm


# --------------------------------------------------------------------------- result


@dataclass
class StageResult:
    name: str
    sense: str
    value: int
    optimal: bool
    wall_s: float
    status: str


@dataclass
class PlanResult:
    scenario_id: str
    assignment: dict[str, str | None]  # person -> post id (None = recruit left unplaced)
    chosen: dict[str, Move]
    stages: list[StageResult]
    short: dict[str, int]
    excess: dict[str, int]
    granted: set[str]
    eligibility: Eligibility
    policy: Policy
    priority: dict[str, int]
    crit: dict[str, int]
    meta: dict[str, Any] = field(default_factory=dict)

    def stage(self, name: str) -> StageResult:
        return next(s for s in self.stages if s.name == name)


class Infeasible(RuntimeError):
    pass


# --------------------------------------------------------------------------- solve


def solve(
    inst: Instance,
    base_policy: Policy,
    scn: Scenario | None = None,
    *,
    force: dict[str, str] | None = None,
    hint: PlanResult | None = None,
    stages: tuple[str, ...] = ("place_recruits", "fill_classrooms", "release_teachers", "respect_people"),
    stay_close_to: PlanResult | None = None,
) -> PlanResult:
    """Build and solve the staged model. `force` maps person -> post for appeals and counterfactuals."""
    scn = scn or Scenario()
    policy = apply_overrides(base_policy, scn.policy_overrides) if scn.policy_overrides else base_policy
    elig = build_eligibility(inst, policy, scn)
    force = force or {}

    m = cp_model.CpModel()
    x: dict[int, cp_model.IntVar] = {}
    by_person: dict[str, list[int]] = {}
    into: dict[str, list[int]] = {}
    for k, mv in enumerate(elig.moves):
        x[k] = m.NewBoolVar(f"x[{mv.person_id}->{mv.post_id}]")
        by_person.setdefault(mv.person_id, []).append(k)
        into.setdefault(mv.post_id, []).append(k)

    for pid, (target) in force.items():
        ks = [k for k in by_person.get(pid, []) if elig.moves[k].post_id == target]
        if not ks:
            raise Infeasible(f"forced move {pid} -> {target} is not an eligible move")
        m.Add(x[ks[0]] == 1)

    # one decision per applicant; recruits get an "unplaced" slack so the model is never infeasible
    unplaced: dict[str, cp_model.IntVar] = {}
    for tid in elig.in_model:
        m.AddExactlyOne(x[k] for k in by_person[tid])
    for r in inst.recruits:
        u = m.NewBoolVar(f"unplaced[{r.id}]")
        unplaced[r.id] = u
        m.Add(sum(x[k] for k in by_person.get(r.id, [])) + u == 1)

    init = inst.initial_count()
    fixed_count = {pid: 0 for pid in inst.posts}
    for tid in elig.fixed:
        fixed_count[inst.teacher_by_id[tid].post_id] += 1

    short: dict[str, cp_model.IntVar] = {}
    excess: dict[str, cp_model.IntVar] = {}
    count_expr: dict[str, Any] = {}
    n_people = len(inst.teachers) + len(inst.recruits)
    for pid, post in inst.posts.items():
        cnt = fixed_count[pid] + sum(x[k] for k in into.get(pid, []))
        count_expr[pid] = cnt
        short[pid] = m.NewIntVar(0, post.required, f"short[{pid}]")
        m.Add(short[pid] >= post.required - cnt)
        excess[pid] = m.NewIntVar(0, n_people, f"excess[{pid}]")
        m.Add(excess[pid] >= cnt - post.required)
        if policy.no_excess_creation:
            m.Add(cnt <= max(post.required, init[pid]))

    for key, floor in scn.coverage_floor.items():  # "zone|medium" -> minimum fill rate
        zone, medium = key.split("|")
        ps = [p for p in inst.posts.values() if p.medium == medium and inst.schools[p.school_id].zone == zone]
        demand = sum(p.required for p in ps)
        if demand:
            m.Add(SCALE * (demand - sum(short[p.id] for p in ps)) >= int(round(floor * SCALE)) * demand)

    crit = {pid: max(1, int(round(criticality(p, inst, policy, scn) * SCALE))) for pid, p in inst.posts.items()}
    prio = {tid: int(round(priority_points(inst.teacher_by_id[tid], policy) * SCALE)) + 1 for tid in elig.in_model}

    transfers = [k for k, mv in enumerate(elig.moves) if mv.kind == "transfer"]
    granted_expr = {tid: sum(x[k] for k in by_person[tid] if elig.moves[k].kind == "transfer") for tid in elig.in_model}
    pref = lambda r: scn.pref_points[r - 1] if r and r <= len(scn.pref_points) else 0  # noqa: E731

    objectives = {
        "place_recruits": ("min", sum(unplaced.values())),
        "fill_classrooms": ("min", sum(crit[p] * short[p] for p in inst.posts)),
        "release_teachers": ("max", sum(prio[t] * granted_expr[t] for t in elig.in_model)),
        "respect_people": ("max",
                           sum(pref(elig.moves[k].rank) * x[k] for k in transfers)
                           - sum(int(round(scn.commute_weight * elig.moves[k].km)) * x[k]
                                 for k, mv in enumerate(elig.moves) if mv.kind in ("transfer", "recruit"))
                           - scn.excess_weight * sum(excess.values())),
    }

    if stay_close_to is not None:  # counterfactuals: fewest changes vs the base plan, after the locked stages
        same = [x[k] for k, mv in enumerate(elig.moves)
                if mv.person_id not in force and stay_close_to.assignment.get(mv.person_id) == mv.post_id]
        objectives["stay_close"] = ("max", sum(same))

    solver = cp_model.CpSolver()
    prm = solver.parameters
    prm.random_seed = scn.seed
    prm.num_workers = scn.workers
    prm.max_time_in_seconds = scn.stage_time_s
    prm.max_deterministic_time = scn.deterministic_time

    if hint is not None:
        _apply_hint(m, x, elig, hint)

    results: list[StageResult] = []
    last_values: dict[int, int] | None = None
    for name in stages:
        sense, expr = objectives[name]
        (m.Minimize if sense == "min" else m.Maximize)(expr)
        t0 = time.perf_counter()
        status = solver.Solve(m)
        wall = time.perf_counter() - t0
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise Infeasible(f"stage {name}: {solver.StatusName(status)}")
        val = int(round(solver.ObjectiveValue()))
        results.append(StageResult(name, sense, val, status == cp_model.OPTIMAL, wall, solver.StatusName(status)))
        m.Add(expr <= val) if sense == "min" else m.Add(expr >= val)  # lock
        last_values = {k: solver.Value(v) for k, v in x.items()}
        m.ClearHints()
        for k, v in x.items():
            m.AddHint(v, last_values[k])

    assert last_values is not None
    chosen: dict[str, Move] = {}
    for k, val in last_values.items():
        if val:
            chosen[elig.moves[k].person_id] = elig.moves[k]
    assignment: dict[str, str | None] = {t.id: t.post_id for t in inst.teachers}
    for pid, mv in chosen.items():
        assignment[pid] = mv.post_id
    for r in inst.recruits:
        assignment.setdefault(r.id, None)

    return PlanResult(
        scenario_id=scn.id,
        assignment=assignment,
        chosen=chosen,
        stages=results,
        short={p: solver.Value(v) for p, v in short.items()},
        excess={p: solver.Value(v) for p, v in excess.items()},
        granted={t for t in elig.in_model if chosen.get(t) and chosen[t].kind == "transfer"},
        eligibility=elig,
        policy=policy,
        priority=prio,
        crit=crit,
        meta={"variables": len(x), "applicants": len(elig.in_model), "recruits": len(inst.recruits),
              "posts": len(inst.posts), "force": dict(force)},
    )


def _apply_hint(m: cp_model.CpModel, x, elig: Eligibility, hint: PlanResult) -> None:
    for k, mv in enumerate(elig.moves):
        m.AddHint(x[k], 1 if hint.assignment.get(mv.person_id) == mv.post_id else 0)


def solve_decomposed(inst: Instance, base_policy: Policy, scn: Scenario | None = None, *,
                     force: dict[str, str] | None = None) -> PlanResult:
    """Solve each (subject, medium, level) group separately and merge.

    Exact when no coverage floor couples groups: every move keeps its group, so each stage objective is a sum of
    independent group objectives, and the lexicographic optimum of the sum is the combination of group optima.
    Falls back to the single model when coverage floors are set.
    """
    from thula.solver.model import subinstance

    scn = scn or Scenario()
    if scn.coverage_floor:
        return solve(inst, base_policy, scn, force=force)
    policy = apply_overrides(base_policy, scn.policy_overrides) if scn.policy_overrides else base_policy
    plain = Scenario(**{**scn.__dict__, "policy_overrides": {}})
    keys = sorted({(p.subject, p.medium, p.level) for p in inst.posts.values()})
    # Sequential on purpose: measured exact and fastest. Parallel lanes with fewer CP-SAT workers per group
    # hit stage time limits and lost proven optimality (8 Dec run: 722 s, not optimal).
    subs = [subinstance(inst, key) for key in keys]
    t0 = time.perf_counter()
    parts = []
    for sub in subs:
        f = {k: v for k, v in (force or {}).items() if v in sub.posts}
        parts.append(solve(sub, policy, plain, force=f))
    wall = time.perf_counter() - t0

    names = [s.name for s in parts[0].stages] if parts else []
    stages = [StageResult(n, parts[0].stages[i].sense, sum(p.stages[i].value for p in parts),
                          all(p.stages[i].optimal for p in parts), sum(p.stages[i].wall_s for p in parts), "MERGED")
              for i, n in enumerate(names)]
    elig = Eligibility([m for p in parts for m in p.eligibility.moves],
                       [r for p in parts for r in p.eligibility.ruled_out],
                       set().union(*(p.eligibility.in_model for p in parts)),
                       set().union(*(p.eligibility.fixed for p in parts)))
    assignment: dict[str, str | None] = {}
    chosen: dict[str, Move] = {}
    for p in parts:
        assignment.update(p.assignment)
        chosen.update(p.chosen)
    return PlanResult(
        scenario_id=scn.id, assignment=assignment, chosen=chosen, stages=stages,
        short={k: v for p in parts for k, v in p.short.items()},
        excess={k: v for p in parts for k, v in p.excess.items()},
        granted=set().union(*(p.granted for p in parts)), eligibility=elig, policy=policy,
        priority={k: v for p in parts for k, v in p.priority.items()},
        crit={k: v for p in parts for k, v in p.crit.items()},
        meta={"groups": len(parts), "wall_s": round(wall, 2), "variables": sum(p.meta["variables"] for p in parts),
              "applicants": len(elig.in_model), "recruits": len(inst.recruits), "posts": len(inst.posts),
              "decomposed": True},
    )
