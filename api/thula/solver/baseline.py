"""A model of current practice, on the same data and the same approved rules.

1. Applicants are taken in seniority order (years at station, then years of service, then id).
2. A teacher is granted the highest-ranked preference that has a vacancy, but only if their own place can be
   refilled from the recruit pool (a school cannot release a teacher without a replacement). If the
   teacher's post is over cadre, no refill is needed. If no refill is possible the request is refused.
3. Remaining recruits, in merit order, go to the eligible post with the largest vacancy (ties: higher
   criticality, then id). A recruit with no eligible vacancy is left unplaced.

Every placement still has to pass the same eligibility rules, including the first-appointment and
no-excess rules. The baseline is deliberately a fair model, not a strawman.
"""

from __future__ import annotations

from thula.rules.rulebook import Policy, apply_overrides
from thula.solver.eligibility import build_eligibility
from thula.solver.engine import criticality
from thula.solver.model import Instance, Scenario


def seniority_baseline(inst: Instance, base_policy: Policy, scn: Scenario | None = None) -> tuple[dict[str, str | None], set[str]]:
    scn = scn or Scenario()
    policy = apply_overrides(base_policy, scn.policy_overrides) if scn.policy_overrides else base_policy
    elig = build_eligibility(inst, policy, scn)
    count = inst.initial_count()
    init = dict(count)
    assignment: dict[str, str | None] = {t.id: t.post_id for t in inst.teachers}
    granted: set[str] = set()

    transfers: dict[str, list] = {}
    recruit_posts: dict[str, set[str]] = {}
    for mv in elig.moves:
        if mv.kind == "transfer":
            transfers.setdefault(mv.person_id, []).append(mv)
        elif mv.kind == "recruit":
            recruit_posts.setdefault(mv.person_id, set()).add(mv.post_id)

    pool = sorted(inst.recruits, key=lambda r: (-r.merit, r.id))
    placed: dict[str, str] = {}

    def can_enter(p: str) -> bool:
        d = inst.posts[p].required
        if count[p] >= d:
            return False
        return not policy.no_excess_creation or count[p] + 1 <= max(d, init[p])

    applicants = sorted((inst.teacher_by_id[t] for t in elig.in_model),
                        key=lambda t: (-t.years_at_station, -t.service_years, t.id))
    for t in applicants:
        for mv in sorted(transfers.get(t.id, []), key=lambda m: m.rank):
            if not can_enter(mv.post_id):
                continue
            cur = t.post_id
            refill = None
            if count[cur] <= inst.posts[cur].required:
                refill = next((r for r in pool if r.id not in placed and cur in recruit_posts.get(r.id, ())), None)
                if refill is None:
                    break  # no replacement: request refused
            count[cur] -= 1
            count[mv.post_id] += 1
            assignment[t.id] = mv.post_id
            granted.add(t.id)
            if refill is not None:
                placed[refill.id] = cur
                count[cur] += 1
            break

    crit = {p: criticality(post, inst, policy, scn) for p, post in inst.posts.items()}
    for r in pool:
        if r.id in placed:
            continue
        options = [p for p in recruit_posts.get(r.id, ()) if can_enter(p)]
        if not options:
            continue
        best = min(options, key=lambda p: (-(inst.posts[p].required - count[p]), -crit[p], p))
        placed[r.id] = best
        count[best] += 1

    for r in inst.recruits:
        assignment[r.id] = placed.get(r.id)
    return assignment, granted
