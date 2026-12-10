"""Unit tests for rules and rulebooks: schema edges, rule -> Policy compilation, transfer checks,
the versioned rulebook service (approval gate, supersession, snapshots) and the rulebook routes' behaviour.

Synthetic rules only (plus the checked-in rulebook files). Offline: MemoryStore, no cloud, no AI.
"""

import copy
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from thula.rules.rulebook import (
    Policy,
    apply_overrides,
    check_first_appointment,
    check_transfer,
    compile_policy,
    distance_limit_for,
    involuntary_allowed,
    min_service_for,
    run_rule_tests,
    validate_rule,
)
from thula.service import rulebooks as rb_svc
from thula.store import MemoryStore

REPO = Path(__file__).resolve().parents[2]
RULEBOOK_FILES = sorted((REPO / "data" / "rulebooks").glob("*.json"))
RID = "test-book"
ACTOR = "officer-test"
BOARD = {"X-Demo-Role": "board", "X-Demo-User": "officer1"}


def rule(rule_id="TEST-1.1-min-service", kind="min_service_before_transfer", params=None, status="draft",
         classes=None, tests=None, **extra):
    """A minimal synthetic rule that validates against the schema."""
    applies = {"service": "Synthetic Service", "school_scope": "any"}
    if classes:
        applies["school_classes"] = classes
    r = {"rule_id": rule_id, "kind": kind, "applies_to": applies,
         "params": {"years": 3} if params is None else params, "strength": "hard",
         "source": {"document": "Synthetic circular", "language": "en", "clause": "1.1", "page": 1,
                    "quote": "A synthetic clause for unit tests."},
         "status": status, "version": 1}
    if status == "approved":
        r |= {"approved_by": "tester", "approved_at": "2026-01-01T00:00:00Z"}
    if tests is not None:
        r["tests"] = tests
    return r | extra


def approved(**kw):
    return rule(status="approved", **kw)


# --------------------------------------------------------------------------- schema


@pytest.mark.parametrize("path", RULEBOOK_FILES, ids=lambda p: p.name)
def test_rulebook_files_ship_valid_unapproved_unique_rules(path):
    """Every checked-in rulebook rule validates, has a unique id, and none ships pre-approved."""
    rules = json.loads(path.read_text("utf-8"))["rules"]
    ids = [r["rule_id"] for r in rules]
    assert len(ids) == len(set(ids))
    for r in rules:
        assert validate_rule(r) == [], r["rule_id"]
        assert r["status"] in ("draft", "needs_interpretation"), r["rule_id"]


def test_synthetic_base_rule_is_valid():
    """The synthetic fixture rule is itself schema-valid (guards the negative tests below)."""
    assert validate_rule(rule()) == []
    assert validate_rule(approved()) == []


@pytest.mark.parametrize("mutate, where", [
    (lambda r: r["source"].pop("quote"), "source"),
    (lambda r: r["source"].update(quote="ab"), "source/quote"),
    (lambda r: r["source"].update(page=0), "source/page"),
    (lambda r: r["source"].update(bbox=[0, 0, 1]), "source/bbox"),
    (lambda r: r.update(rule_id="ab"), "rule_id"),
    (lambda r: r.update(rule_id="-starts-with-dash"), "rule_id"),
    (lambda r: r.update(rule_id="has space in id"), "rule_id"),
    (lambda r: r.update(kind="teleport"), "kind"),
    (lambda r: r.update(status="published"), "status"),
    (lambda r: r.update(version=0), "version"),
    (lambda r: r.update(weight=1001), "weight"),
    (lambda r: r.update(extra_field=1), "<root>"),
    (lambda r: r["applies_to"].pop("service"), "applies_to"),
    (lambda r: r["applies_to"].update(school_classes=["remote"]), "applies_to/school_classes"),
    (lambda r: r["applies_to"].update(mediums=["fr"]), "applies_to/mediums"),
    (lambda r: r["params"].update(years=41), "params/years"),
    (lambda r: r["params"].update(unexpected=True), "params"),
    (lambda r: r.update(tests=[{"case": "c", "given": {}, "expect": "maybe"}]), "tests/0/expect"),
], ids=["no-quote", "short-quote", "page-0", "bbox-3", "id-short", "id-dash", "id-space", "unknown-kind",
        "bad-status", "version-0", "weight-1001", "extra-top-field", "no-service", "bad-school-class",
        "bad-medium", "years-41", "extra-param", "bad-expect"])
def test_schema_rejects_malformed_rules(mutate, where):
    """Malformed rules produce at least one error pointing at the offending path."""
    r = rule()
    mutate(r)
    errs = validate_rule(r)
    assert errs and any(e.startswith(where) for e in errs), errs


