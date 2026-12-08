"""Equity audit of a plan. Audit only: none of these attributes is ever read by the optimiser.

Dimensions: medium (of the post), zone (of the school), gender (teacher.audit["gender"], synthetic).
For each group: applicants, granted, grant_rate; places, filled, fill_rate (posts-based, not for gender).
Disparity ratio per dimension = lowest group rate / highest group rate (the "four-fifths" screen flags < 0.8).
"""

from __future__ import annotations

from typing import Any

from thula.solver.model import Instance

FOUR_FIFTHS = 0.8
MIN_GROUP = 5  # groups smaller than this are reported but excluded from the ratio (too noisy)


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def fairness_report(inst: Instance, assignment: dict[str, str | None], granted: set[str]) -> dict[str, Any]:
    count = {pid: 0 for pid in inst.posts}
    for pid in assignment.values():
        if pid is not None and pid in count:
            count[pid] += 1

    def post_groups(key) -> dict[str, dict[str, int]]:
        g: dict[str, dict[str, int]] = {}
        for pid, p in inst.posts.items():
            k = key(p)
            row = g.setdefault(k, {"places": 0, "filled": 0})
            row["places"] += p.required
            row["filled"] += min(p.required, count[pid])
        return g

    def applicant_groups(key) -> dict[str, dict[str, int]]:
        g: dict[str, dict[str, int]] = {}
        for t in inst.teachers:
            if not (t.request and t.request.preferred_schools):
                continue
            k = key(t)
            if k is None:
                continue
            row = g.setdefault(k, {"applicants": 0, "granted": 0})
            row["applicants"] += 1
            row["granted"] += int(t.id in granted)
        return g

    school_zone = {sid: s.zone for sid, s in inst.schools.items()}
    dims = {
        "medium": (post_groups(lambda p: p.medium), applicant_groups(lambda t: inst.posts[t.post_id].medium)),
        "zone": (post_groups(lambda p: school_zone[p.school_id]),
                 applicant_groups(lambda t: school_zone[inst.posts[t.post_id].school_id])),
        "gender": ({}, applicant_groups(lambda t: (t.audit or {}).get("gender"))),
    }
    out: dict[str, Any] = {"note": "Audit only. Gender, ethnicity and religion are never in the objective.",
                           "dimensions": {}}
    for dim, (pg, ag) in dims.items():
        groups = []
        for k in sorted(set(pg) | set(ag)):
            p, a = pg.get(k, {}), ag.get(k, {})
            groups.append({
                "group": k,
                "places": p.get("places"), "filled": p.get("filled"),
                "fill_rate": _rate(p.get("filled", 0), p.get("places", 0)) if p else None,
                "applicants": a.get("applicants", 0), "granted": a.get("granted", 0),
                "grant_rate": _rate(a.get("granted", 0), a.get("applicants", 0)),
            })
        out["dimensions"][dim] = {
            "groups": groups,
            "fill_disparity": _ratio([g["fill_rate"] for g in groups if g["places"] and g["places"] >= MIN_GROUP]),
            "grant_disparity": _ratio([g["grant_rate"] for g in groups if g["applicants"] >= MIN_GROUP]),
        }
        for key in ("fill_disparity", "grant_disparity"):
            r = out["dimensions"][dim][key]
            out["dimensions"][dim][key + "_flag"] = (r is not None and r < FOUR_FIFTHS)
    return out


def _ratio(rates: list[float | None]) -> float | None:
    vals = [r for r in rates if r is not None]
    if len(vals) < 2 or max(vals) == 0:
        return None
    return round(min(vals) / max(vals), 4)
