import json
from pathlib import Path

import pytest

from thula.rules.rulebook import compile_policy, run_rule_tests, validate_rule

GOLD = Path(__file__).resolve().parents[2] / "data" / "rulebooks" / "nttp-2007.gold.json"
RULES = json.loads(GOLD.read_text("utf-8"))["rules"]


@pytest.mark.parametrize("rule", RULES, ids=[r["rule_id"] for r in RULES])
def test_gold_rules_validate(rule):
    assert validate_rule(rule) == []


@pytest.mark.parametrize("rule", [r for r in RULES if r.get("tests")], ids=lambda r: r["rule_id"])
def test_gold_rule_tests_pass(rule):
    results = run_rule_tests(rule)
    assert all(r["pass"] for r in results), results


def test_schema_rejects_bad_params_and_missing_approver():
    bad = dict(RULES[1], params={"years": "three"})
    assert any("params" in e for e in validate_rule(bad))
    unapproved = dict(RULES[1], status="approved")
    assert any("approved_by" in e for e in validate_rule(unapproved))
    no_note = {k: v for k, v in RULES[0].items() if k != "interpretation_note"}
    assert any("interpretation_note" in e for e in validate_rule(no_note))


def test_only_approved_rules_reach_policy():
    assert compile_policy(RULES).first_appointment_classes is None
    pol = compile_policy(RULES, include_status=("draft", "needs_interpretation"))
    assert pol.first_appointment_classes == ("very_difficult", "difficult", "non_popular")
    assert pol.min_service_years == {"difficult": 3, "very_difficult": 3, "non_popular": 4}
    assert pol.no_involuntary_age == 55 and pol.no_excess_creation