@pytest.mark.parametrize("kind, params", [
    ("distance_limit", {"max_km": 0, "measure": "road", "from": "home"}),
    ("distance_limit", {"max_km": 20, "measure": "as_the_crow_flies", "from": "home"}),
    ("no_excess_creation", {"anything": 1}),
    ("eligibility_match", {"match": []}),
    ("eligibility_match", {"match": ["subject", "grade"]}),
    ("hardship_credit", {"points_per_year": {"remote": 1}}),
    ("reason_priority", {"points": {"lottery": 5}}),
    ("no_involuntary_transfer", {"condition": "age_over", "age": 90}),
    ("first_appointment_school_class", {"school_classes": []}),
], ids=["max_km-0", "bad-measure", "excess-params", "empty-match", "bad-match-field", "bad-hardship-class",
        "bad-reason", "age-90", "empty-first-classes"])
def test_schema_rejects_bad_params_per_kind(kind, params):
    """Each kind's params block is checked by the kind-specific schema branch."""
    assert validate_rule(rule(kind=kind, params=params))


def test_procedural_rules_must_be_informational():
    """A procedural rule with a hard strength is rejected; informational passes."""
    r = rule(kind="procedural", params={"summary": "Applications open in June."})
    assert validate_rule(r)  # strength "hard" from the fixture
    assert validate_rule(dict(r, strength="informational")) == []


@pytest.mark.parametrize("field", ["approved_by", "approved_at"])
def test_approved_status_requires_string_metadata(field):
    """Each approval field must be present and carry a string value."""
    r = approved()
    del r[field]
    assert any(field in e for e in validate_rule(r))
    assert any(e.startswith(field + ":") for e in validate_rule(r | {field: None}))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG: the declared jsonschema dependency omits date-time validation")
def test_approved_at_rejects_invalid_datetime():
    """The approval timestamp must satisfy the schema's RFC 3339 date-time format."""
    assert any(e.startswith("approved_at:") for e in validate_rule(approved(approved_at="yesterday")))


# --------------------------------------------------------------------------- compile_policy


def test_non_effect_kinds_compile_to_default_policy():
    """school_classification, excess_identification_order and procedural leave the Policy at its defaults."""
    rules = [
        approved(rule_id="T-classes", kind="school_classification", params={"classes": ["popular"]}),
        approved(rule_id="T-excess-order", kind="excess_identification_order",
                 params={"order_by": ["years_at_station_desc"]}),
        approved(rule_id="T-proc", kind="procedural", params={"summary": "x"}, strength="informational"),
    ]
    assert all(validate_rule(r) == [] for r in rules)
    assert compile_policy(rules) == Policy()


def test_compile_each_kind_sets_intended_policy_fields():
    """Every solver-facing kind maps to its Policy field and records its rule id for attribution."""
    rules = [
        approved(rule_id="T-match", kind="eligibility_match", params={"match": ["subject", "medium"]}),
        approved(rule_id="T-scope", kind="service_scope",
                 params={"allow_national_provincial": True, "allow_inter_zonal": False}),
        approved(rule_id="T-dist", kind="distance_limit",
                 params={"max_km": 25, "measure": "road", "from": "current_school", "zone_overrides": {"Z1": 40}}),
        approved(rule_id="T-min", classes=["difficult"], params={"years": 2}),
        approved(rule_id="T-max", kind="max_service_at_station", classes=["popular", "more_popular"],
                 params={"years": 8}),
        approved(rule_id="T-hard", kind="hardship_credit", strength="priority",
                 params={"points_per_year": {"difficult": 1, "very_difficult": 2}, "cap_years": 10}),
        approved(rule_id="T-reason", kind="reason_priority", strength="priority",
                 params={"points": {"medical": 10, "spouse": 4}, "points_per_year_waited": 0.5}),
        approved(rule_id="T-first", kind="first_appointment_school_class",
                 params={"school_classes": ["difficult", "non_popular"]}),
        approved(rule_id="T-age", kind="no_involuntary_transfer", params={"condition": "age_over", "age": 57}),
        approved(rule_id="T-preg", kind="no_involuntary_transfer", params={"condition": "pregnant"}),
        approved(rule_id="T-noexcess", kind="no_excess_creation", params={}),
        approved(rule_id="T-spouse", kind="spouse_colocation", params={"scope": "max_km", "max_km": 15}),
    ]
    assert all(validate_rule(r) == [] for r in rules)
    p = compile_policy(rules)
    assert p.match_fields == ("subject", "medium")
    assert p.allow_national_provincial is True and p.allow_inter_zonal is False
    assert (p.distance_max_km, p.distance_measure, p.distance_from) == (25.0, "road", "current_school")
    assert p.distance_zone_overrides == {"Z1": 40}
    assert p.min_service_years == {"difficult": 2.0}
    assert p.max_service_years == {"popular": 8.0, "more_popular": 8.0}
    assert p.hardship_points_per_year == {"difficult": 1, "very_difficult": 2} and p.hardship_cap_years == 10
    assert p.reason_points == {"medical": 10, "spouse": 4} and p.points_per_year_waited == 0.5
    assert p.first_appointment_classes == ("difficult", "non_popular")
    assert p.no_involuntary_age == 57 and p.no_involuntary_pregnant and p.no_excess_creation
    assert p.spouse_colocation == {"scope": "max_km", "max_km": 15, "rule_id": "T-spouse"}
    assert p.rule_ids == {
        "eligibility_match": "T-match", "service_scope": "T-scope", "inter_zonal": "T-scope",
        "distance_limit": "T-dist", "min_service:difficult": "T-min", "max_service:popular": "T-max",
        "max_service:more_popular": "T-max", "hardship_credit": "T-hard", "reason_priority": "T-reason",
        "first_appointment": "T-first", "no_involuntary:age": "T-age", "no_involuntary:pregnant": "T-preg",
        "no_excess_creation": "T-noexcess"}


