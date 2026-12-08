"""Rule validation, rule tests, and compilation of approved rules into solver policy.

The JSON Schema (rule.schema.json) is the single source of truth for the rule format.
`Policy` is what the placement engine consumes: only approved rules contribute to it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from typing import Any, Iterable

from jsonschema import Draft202012Validator, FormatChecker

SCHOOL_CLASSES = ("more_popular", "popular", "non_popular", "difficult", "very_difficult")
REASONS = ("medical", "spouse", "hardship_service", "children_schooling", "other")


@lru_cache(maxsize=1)
def schema() -> dict[str, Any]:
    return json.loads(resources.files("thula.rules").joinpath("rule.schema.json").read_text("utf-8"))


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    return Draft202012Validator(schema(), format_checker=FormatChecker())


def validate_rule(rule: dict[str, Any]) -> list[str]:
    """Return a list of human-readable schema errors (empty when valid)."""
    errors = sorted(_validator().iter_errors(rule), key=lambda e: list(e.absolute_path))
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errors]


# --------------------------------------------------------------------------- policy


@dataclass
class Policy:
    """Solver-facing view of an approved rulebook (plus scenario overrides)."""

    match_fields: tuple[str, ...] = ("subject", "medium", "level")
    allow_national_provincial: bool = False
    allow_inter_zonal: bool = True
    distance_max_km: float | None = None
    distance_measure: str = "straight_line"
    distance_from: str = "home"
    distance_zone_overrides: dict[str, float] = field(default_factory=dict)
    min_service_years: dict[str, float] = field(default_factory=dict)  # school_class -> years ("*" = default)
    max_service_years: dict[str, float] = field(default_factory=dict)
    hardship_points_per_year: dict[str, float] = field(default_factory=dict)
    hardship_cap_years: float | None = None
    reason_points: dict[str, float] = field(default_factory=dict)
    points_per_year_waited: float = 0.0
    first_appointment_classes: tuple[str, ...] | None = None
    no_involuntary_age: int | None = None
    no_involuntary_pregnant: bool = False
    no_excess_creation: bool = False
    protected: list[dict[str, Any]] = field(default_factory=list)  # [{subjects, levels, mediums, multiplier}]
    spouse_colocation: dict[str, Any] | None = None
    # rule ids, for "why not?" attribution
    rule_ids: dict[str, str] = field(default_factory=dict)

    def rule_for(self, key: str) -> str:
        return self.rule_ids.get(key, f"policy:{key}")


def _classes_of(rule: dict[str, Any]) -> list[str]:
    return list(rule.get("applies_to", {}).get("school_classes") or ["*"])


def compile_policy(rules: Iterable[dict[str, Any]], *, include_status: tuple[str, ...] = ("approved",)) -> Policy:
    """Fold approved rules into a Policy. Later versions of the same rule_id win."""
    latest: dict[str, dict[str, Any]] = {}
    for r in rules:
        if r.get("status") not in include_status:
            continue
        prev = latest.get(r["rule_id"])
        if prev is None or r["version"] > prev["version"]:
            latest[r["rule_id"]] = r

    p = Policy()
    for rid, r in sorted(latest.items()):
        k, prm = r["kind"], r.get("params", {})
        if k == "eligibility_match":
            p.match_fields = tuple(prm["match"])
            p.rule_ids["eligibility_match"] = rid
        elif k == "service_scope":
            p.allow_national_provincial = prm["allow_national_provincial"]
            p.allow_inter_zonal = prm.get("allow_inter_zonal", True)
            p.rule_ids["service_scope"] = rid
            p.rule_ids["inter_zonal"] = rid
        elif k == "distance_limit":
            p.distance_max_km = float(prm["max_km"])
            p.distance_measure = prm["measure"]
            p.distance_from = prm["from"]
            p.distance_zone_overrides = dict(prm.get("zone_overrides", {}))
            p.rule_ids["distance_limit"] = rid
        elif k == "min_service_before_transfer":
            for c in _classes_of(r):
                p.min_service_years[c] = float(prm["years"])
                p.rule_ids[f"min_service:{c}"] = rid
        elif k == "max_service_at_station":
            for c in _classes_of(r):
                p.max_service_years[c] = float(prm["years"])
                p.rule_ids[f"max_service:{c}"] = rid
        elif k == "hardship_credit":
            p.hardship_points_per_year.update(prm["points_per_year"])
            p.hardship_cap_years = prm.get("cap_years")
            p.rule_ids["hardship_credit"] = rid
        elif k == "reason_priority":
            p.reason_points.update(prm["points"])
            p.points_per_year_waited = float(prm.get("points_per_year_waited", p.points_per_year_waited))
            p.rule_ids["reason_priority"] = rid
        elif k == "first_appointment_school_class":
            p.first_appointment_classes = tuple(prm["school_classes"])
            p.rule_ids["first_appointment"] = rid
        elif k == "no_involuntary_transfer":
            if prm["condition"] == "age_over":
                p.no_involuntary_age = int(prm.get("age", 55))
                p.rule_ids["no_involuntary:age"] = rid
            elif prm["condition"] == "pregnant":
                p.no_involuntary_pregnant = True
                p.rule_ids["no_involuntary:pregnant"] = rid
        elif k == "no_excess_creation":
            p.no_excess_creation = True
            p.rule_ids["no_excess_creation"] = rid
        elif k == "protected_post":
            at = r.get("applies_to", {})
            p.protected.append({
                "subjects": at.get("subjects"), "levels": at.get("levels"), "mediums": at.get("mediums"),
                "multiplier": float(prm.get("criticality_multiplier", 3)), "rule_id": rid,
            })
        elif k == "spouse_colocation":
            p.spouse_colocation = dict(prm) | {"rule_id": rid}
        # school_classification, excess_identification_order, procedural: no direct solver effect
    return p


def apply_overrides(policy: Policy, overrides: dict[str, Any]) -> Policy:
    """Scenario overrides for the policy lab (sandbox only; never written back to the rulebook)."""
    from dataclasses import replace

    allowed = set(Policy.__dataclass_fields__) - {"rule_ids"}
    bad = set(overrides) - allowed
    if bad:
        raise ValueError(f"unknown policy fields: {sorted(bad)}")
    new = replace(policy, **overrides)
    ids = dict(new.rule_ids)
    for key, val in overrides.items():
        tag = f"scenario:{key}"
        if key.startswith("distance_"):
            ids["distance_limit"] = "scenario:distance_limit"
        elif key == "allow_inter_zonal":
            ids["inter_zonal"] = tag
        elif key == "allow_national_provincial":
            ids["service_scope"] = tag
        elif key in ("min_service_years", "max_service_years"):
            prefix = key.split("_")[0] + "_service"
            ids.update({f"{prefix}:{c}": tag for c in val})
        elif key == "first_appointment_classes":
            ids["first_appointment"] = tag
        else:
            ids[key] = tag
    new.rule_ids = ids
    return new


# --------------------------------------------------------------------------- move check


def min_service_for(policy: Policy, school_class: str) -> tuple[float | None, str | None]:
    if school_class in policy.min_service_years:
        return policy.min_service_years[school_class], policy.rule_for(f"min_service:{school_class}")
    if "*" in policy.min_service_years:
        return policy.min_service_years["*"], policy.rule_for("min_service:*")
    return None, None


def distance_limit_for(policy: Policy, zone: str | None) -> float | None:
    if policy.distance_max_km is None:
        return None
    if zone and zone in policy.distance_zone_overrides:
        return policy.distance_zone_overrides[zone]
    return policy.distance_max_km


def check_transfer(policy: Policy, f: dict[str, Any]) -> tuple[bool, str | None, str | None]:
    """Is a requested transfer allowed? Returns (allowed, rule_id, reason).

    `f` holds plain facts: years_at_station, school_class (current), distance_km (per policy measure/from),
    target_zone, current_zone, target_has_post, target_scope, current_scope.
    """
    if not f.get("target_has_post", True):
        return False, policy.rule_for("eligibility_match"), "no post for this subject, medium and level at that school"
    if f.get("target_scope") and f.get("current_scope") and f["target_scope"] != f["current_scope"] \
            and not policy.allow_national_provincial:
        return False, policy.rule_for("service_scope"), "national and provincial schools have different employers"
    if not policy.allow_inter_zonal and f.get("target_zone") != f.get("current_zone"):
        return False, policy.rule_for("inter_zonal"), "inter-zonal transfers are not allowed"
    yrs, rid = min_service_for(policy, f.get("school_class", "*"))
    if yrs is not None and f.get("years_at_station", 0) < yrs:
        return False, rid, f"needs {yrs:g} years at the current school (has {f.get('years_at_station', 0):g})"
    lim = distance_limit_for(policy, f.get("target_zone"))
    if lim is not None and f.get("distance_km") is not None and f["distance_km"] > lim:
        return False, policy.rule_for("distance_limit"), f"{f['distance_km']:.0f} km exceeds the {lim:g} km limit"
    return True, None, None


def check_first_appointment(policy: Policy, f: dict[str, Any]) -> tuple[bool, str | None, str | None]:
    if not f.get("target_has_post", True):
        return False, policy.rule_for("eligibility_match"), "no matching post"
    if policy.first_appointment_classes is not None and f.get("target_school_class") not in policy.first_appointment_classes:
        return False, policy.rule_for("first_appointment"), "first appointments go to difficult or non-popular schools"
    return True, None, None


def run_rule_tests(rule: dict[str, Any]) -> list[dict[str, Any]]:
    """Run a rule's embedded tests against a policy made from that rule alone."""
    single = dict(rule, status="approved", approved_by=rule.get("approved_by") or "test", approved_at=rule.get("approved_at") or "1970-01-01T00:00:00Z")
    pol = compile_policy([single])
    out = []
    for t in rule.get("tests", []):
        g = t["given"]
        if g.get("is_recruit"):
            ok, _, why = check_first_appointment(pol, g)
        elif rule["kind"] == "no_involuntary_transfer":
            ok, why = involuntary_allowed(pol, g)
        elif rule["kind"] == "no_excess_creation":
            ok = not (pol.no_excess_creation and g.get("excess_after", 0) > g.get("excess_before", 0))
            why = None if ok else "placement would create further excess"
        else:
            ok, _, why = check_transfer(pol, g)
        got = "allowed" if ok else "blocked"
        out.append({"case": t["case"], "expect": t["expect"], "got": got, "pass": got == t["expect"], "reason": why})
    return out


def involuntary_allowed(policy: Policy, f: dict[str, Any]) -> tuple[bool, str | None]:
    """Can a teacher be moved without their request?"""
    if f.get("requested", False):
        return True, None
    if policy.no_involuntary_age is not None and f.get("age", 0) > policy.no_involuntary_age:
        return False, f"over {policy.no_involuntary_age}: moved only on request"
    if policy.no_involuntary_pregnant and f.get("pregnant"):
        return False, "pregnant teachers are not moved without their consent"
    return True, None
