"""Fault injection for the Auditor: each mutation turns a correct letter into a wrong one.

Used by the tests and eval/letters/run.py. The Auditor must catch 100% of applicable mutations.
Each function returns a mutated copy of the letter dict, or None when it does not apply to that letter.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Callable

Mutation = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any] | None]
OTHER_SCHOOL = "NANUOYA TAMIL M.V."  # a real MoE school name that is not in any fixture's facts


def _first_claim(letter: dict[str, Any], pred: Callable[[dict[str, Any]], bool]):
    for i, s in enumerate(letter["segments"]):
        for j, c in enumerate(s.get("claims", [])):
            if pred(c):
                return i, j
    return None


def wrong_school_name(letter, facts):
    """The text names a different school than the plan (claim left untouched)."""
    hit = _first_claim(letter, lambda c: c["fact_path"].endswith((".name", "school_name", ".school")))
    if not hit:
        return None
    m = copy.deepcopy(letter)
    seg = m["segments"][hit[0]]
    seg["text"] = seg["text"].replace(seg["claims"][hit[1]]["display"], OTHER_SCHOOL)
    return m


def wrong_school_claim(letter, facts):
    """Text and claim both changed consistently to another school: only the fact check can catch it."""
    hit = _first_claim(letter, lambda c: c["fact_path"].endswith((".name", "school_name", ".school")))
    if not hit:
        return None
    m = copy.deepcopy(letter)
    seg = m["segments"][hit[0]]
    c = seg["claims"][hit[1]]
    seg["text"] = seg["text"].replace(c["display"], OTHER_SCHOOL)
    c["value"] = c["display"] = OTHER_SCHOOL
    return m


def wrong_number(letter, facts):
    """A number in the text is changed (e.g. appeal deadline 14 -> 41)."""
    hit = _first_claim(letter, lambda c: isinstance(c["value"], int) and not isinstance(c["value"], bool))
    if not hit:
        return None
    m = copy.deepcopy(letter)
    seg = m["segments"][hit[0]]
    old = seg["claims"][hit[1]]["display"]
    new = str(int(old) * 10 + 7)
    seg["text"] = re.sub(rf"(?<!\d){re.escape(old)}(?!\d)", new, seg["text"], count=1)
    return m


def wrong_rule_id(letter, facts):
    hit = _first_claim(letter, lambda c: c["fact_path"].endswith("rule_id"))
    if not hit:
        return None
    m = copy.deepcopy(letter)
    seg = m["segments"][hit[0]]
    old = seg["claims"][hit[1]]["display"]
    seg["text"] = seg["text"].replace(old, "NTTP2007-9.9-invented-rule")
    return m


def altered_quote(letter, facts):
    hit = _first_claim(letter, lambda c: c["fact_path"].endswith(".quote"))
    if not hit:
        return None
    m = copy.deepcopy(letter)
    seg = m["segments"][hit[0]]
    c = seg["claims"][hit[1]]
    words = c["display"].split()
    if len(words) < 3:
        return None
    words[len(words) // 2] = "never"
    new = " ".join(words)
    seg["text"] = seg["text"].replace(c["display"], new)
    c["display"] = new
    return m


def promise(letter, facts):
    m = copy.deepcopy(letter)
    m["segments"][0]["text"] += " Your transfer is guaranteed next year."
    return m


def tampered_claim_value(letter, facts):
    """Claim metadata says something the plan does not (e.g. a forged rank)."""
    hit = _first_claim(letter, lambda c: isinstance(c["value"], int) and not isinstance(c["value"], bool))
    if not hit:
        return None
    m = copy.deepcopy(letter)
    m["segments"][hit[0]]["claims"][hit[1]]["value"] += 1
    return m


def extra_school(letter, facts):
    """An unclaimed school name slipped into the text."""
    m = copy.deepcopy(letter)
    m["segments"][0]["text"] += f" You may also be considered for {OTHER_SCHOOL}"
    return m


MUTATIONS: dict[str, Mutation] = {
    "wrong_school_name": wrong_school_name,
    "wrong_school_claim": wrong_school_claim,
    "wrong_number": wrong_number,
    "wrong_rule_id": wrong_rule_id,
    "altered_quote": altered_quote,
    "promise": promise,
    "tampered_claim_value": tampered_claim_value,
    "extra_school": extra_school,
}