def test_min_service_without_classes_is_the_default_and_specific_class_wins():
    """A min-service rule without school_classes is the '*' default; a class-specific rule overrides it."""
    p = compile_policy([approved(rule_id="T-min-all", params={"years": 3}),
                        approved(rule_id="T-min-hard", classes=["difficult"], params={"years": 2})])
    assert min_service_for(p, "difficult") == (2.0, "T-min-hard")
    assert min_service_for(p, "popular") == (3.0, "T-min-all")
    assert min_service_for(Policy(), "popular") == (None, None)


def test_protected_post_defaults_and_scope():
    """protected_post copies the applies_to scope and defaults the multiplier to 3."""
    r = approved(rule_id="T-prot", kind="protected_post", params={})
    r["applies_to"] |= {"subjects": ["al_maths"], "levels": ["al"]}
    assert validate_rule(r) == []
    p = compile_policy([r, dict(r, rule_id="T-prot-2", params={"criticality_multiplier": 5})])
    assert p.protected == [
        {"subjects": ["al_maths"], "levels": ["al"], "mediums": None, "multiplier": 3.0, "rule_id": "T-prot"},
        {"subjects": ["al_maths"], "levels": ["al"], "mediums": None, "multiplier": 5.0, "rule_id": "T-prot-2"}]


def test_compile_defaults_age_55_and_inter_zonal_true():
    """Omitted optional params fall back: age_over -> 55, allow_inter_zonal -> True, no cap_years -> None."""
    p = compile_policy([
        approved(rule_id="T-age", kind="no_involuntary_transfer", params={"condition": "age_over"}),
        approved(rule_id="T-scope", kind="service_scope", params={"allow_national_provincial": False}),
        approved(rule_id="T-hard", kind="hardship_credit", params={"points_per_year": {"difficult": 1}}),
    ])
    assert p.no_involuntary_age == 55 and p.allow_inter_zonal is True and p.hardship_cap_years is None


def test_compile_highest_version_of_a_rule_wins_regardless_of_order():
    """With two approved versions of one rule_id, the higher version is compiled whatever the input order."""
    v1 = approved(params={"years": 3})
    v2 = dict(approved(params={"years": 5}), version=2)
    for order in ([v1, v2], [v2, v1]):
        assert compile_policy(order).min_service_years == {"*": 5.0}


def test_compile_skips_non_approved_and_honours_include_status():
    """Drafts, rejected and superseded rules never reach the policy unless explicitly included."""
    for st in ("draft", "needs_interpretation", "rejected", "superseded"):
        assert compile_policy([rule(status=st)]).min_service_years == {}
    assert compile_policy([rule(status="superseded")], include_status=("superseded",)).min_service_years == {"*": 3.0}


def test_reason_priority_keeps_points_per_year_waited_when_absent():
    """A second reason rule without points_per_year_waited keeps the earlier value and merges its points."""
    p = compile_policy([
        approved(rule_id="A-reason", kind="reason_priority", params={"points": {"medical": 9},
                                                                     "points_per_year_waited": 2}),
        approved(rule_id="B-reason", kind="reason_priority", params={"points": {"spouse": 4}}),
    ])
    assert p.reason_points == {"medical": 9, "spouse": 4} and p.points_per_year_waited == 2.0


@pytest.mark.xfail(strict=True, reason="BUG: no_involuntary_transfer condition 'always' passes the schema but "
                                       "compile_policy ignores it, so an approved hard rule has no effect")
