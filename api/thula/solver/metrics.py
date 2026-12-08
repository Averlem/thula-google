"""Plan metrics, computed the same way for Thula and for the baseline (evaluation §8 of the project doc)."""

from __future__ import annotations

from statistics import mean
from typing import Any

from thula.rules.rulebook import Policy
from thula.solver.engine import criticality
from thula.solver.model import Instance, Scenario


def critical_posts(inst: Instance, policy: Policy, scn: Scenario, quantile: float = 0.75) -> set[str]:
    """Posts in the top quarter of criticality weight (A/L, hardship, protected subjects ...)."""
    w = sorted(criticality(p, inst, policy, scn) for p in inst.posts.values() if p.required > 0)
    if not w:
        return set()
    cut = w[min(len(w) - 1, int(quantile * len(w)))]
    return {pid for pid, p in inst.posts.items() if p.required > 0 and criticality(p, inst, policy, scn) >= cut}


def plan_metrics(inst: Instance, assignment: dict[str, str | None], granted: set[str], policy: Policy,
                 scn: Scenario, crit_set: set[str] | None = None) -> dict[str, Any]:
    crit_set = crit_set if crit_set is not None else critical_posts(inst, policy, scn)
    count = {pid: 0 for pid in inst.posts}
    for person, p in assignment.items():
        if p is not None:
            count[p] += 1
    short = {pid: max(0, post.required - count[pid]) for pid, post in inst.posts.items()}
    excess = {pid: max(0, count[pid] - post.required) for pid, post in inst.posts.items()}
    demand = sum(p.required for p in inst.posts.values())
    crit_demand = sum(inst.posts[p].required for p in crit_set)

    applicants = [t for t in inst.teachers if t.request and t.request.preferred_schools]
    rank_of = {}
    for t in applicants:
        dest = assignment.get(t.id)
        if t.id in granted and dest:
            school = inst.posts[dest].school_id
            if school in t.request.preferred_schools:
                rank_of[t.id] = t.request.preferred_schools.index(school) + 1
    long_waiting = [t for t in applicants if t.years_at_station >= 10]

    commutes = []
    for t in inst.teachers:
        dest = assignment.get(t.id)
        if dest and dest != t.post_id:
            commutes.append(inst.km(t.home, t.home_area, inst.posts[dest].school_id, policy.distance_measure))

    by_medium: dict[str, list[int]] = {}
    for pid, post in inst.posts.items():
        d, s = by_medium.setdefault(post.medium, [0, 0]), short[pid]
        d[0] += post.required
        d[1] += post.required - s
    fill = {m: (v[1] / v[0] if v[0] else None) for m, v in by_medium.items()}

    placed = [r for r in inst.recruits if assignment.get(r.id)]
    return {
        "vacancies": sum(short.values()),
        "fill_rate": (demand - sum(short.values())) / demand if demand else None,
        "critical_places": crit_demand,
        "critical_vacancies": sum(short[p] for p in crit_set),
        "critical_fill_rate": (crit_demand - sum(short[p] for p in crit_set)) / crit_demand if crit_demand else None,
        "weighted_shortfall": round(sum(criticality(inst.posts[p], inst, policy, scn) * s for p, s in short.items()), 2),
        "applicants": len(applicants),
        "granted": len(granted),
        "released_10plus": sum(1 for t in long_waiting if t.id in granted),
        "waiting_10plus": len(long_waiting),
        "top3_rate": sum(1 for r in rank_of.values() if r <= 3) / len(applicants) if applicants else None,
        "first_choice": sum(1 for r in rank_of.values() if r == 1),
        "mean_commute_km_movers": round(mean(commutes), 1) if commutes else None,
        "recruits": len(inst.recruits),
        "recruits_placed": len(placed),
        "surplus_teachers": sum(excess.values()),
        "fill_rate_by_medium": {m: (round(v, 4) if v is not None else None) for m, v in sorted(fill.items())},
        "medium_gap_si_ta": round(fill["si"] - fill["ta"], 4) if fill.get("si") is not None and fill.get("ta") is not None else None,
    }
