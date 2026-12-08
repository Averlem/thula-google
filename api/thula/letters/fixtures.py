"""Realistic LetterFacts fixtures (shape: docs/api.md "Letter facts").

People are fictional. School names come from the real MoE 2024 list for Nuwara Eliya; their pairing with
people is invented. Rule quotes are read from the gold rulebook, so they stay verbatim.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from typing import Any

from thula.config import REPO

APPEAL = {"deadline_days": 14, "route": "Appeal Board via the zonal office", "rule_ref": "NTTP 20/2007 2.5, 3.4(vi)"}


@lru_cache(maxsize=1)
def _gold() -> dict[str, dict[str, Any]]:
    data = json.loads((REPO / "data/rulebooks/nttp-2007.gold.json").read_text("utf-8"))
    return {r["rule_id"]: r for r in data["rules"]}


def rule(rule_id: str) -> dict[str, Any]:
    r = _gold()[rule_id]
    return {"rule_id": rule_id, "title": r.get("title", ""), "clause": r["source"]["clause"],
            "quote": r["source"]["quote"], "document": r["source"]["document"]}


def _school(sid: str, name: str, zone: str) -> dict[str, str]:
    return {"id": sid, "name": name, "zone": zone}


WATAWALA = _school("S5234", "WATAWALA TAMIL M.V.", "Hatton")
NEWTON = _school("S5507", "NEWTON TAMIL V.", "Nuwara Eliya")
MASKELIYA = _school("S5268", "MASKELIYA BLOOMFIELD TAMIL M.V.", "Hatton")
KOTAGALA = _school("S5533", "KOTAGALA CAMBRIDGE COLLEGE", "Hatton")
HOLBROOK = _school("S5027", "HOLBROOK SINHALA V.", "Nuwara Eliya")
KALAGAMWATTA = _school("S5114", "KALAGAMWATTA MAHA VIDYALAYA", "Walapane")
SENANANDA = _school("S5009", "SRI SENANANDA M.V.", "Nuwara Eliya")
DHAMMALOKA = _school("S5045", "DHAMMALOKA V.", "Kotmale")
SAGALAPURA = _school("S5162", "SAGALAPURA SCHOOL", "Walapane")


def _prefs(*schools: dict[str, str]) -> list[dict[str, Any]]:
    return [{"rank": i, "school_id": s["id"], "school_name": s["name"]} for i, s in enumerate(schools, start=1)]


def _base(person_id: str, kind: str, lang: str, outcome: str, **kw: Any) -> dict[str, Any]:
    f = {
        "plan_id": "plan-fixture", "plan_status": "approved", "person_id": person_id, "kind": kind,
        "language_pref": lang, "outcome": outcome, "current_school": None, "new_school": None,
        "subject": "al_maths", "medium": "ta", "level": "al", "granted_rank": None, "preferences": [],
        "deciding_rules": [], "why_not_first": None, "chain": None, "appeal": dict(APPEAL),
    }
    f.update(kw)
    return f


def fixtures() -> dict[str, dict[str, Any]]:
    """Name -> LetterFacts. Returns fresh copies (callers may mutate)."""
    fx = {
        # Figure 1: Kavitha moves along a replacement chain and gets her first choice.
        "kavitha_chain_granted": _base(
            "T-KAVITHA", "teacher", "ta", "granted",
            current_school=WATAWALA, new_school=NEWTON, granted_rank=1,
            preferences=_prefs(NEWTON, MASKELIYA),
            deciding_rules=[rule("NTTP2007-3.2-min-service-difficult"), rule("NTTP2007-3.4iii-first-appointment")],
            chain={"chain_id": "c17", "position": 2, "length": 3, "teachers_released": 2}),
        # First choice blocked by minimum service at a difficult school.
        "ruled_out_min_service": _base(
            "T-NIMAL", "teacher", "si", "not_granted", subject="science", medium="si", level="secondary",
            current_school=KALAGAMWATTA, preferences=_prefs(HOLBROOK, SENANANDA),
            deciding_rules=[rule("NTTP2007-3.2-min-service-difficult")],
            why_not_first={"answer": "ruled_out", "school_id": HOLBROOK["id"], "rank": 1,
                           "rule_id": "NTTP2007-3.2-min-service-difficult",
                           "reason": "needs 3 years at the current school (has 2)"}),
        # First choice full and nobody leaving (NTTP 3.4 vii).
        "blocked_capacity": _base(
            "T-RAJ", "teacher", "ta", "not_granted", subject="english", medium="ta", level="secondary",
            current_school=MASKELIYA, preferences=_prefs(KOTAGALA, WATAWALA),
            deciding_rules=[rule("NTTP2007-3.4vii-no-excess")],
            why_not_first={"answer": "blocked_capacity", "school_id": KOTAGALA["id"], "rank": 1,
                           "rule_id": "NTTP2007-3.4vii-no-excess",
                           "reason": "KOTAGALA CAMBRIDGE COLLEGE has no free english (ta) place and nobody there is leaving"}),
        # First choice allowed, but granting it would empty a classroom (stage 1 gets worse).
        "cost_newly_empty": _base(
            "T-ANOMA", "teacher", "en", "granted", subject="english", medium="si", level="secondary",
            current_school=HOLBROOK, new_school=DHAMMALOKA, granted_rank=2,
            preferences=_prefs(SENANANDA, DHAMMALOKA),
            deciding_rules=[rule("NTTP2007-1.1-students-first")],
            why_not_first={"answer": "cost", "school_id": SENANANDA["id"], "rank": 1,
                           "first_worse_stage": "fill_classrooms",
                           "newly_empty_posts": [{"post_id": "S5027|english|si|secondary", "school_id": HOLBROOK["id"],
                                                  "school": HOLBROOK["name"], "subject": "english", "medium": "si",
                                                  "level": "secondary", "places": 1}],
                           "teachers_losing_transfer": []}),
        # Allowed, but would stop other transfers (stage 2 gets worse).
        "cost_release": _base(
            "T-SURESH", "teacher", "si", "not_granted", subject="maths", medium="si", level="secondary",
            current_school=SAGALAPURA, preferences=_prefs(SENANANDA),
            deciding_rules=[rule("NTTP2007-3.4ii-medical")],
            why_not_first={"answer": "cost", "school_id": SENANANDA["id"], "rank": 1,
                           "first_worse_stage": "release_teachers", "newly_empty_posts": [],
                           "teachers_losing_transfer": ["T00066", "T00125"]}),
        # No request: stays.
        "stay_no_request": _base(
            "T-PRIYA", "teacher", "en", "stay_no_request", subject="primary", medium="si", level="primary",
            current_school=DHAMMALOKA),
        # Recruit placed at a difficult school, at the start of a chain.
        "recruit_placed": _base(
            "R0042", "recruit", "ta", "placed_recruit", new_school=WATAWALA,
            deciding_rules=[rule("NTTP2007-3.4iii-first-appointment")],
            chain={"chain_id": "c17", "position": 1, "length": 3, "teachers_released": 2}),
        # Recruit with no eligible vacancy.
        "recruit_unplaced": _base(
            "R0107", "recruit", "si", "unplaced_recruit", subject="ict", medium="si", level="secondary",
            deciding_rules=[rule("NTTP2007-3.4iii-first-appointment"), rule("NTTP2007-3.4vii-no-excess")]),
    }
    return copy.deepcopy(fx)