def test_no_involuntary_always_blocks_unrequested_moves():
    """An approved 'always' no-involuntary-transfer rule blocks moves the teacher did not request."""
    r = approved(kind="no_involuntary_transfer", params={"condition": "always"})
    assert validate_rule(r) == []
    ok, _ = involuntary_allowed(compile_policy([r]), {"requested": False, "age": 30})
    assert ok is False


# --------------------------------------------------------------------------- transfer checks and overrides


def test_check_transfer_order_and_boundaries():
    """Checks run post -> scope -> zone -> min service -> distance; limits are inclusive at the boundary."""
    p = compile_policy([
        approved(rule_id="T-min", params={"years": 3}),
        approved(rule_id="T-dist", kind="distance_limit", params={"max_km": 20, "measure": "road", "from": "home"}),
        approved(rule_id="T-scope", kind="service_scope",
                 params={"allow_national_provincial": False, "allow_inter_zonal": False}),
    ])
    base = {"years_at_station": 3, "distance_km": 20, "target_zone": "Z", "current_zone": "Z",
            "target_scope": "provincial", "current_scope": "provincial"}
    assert check_transfer(p, base) == (True, None, None)  # exactly at both limits
    assert check_transfer(p, base | {"target_has_post": False})[1] == "policy:eligibility_match"
    assert check_transfer(p, base | {"target_scope": "national", "years_at_station": 0})[1] == "T-scope"
    assert check_transfer(p, base | {"target_zone": "Y", "years_at_station": 0})[1] == "T-scope"
    ok, rid, why = check_transfer(p, base | {"years_at_station": 2.5, "distance_km": 99})
    assert (ok, rid) == (False, "T-min") and "needs 3 years" in why
    ok, rid, why = check_transfer(p, base | {"distance_km": 20.4})
    assert (ok, rid) == (False, "T-dist") and "20 km exceeds the 20 km limit" == why


def test_distance_zone_override_and_unknown_distance():
    """A zone override replaces the district limit; an unknown distance is not blocked."""
    p = compile_policy([approved(rule_id="T-dist", kind="distance_limit",
                                 params={"max_km": 20, "measure": "road", "from": "home", "zone_overrides": {"Hill": 45}})])
    assert distance_limit_for(p, "Hill") == 45 and distance_limit_for(p, "Flat") == 20 and distance_limit_for(p, None) == 20
    assert check_transfer(p, {"target_zone": "Hill", "distance_km": 40})[0] is True
    assert check_transfer(p, {"target_zone": "Flat", "distance_km": 40})[0] is False
    assert check_transfer(p, {"target_zone": "Flat", "distance_km": None})[0] is True
    assert distance_limit_for(Policy(distance_zone_overrides={"Hill": 5}), "Hill") is None  # no limit, no override


def test_first_appointment_check():
    """Recruits are limited to the listed classes only when a first-appointment rule is in force."""
    p = compile_policy([approved(rule_id="T-first", kind="first_appointment_school_class",
                                 params={"school_classes": ["difficult"]})])
    assert check_first_appointment(p, {"target_school_class": "difficult"}) == (True, None, None)
    assert check_first_appointment(p, {"target_school_class": "popular"})[:2] == (False, "T-first")
    assert check_first_appointment(Policy(), {"target_school_class": "popular"})[0] is True


def test_involuntary_allowed_request_overrides_protection():
    """Age and pregnancy protections block only unrequested moves; the age bound is strictly 'over'."""
    p = Policy(no_involuntary_age=55, no_involuntary_pregnant=True)
    assert involuntary_allowed(p, {"age": 56})[0] is False
    assert involuntary_allowed(p, {"age": 55})[0] is True
    assert involuntary_allowed(p, {"pregnant": True})[0] is False
    assert involuntary_allowed(p, {"age": 60, "pregnant": True, "requested": True}) == (True, None)


def test_apply_overrides_attributes_to_scenario_and_leaves_base_untouched():
    """Policy-lab overrides are credited to 'scenario:*' ids and never mutate the compiled policy."""
    base = compile_policy([approved(rule_id="T-min", classes=["difficult"], params={"years": 3})])
    before = copy.deepcopy(base)
    new = apply_overrides(base, {"min_service_years": {"difficult": 1, "popular": 2}, "allow_inter_zonal": False,
                                 "first_appointment_classes": ("difficult",), "reason_points": {"medical": 1}})
    assert base == before
    assert new.rule_for("min_service:difficult") == "scenario:min_service_years"
    assert new.rule_for("min_service:popular") == "scenario:min_service_years"
    assert new.rule_for("inter_zonal") == "scenario:allow_inter_zonal"
    assert new.rule_for("first_appointment") == "scenario:first_appointment_classes"
    assert new.rule_for("reason_points") == "scenario:reason_points"
    with pytest.raises(ValueError, match="rule_ids"):
        apply_overrides(base, {"rule_ids": {}})
    with pytest.raises(ValueError, match="unknown policy fields"):
        apply_overrides(base, {"max_km": 3})


