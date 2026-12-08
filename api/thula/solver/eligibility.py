"""Eligible moves, and a record of every move a rule ruled out (the basis of "why not?")."""

from __future__ import annotations

from dataclasses import dataclass

from thula.rules.rulebook import Policy, check_first_appointment, check_transfer
from thula.solver.model import Instance, Scenario, post_id


@dataclass(frozen=True)
class Move:
    person_id: str
    post_id: str
    kind: str  # stay | transfer | recruit
    rank: int | None = None  # preference rank (1-based) for transfers
    km: float = 0.0  # commute/move distance used in stage 3


@dataclass(frozen=True)
class RuledOut:
    person_id: str
    school_id: str
    rank: int | None
    rule_id: str
    reason: str


@dataclass
class Eligibility:
    moves: list[Move]
    ruled_out: list[RuledOut]
    in_model: set[str]  # teachers with a decision to make (applicants)
    fixed: set[str]  # teachers who stay as constants

    def ruled_out_for(self, person_id: str) -> list[RuledOut]:
        return [r for r in self.ruled_out if r.person_id == person_id]


def build_eligibility(inst: Instance, policy: Policy, scn: Scenario) -> Eligibility:
    moves: list[Move] = []
    ruled: list[RuledOut] = []
    in_model: set[str] = set()
    fixed: set[str] = set()

    for t in inst.teachers:
        if t.request is None or not t.request.preferred_schools:
            fixed.add(t.id)  # no unrequested moves (team decision; NTTP §3.4(i) for over-55s)
            continue
        in_model.add(t.id)
        cur = inst.posts[t.post_id]
        cur_school = inst.schools[cur.school_id]
        moves.append(Move(t.id, t.post_id, "stay"))
        for rank, sid in enumerate(t.request.preferred_schools[:5], start=1):
            if sid not in inst.schools:
                ruled.append(RuledOut(t.id, sid, rank, "data:unknown_school", "school not in this district's list"))
                continue
            if sid == cur.school_id:
                continue
            tgt_school = inst.schools[sid]
            tgt = _matching_post(inst, policy, cur, sid)
            dist_origin = (cur_school.lat, cur_school.lon) if policy.distance_from == "current_school" else t.home
            okey = cur_school.id if policy.distance_from == "current_school" else t.home_area
            km = inst.km(dist_origin, okey, sid, policy.distance_measure)
            facts = {
                "years_at_station": t.years_at_station,
                "school_class": cur_school.school_class,
                "distance_km": km,
                "target_zone": tgt_school.zone,
                "current_zone": cur_school.zone,
                "target_has_post": tgt is not None,
                "target_scope": tgt_school.scope,
                "current_scope": cur_school.scope,
            }
            ok, rid, why = check_transfer(policy, facts)
            if ok and km > scn.max_move_km:
                ok, rid, why = False, "scenario:max_move_km", f"{km:.0f} km is beyond the {scn.max_move_km:g} km planning radius"
            if not ok:
                ruled.append(RuledOut(t.id, sid, rank, rid or "unknown", why or ""))
                continue
            commute = inst.km(t.home, t.home_area, sid, policy.distance_measure)
            moves.append(Move(t.id, tgt, "transfer", rank, commute))

    for r in inst.recruits:
        for p in inst.posts.values():
            if (p.subject, p.medium, p.level) != (r.subject, r.medium, r.level):
                continue
            sch = inst.schools[p.school_id]
            ok, _, _ = check_first_appointment(policy, {"target_has_post": True, "target_school_class": sch.school_class})
            if not ok:
                continue
            km = inst.km(r.home, r.home_area, sch.id, policy.distance_measure)
            if scn.max_recruit_km is not None and km > scn.max_recruit_km:
                continue
            moves.append(Move(r.id, p.id, "recruit", None, km))

    return Eligibility(moves, ruled, in_model, fixed)


def _matching_post(inst: Instance, policy: Policy, cur, school_id: str) -> str | None:
    want = {"subject": cur.subject, "medium": cur.medium, "level": cur.level}
    for p in inst.posts_at.get(school_id, []):
        if all(getattr(p, f) == want[f] for f in policy.match_fields):
            exact = post_id(school_id, cur.subject, cur.medium, cur.level)
            return exact if exact in inst.posts else p.id
    return None