# --------------------------------------------------------------------------- run_rule_tests


def test_run_rule_tests_reports_failures_and_does_not_mutate_rule():
    """A rule's wrong expectation is reported as a failing case with the blocking reason; the rule is untouched."""
    r = rule(params={"years": 3}, tests=[
        {"case": "2y blocked", "given": {"years_at_station": 2}, "expect": "blocked"},
        {"case": "2y allowed (wrong)", "given": {"years_at_station": 2}, "expect": "allowed"},
    ])
    before = copy.deepcopy(r)
    out = run_rule_tests(r)
    assert r == before
    assert [(t["case"], t["got"], t["pass"]) for t in out] == [("2y blocked", "blocked", True),
                                                               ("2y allowed (wrong)", "blocked", False)]
    assert "needs 3 years" in out[1]["reason"]
    assert run_rule_tests(rule()) == []  # no embedded tests: nothing to run


def test_run_rule_tests_routes_by_kind():
    """Recruit, involuntary and no-excess cases use their own checks, not the transfer check."""
    excess = rule(kind="no_excess_creation", params={}, tests=[
        {"case": "grows", "given": {"excess_before": 0, "excess_after": 1}, "expect": "blocked"},
        {"case": "same", "given": {"excess_before": 1, "excess_after": 1}, "expect": "allowed"}])
    preg = rule(kind="no_involuntary_transfer", params={"condition": "pregnant"}, tests=[
        {"case": "unrequested", "given": {"pregnant": True}, "expect": "blocked"},
        {"case": "requested", "given": {"pregnant": True, "requested": True}, "expect": "allowed"}])
    first = rule(kind="first_appointment_school_class", params={"school_classes": ["difficult"]}, tests=[
        {"case": "popular", "given": {"is_recruit": True, "target_school_class": "popular"}, "expect": "blocked"}])
    for r in (excess, preg, first):
        assert all(t["pass"] for t in run_rule_tests(r)), r["kind"]


# --------------------------------------------------------------------------- rulebook service


@pytest.fixture()
def store():
    return MemoryStore()


def _draft_versions(st, rule_id):
    return sorted((d for d in rb_svc.all_versions(st, RID) if d["rule_id"] == rule_id), key=lambda d: d["version"])


def test_seed_gold_stores_approved_valid_labelled_rules(store):
    """The gold seed approves every rule as a labelled demo seed, and each stored rule still validates."""
    rb_svc.seed_gold(store)
    docs = rb_svc.all_versions(store, "nttp-2007")
    assert len(docs) == 14
    for d in docs:
        assert d["status"] == "approved" and "(demo seed)" in d["approved_by"] and d["origin"] == "gold-seed"
        assert d["circular_id"] == f"nttp-2007-{d['source']['language']}"
        assert d["id"] == f"nttp-2007:{d['rule_id']}:v{d['version']}"
        assert validate_rule(rb_svc._clean(d)) == [], d["rule_id"]
    assert store.get("rulebooks", "nttp-2007")["version"] == 1
    pol, snap = rb_svc.policy_for(store)
    assert snap["rulebook_version"] == 1 and len(snap["rule_keys"]) == 14
    assert pol.first_appointment_classes == ("very_difficult", "difficult", "non_popular")


def test_add_rules_refuses_approved_and_is_all_or_nothing(store):
    """A batch with a pre-approved or invalid rule is refused whole: nothing stored, nothing audited."""
    with pytest.raises(HTTPException) as e:
        rb_svc.add_rules(store, RID, [rule(rule_id="OK-rule"), approved(rule_id="PRE-approved")], ACTOR)
    assert e.value.status_code == 422 and "PRE-approved" in e.value.detail["errors"]
    with pytest.raises(HTTPException) as e:
        rb_svc.add_rules(store, RID, [rule(rule_id="OK-rule"), rule(rule_id="BAD-kind", kind="nope")], ACTOR)
    assert e.value.status_code == 422 and list(e.value.detail["errors"]) == ["BAD-kind"]
    assert rb_svc.all_versions(store, RID) == [] and store.query("audit_log") == []


def test_add_rules_assigns_versions_and_supersedes_links(store):
    """The store, not the caller, numbers versions; each new version links to its predecessor."""
    k1 = rb_svc.add_rules(store, RID, [rule(version=7)], ACTOR)
    k2 = rb_svc.add_rules(store, RID, [rule(params={"years": 4}, version=1)], ACTOR)
    assert k1 == [f"{RID}:TEST-1.1-min-service:v1"] and k2 == [f"{RID}:TEST-1.1-min-service:v2"]
    v1, v2 = _draft_versions(store, "TEST-1.1-min-service")
    assert "supersedes" not in v1 and v2["supersedes"] == k1[0]
    assert v1["params"] == {"years": 3} and v1["created_by"] == ACTOR


def test_add_rules_strips_storage_fields(store):
    """Storage-only fields pass add_rules (they are cleaned before validation) and are not stored back."""
    k = rb_svc.add_rules(store, RID, [rule() | {"id": "x", "rulebook_id": "other", "origin": "gold-seed"}], ACTOR)[0]
    d = store.get("rules", k)
    assert d["rulebook_id"] == RID and "origin" not in d


def test_approve_runs_rule_test_gate_without_side_effects(store):
    """Approval is refused when a rule's own tests fail; status, rulebook version and audit are unchanged."""
    bad = rule(tests=[{"case": "1y allowed (wrong)", "given": {"years_at_station": 1}, "expect": "allowed"}])
    rb_svc.add_rules(store, RID, [bad], ACTOR)
    n_audit = len(store.query("audit_log"))
    with pytest.raises(HTTPException) as e:
        rb_svc.approve(store, RID, bad["rule_id"], ACTOR, "ok")
    assert e.value.status_code == 422 and e.value.detail["failing_rule_tests"][0]["pass"] is False
    assert _draft_versions(store, bad["rule_id"])[0]["status"] == "draft"
    assert store.get("rulebooks", RID) is None and len(store.query("audit_log")) == n_audit
    assert rb_svc.policy_for(store, RID)[1]["rule_keys"] == []


def test_needs_interpretation_requires_non_blank_note(store):
    """A needs_interpretation rule cannot be approved with a blank note; with a note the note is kept."""
    r = rule(status="needs_interpretation", interpretation_note="Unclear which classes count.")
    rb_svc.add_rules(store, RID, [r], ACTOR)
    for note in ("", "   \n"):
        with pytest.raises(HTTPException) as e:
            rb_svc.approve(store, RID, r["rule_id"], ACTOR, note)
        assert e.value.status_code == 422
    d = rb_svc.approve(store, RID, r["rule_id"], ACTOR, "Board reads it as all classes.")
    assert d["status"] == "approved" and d["approved_by"] == ACTOR
    assert d["approval_note"] == "Board reads it as all classes."


def test_failing_replacement_preserves_the_approved_policy(store):
    """A failing embedded test leaves the previous version in force and the replacement in draft."""
    first = rule(tests=[{"case": "three years qualifies", "given": {"years_at_station": 3}, "expect": "allowed"}])
    rb_svc.add_rules(store, RID, [first], ACTOR)
    rb_svc.approve(store, RID, first["rule_id"], ACTOR)
    before = rb_svc.policy_for(store, RID)
    key = rb_svc.edit_rule(store, RID, first["rule_id"], first | {"params": {"years": 5}}, ACTOR)
    with pytest.raises(HTTPException) as exc:
        rb_svc.approve(store, RID, first["rule_id"], ACTOR)
    [failure] = exc.value.detail["failing_rule_tests"]
    assert exc.value.status_code == 422 and (failure["expect"], failure["got"]) == ("allowed", "blocked")
    assert store.get("rules", key)["status"] == "draft"
    assert rb_svc.policy_for(store, RID) == before


def test_approve_new_version_supersedes_old_without_rewriting_it(store):
    """Approving v2 makes v1 superseded but leaves v1's content intact; re-approving is a no-op."""
    rb_svc.add_rules(store, RID, [rule()], ACTOR)
    rb_svc.approve(store, RID, "TEST-1.1-min-service", ACTOR)
    v1_before = rb_svc._clean(_draft_versions(store, "TEST-1.1-min-service")[0])
    key2 = rb_svc.edit_rule(store, RID, "TEST-1.1-min-service", rule(params={"years": 5}), ACTOR)
    # the draft does not displace v1 in force
    assert [d["version"] for d in rb_svc.in_force(store, RID)] == [1]
    assert rb_svc.policy_for(store, RID)[0].min_service_years == {"*": 3.0}
    rb_svc.approve(store, RID, "TEST-1.1-min-service", ACTOR)
    v1, v2 = _draft_versions(store, "TEST-1.1-min-service")
    assert v1["status"] == "superseded" and v1["superseded_at"]
    assert rb_svc._clean(v1) | {"status": "approved"} == v1_before  # only the status moved
    assert v2["id"] == key2 and v2["status"] == "approved"
    assert rb_svc.policy_for(store, RID)[0].min_service_years == {"*": 5.0}
    ver = store.get("rulebooks", RID)["version"]
    assert rb_svc.approve(store, RID, "TEST-1.1-min-service", "someone-else")["approved_by"] == ACTOR
    assert store.get("rulebooks", RID)["version"] == ver  # no bump for an already-approved rule


def test_edit_rule_forces_draft_and_drops_approval_fields(store):
    """Editing never carries approval over: the new version is a draft without approver fields."""
    rb_svc.add_rules(store, RID, [rule()], ACTOR)
    rb_svc.approve(store, RID, "TEST-1.1-min-service", ACTOR)
    k = rb_svc.edit_rule(store, RID, "TEST-1.1-min-service", approved(rule_id="ignored-id"), ACTOR)
    d = store.get("rules", k)
    assert k == f"{RID}:TEST-1.1-min-service:v2" and d["rule_id"] == "TEST-1.1-min-service"
    assert d["status"] == "draft" and "approved_by" not in d and "approved_at" not in d


def test_reject_then_approve_conflict_and_edit_recovers(store):
    """In-force rules cannot be rejected; rejected drafts cannot be approved, but an edit makes a new draft."""
    rb_svc.add_rules(store, RID, [rule()], ACTOR)
    rb_svc.approve(store, RID, "TEST-1.1-min-service", ACTOR)
    with pytest.raises(HTTPException) as e:
        rb_svc.reject(store, RID, "TEST-1.1-min-service", ACTOR, "no")
    assert e.value.status_code == 409
    rb_svc.edit_rule(store, RID, "TEST-1.1-min-service", rule(params={"years": 9}), ACTOR)
    d = rb_svc.reject(store, RID, "TEST-1.1-min-service", ACTOR, "too long")
    assert d["status"] == "rejected" and d["rejection_note"] == "too long"
    with pytest.raises(HTTPException) as e:
        rb_svc.approve(store, RID, "TEST-1.1-min-service", ACTOR)
    assert e.value.status_code == 409
    assert rb_svc.policy_for(store, RID)[0].min_service_years == {"*": 3.0}  # v1 still in force
    k3 = rb_svc.edit_rule(store, RID, "TEST-1.1-min-service", rule(params={"years": 4}), ACTOR)
    assert store.get("rules", k3)["supersedes"] == f"{RID}:TEST-1.1-min-service:v2"
    rb_svc.approve(store, RID, "TEST-1.1-min-service", ACTOR)
    statuses = [d["status"] for d in _draft_versions(store, "TEST-1.1-min-service")]
    assert statuses == ["superseded", "rejected", "approved"]


def test_rulebook_version_bumps_and_audit_on_each_decision(store):
    """Each approval and rejection bumps the rulebook version once and writes one audit entry."""
    rb_svc.add_rules(store, RID, [rule(rule_id="R-a"), rule(rule_id="R-b")], ACTOR)
    rb_svc.approve(store, RID, "R-a", ACTOR, "fine")
    rb_svc.reject(store, RID, "R-b", ACTOR, "not in the circular")
    assert store.get("rulebooks", RID)["version"] == 2
    acts = [(a["action"], a["detail"].get("rulebook_version")) for a in store.query("audit_log", order_by="at")]
    assert ("approve_rule", 1) in acts and ("reject_rule", 2) in acts
    assert sum(1 for a, _ in acts if a == "add_rules") == 1


def test_unknown_rule_is_404(store):
    """Approve, reject and tests on a rule_id that does not exist return 404."""
    for call in (lambda: rb_svc.approve(store, RID, "NOPE-rule", ACTOR),
                 lambda: rb_svc.reject(store, RID, "NOPE-rule", ACTOR, "x"),
                 lambda: rb_svc.tests_for(store, RID, "NOPE-rule")):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 404


def test_latest_in_force_and_summary_views(store):
    """latest shows the newest version (by page, then id); in_force only approved; summary counts latest."""
    p2 = rule(rule_id="B-rule")
    p2["source"] = dict(p2["source"], page=2)
    rb_svc.add_rules(store, RID, [p2, rule(rule_id="C-rule"), rule(rule_id="A-rule")], ACTOR)
    rb_svc.approve(store, RID, "B-rule", ACTOR)
    rb_svc.edit_rule(store, RID, "B-rule", p2 | {"params": {"years": 1}}, ACTOR)
    assert [(d["rule_id"], d["version"]) for d in rb_svc.latest(store, RID)] == [
        ("A-rule", 1), ("C-rule", 1), ("B-rule", 2)]
    assert [(d["rule_id"], d["version"]) for d in rb_svc.in_force(store, RID)] == [("B-rule", 1)]
    s = next(x for x in rb_svc.summary(store) if x["rulebook_id"] == RID)
    assert s["counts_by_status"] == {"draft": 3} and s["version"] == 1


def test_policy_snapshot_is_scoped_to_its_rulebook(store):
    """policy_for only uses the requested rulebook's approved rules."""
    rb_svc.seed_gold(store)
    rb_svc.add_rules(store, RID, [rule()], ACTOR)
    rb_svc.approve(store, RID, "TEST-1.1-min-service", ACTOR)
    pol, snap = rb_svc.policy_for(store, RID)
    assert snap == {"rulebook_id": RID, "rulebook_version": 1, "rule_keys": [f"{RID}:TEST-1.1-min-service:v1"]}
    assert pol.min_service_years == {"*": 3.0} and pol.first_appointment_classes is None


@pytest.mark.xfail(strict=True, reason="BUG: policy_from_snapshot recompiles with include_status=('approved',), "
                                       "so a snapshot rule later marked 'superseded' silently drops out")
def test_policy_from_snapshot_survives_later_supersession(store):
    """A plan's rule snapshot rebuilds the same policy after one of its rules is superseded."""
    rb_svc.seed_gold(store)
    pol, snap = rb_svc.policy_for(store)
    rid = "NTTP2007-3.2-min-service-non-popular"
    cur = next(d for d in rb_svc.latest(store, "nttp-2007") if d["rule_id"] == rid)
    rb_svc.edit_rule(store, "nttp-2007", rid, rb_svc._clean(cur) | {"params": {"years": 5}}, ACTOR)
    rb_svc.approve(store, "nttp-2007", rid, ACTOR, "raised to 5")
    assert rb_svc.policy_for(store)[0].min_service_years["non_popular"] == 5.0  # the new rule is in force
    assert rb_svc.policy_from_snapshot(store, snap) == pol  # but the old plan keeps its own rules


def test_slas_rulebook_compiles_with_generic_default():
    """The illustrative SLAS rulebook compiles: a 3-year default with a 2-year hardship-class exception."""
    rules = json.loads((REPO / "data/rulebooks/slas-demo.json").read_text("utf-8"))["rules"]
    pol = compile_policy(rules, include_status=("draft", "needs_interpretation"))
    assert min_service_for(pol, "popular") == (3.0, "SLASDEMO-min-service-3y")
    assert min_service_for(pol, "very_difficult") == (2.0, "SLASDEMO-min-service-hardship-2y")
    assert pol.match_fields == ("subject", "medium")


# --------------------------------------------------------------------------- routes (behaviour only)


@pytest.fixture()
def client(monkeypatch):
    st = MemoryStore()
    rb_svc.seed_gold(st)
    monkeypatch.setattr("thula.store._store", st)
    from thula.api.app import app

    with TestClient(app) as c:
        yield c, st


def test_route_reject_requires_note_and_unknown_rulebook_404(client):
    """POST reject without a (non-blank) note is 422 at the route; GET an unknown rulebook is 404."""
    c, st = client
    rid, rule_id = "nttp-2007", "NTTP2007-3.4ii-pregnant"
    for body in ({}, {"note": "   "}):
        assert c.post(f"/rulebooks/{rid}/rules/{rule_id}/reject", json=body, headers=BOARD).status_code == 422
    assert c.get("/rulebooks/no-such-book", headers=BOARD).status_code == 404
    assert c.post(f"/rulebooks/{rid}/rules/NOPE-x/approve", json={}, headers=BOARD).status_code == 404


def test_route_add_edit_approve_and_tests_roundtrip(client):
    """Routes add a draft, refuse pre-approved input, run rule tests, approve, and show it in force."""
    c, st = client
    r = rule(rule_id="ROUTE-min", tests=[{"case": "1y", "given": {"years_at_station": 1}, "expect": "blocked"}])
    assert c.post(f"/rulebooks/{RID}/rules", json=[approved(rule_id="ROUTE-pre")], headers=BOARD).status_code == 422
    assert c.post(f"/rulebooks/{RID}/rules", json=[r], headers=BOARD).json() == {"keys": [f"{RID}:ROUTE-min:v1"]}
    t = c.get(f"/rulebooks/{RID}/rules/ROUTE-min/tests", headers=BOARD).json()
    assert [(x["case"], x["pass"]) for x in t] == [("1y", True)]
    a = c.post(f"/rulebooks/{RID}/rules/ROUTE-min/approve", json={"note": "ok"}, headers=BOARD).json()
    assert a["status"] == "approved" and a["approved_by"].endswith("officer1")
    book = c.get(f"/rulebooks/{RID}", headers=BOARD).json()
    assert book["in_force"] == [f"{RID}:ROUTE-min:v1"] and book["version"] == 1
    k = c.put(f"/rulebooks/{RID}/rules/ROUTE-min", json=r | {"params": {"years": 4}}, headers=BOARD).json()["key"]
    assert k == f"{RID}:ROUTE-min:v2"
    assert c.get(f"/rulebooks/{RID}", headers=BOARD).json()["in_force"] == [f"{RID}:ROUTE-min:v1"]
