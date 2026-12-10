"""Auditor: a letter is released only if every claim in it matches the plan facts.

Deterministic checks, per segment:
  1. claim       - the claim's value equals LetterFacts at fact_path, and its display text appears in the segment
  2. quote       - rule quotes equal the deciding rule's verbatim quote
  3. numbers     - every number in the text is a number found in the facts (or a verified claim value)
  4. names/ids   - every UPPER-CASE name (MoE school names) and every rule-id-like token in the text occurs in the facts
  5. promises    - no outcome-promise wording
Back-translation (si/ta): Cloud Translation -> English; every protected token (school names, numbers, rule ids)
must survive. Any failure blocks release.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from thula.ai import get_ai
from thula.config import settings
from thula.letters import glossary as g
from thula.letters.compose import Letter, _fmt, get_path

NUMBER = re.compile(r"\d+(?:[./]\d+)*")
UPPER_NAME = re.compile(r"\b[A-Z][A-Z0-9.'&-]{2,}(?:\s+[A-Z0-9][A-Z0-9.'&-]*)*")
RULE_ID = re.compile(r"\b(?:[A-Z]{2,}\d{2,4}-[A-Za-z0-9.()-]+|(?:scenario|policy|data):[a-z_:*]+)")
ALLOWED_UPPER = {"AI"}
PROMISES = {
    "en": ["guarantee", "promise", "definitely", "certainly", "assured", "assure you", "will surely"],
    "si": ["සහතික කරමු", "අනිවාර්යයෙන්ම", "පොරොන්දු"],  # machine-drafted, needs_native_review
    "ta": ["உத்தரவாதம்", "நிச்சயமாக", "வாக்குறுதி"],  # machine-drafted, needs_native_review
}
NAME_PATH_SUFFIXES = (".name", "school_name", ".school")


def _walk(x: Any) -> Iterable[Any]:
    if isinstance(x, dict):
        for v in x.values():
            yield from _walk(v)
    elif isinstance(x, list):
        for v in x:
            yield from _walk(v)
    else:
        yield x


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return float(a) == float(b)
    return a == b


def audit_letter(letter: Letter | dict[str, Any], facts: dict[str, Any], *, back_translate: bool = True) -> dict[str, Any]:
    d = letter.to_dict() if isinstance(letter, Letter) else letter
    lang = d["language"]
    strings = [v for v in _walk(facts) if isinstance(v, str)]
    blob = "\n".join(strings)

    failures: list[dict[str, Any]] = []
    checked = 0
    protected: dict[str, set[str]] = {}
    for seg in d["segments"]:
        text, key = seg["text"], seg["key"]
        # every number in a segment must be backed by a claim in that same segment
        allowed_numbers: set[str] = set()
        for c in seg.get("claims", []):
            checked += 1
            try:
                actual = get_path(facts, c["fact_path"])
            except KeyError:
                failures.append({"segment": key, "check": "claim", "detail": f"no fact at {c['fact_path']}"})
                continue
            if not _eq(actual, c["value"]):
                failures.append({"segment": key, "check": "claim",
                                 "detail": f"{c['fact_path']}: letter says {c['value']!r}, plan says {actual!r}"})
            expected = _expected_display(c["fact_path"], actual, lang)
            if c["display"] not in expected:
                failures.append({"segment": key, "check": "claim_display",
                                 "detail": f"{c['fact_path']}: shows '{c['display']}', expected one of {sorted(expected)}"})
            if not _present(str(c["display"]), text):
                failures.append({"segment": key, "check": "claim_display",
                                 "detail": f"{c['fact_path']}: '{c['display']}' not in text"})
            if c["fact_path"].endswith(".quote") and c["display"] != actual:
                failures.append({"segment": key, "check": "quote", "detail": f"{c['fact_path']} is not verbatim"})
            if isinstance(actual, (int, float)) and not isinstance(actual, bool):
                allowed_numbers.add(_num(actual))
            elif isinstance(actual, str):
                allowed_numbers |= set(NUMBER.findall(str(c["display"])))
            p = c["fact_path"]
            if p.endswith(NAME_PATH_SUFFIXES) or p.endswith("rule_id") or isinstance(actual, (int, float)):
                protected.setdefault(key, set()).add(str(c["display"]) if not p.endswith(NAME_PATH_SUFFIXES) else str(actual))

        for n in NUMBER.findall(text):
            if n not in allowed_numbers:
                failures.append({"segment": key, "check": "number", "detail": f"number {n} is not in the plan facts"})
        displays = [str(c["display"]) for c in seg.get("claims", [])]
        for name in UPPER_NAME.findall(text):
            name = name.strip().rstrip(".'-")  # a full stop ending the sentence is not part of the name ("AI.")
            if name not in ALLOWED_UPPER and name not in blob and not any(name in disp for disp in displays):
                failures.append({"segment": key, "check": "name", "detail": f"'{name}' is not in the plan facts"})
        for rid in RULE_ID.findall(text):
            rid = rid.rstrip(".")  # "... under rule NTTP2007-3.4vii-no-excess." ends a sentence
            if rid not in blob:
                failures.append({"segment": key, "check": "rule_id", "detail": f"rule id {rid} is not in the plan facts"})
        low = text.lower()
        for w in PROMISES.get(lang, []) + PROMISES["en"]:
            if w.lower() in low:
                failures.append({"segment": key, "check": "promise", "detail": f"outcome promise wording: '{w}'"})

    bt = _back_translation(d, protected) if back_translate else {"pass": True, "skipped": True, "missing": []}
    if not bt["pass"]:
        failures.append({"segment": "*", "check": "back_translation", "detail": f"missing after back-translation: {bt['missing']}"})
    return {"pass": not failures, "failures": failures, "checked_claims": checked, "back_translation": bt}


def _expected_display(path: str, actual: Any, lang: str) -> set[str]:
    """What a claim may legitimately show: the fact itself, or its glossary label."""
    leaf = path.rsplit(".", 1)[-1]
    if leaf == "subject" and isinstance(actual, str):
        return {g.subject_label(actual, lang)}
    if leaf == "medium" and isinstance(actual, str):
        return {g.medium_label(actual, lang)}
    if path == "appeal.route" and isinstance(actual, str):
        return {actual, g.phrase_for_english(actual, lang) or actual}
    return {_fmt(actual)}


def _present(display: str, text: str) -> bool:
    """Display occurs in text; numbers must match as whole tokens ("1" is not found inside "17")."""
    if NUMBER.fullmatch(display):
        return re.search(rf"(?<!\d)(?<!\d\.){re.escape(display)}(?!\d)(?!\.\d)", text) is not None
    return display in text


def _num(v: float | int) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _loose(text: str) -> str:
    """Case, spacing and punctuation dropped: translation writes "M.V." as "MV", which is not an omission. The
    letter itself must still carry every token exactly (the claim checks above)."""
    return re.sub(r"[\W_]+", "", text.casefold())


def _in_back_translation(tok: str, text_en: str, flat: str) -> bool:
    """A protected token appears in the back-translation. A number must appear as a whole number ("14" is not found
    in "114"); thousands separators and decimal points may differ. Other tokens are compared loosely (_loose)."""
    if re.search(r"\d", tok) and re.fullmatch(r"[\d.,\s]+", tok.strip()):
        num = re.sub(r"\D", "", tok)
        digits = re.sub(r"(?<=\d)[,.\s](?=\d)", "", text_en)
        return re.search(rf"(?<!\d){num}(?!\d)", digits) is not None
    return _loose(tok) in flat


def _back_translation(d: dict[str, Any], protected: dict[str, set[str]]) -> dict[str, Any]:
    lang = d["language"]
    if lang == "en":
        return {"pass": True, "skipped": True, "reason": "source language", "missing": [], "segments": []}
    segs = d["segments"]
    try:
        # The glossary keeps official terms (e.g. "Transfer Board") fixed, so a missing term is a real omission.
        back = get_ai().translate([s["text"] for s in segs], "en", source=lang, glossary=settings().glossary or None)
    except Exception as e:  # noqa: BLE001 - a failed check blocks release
        return {"pass": False, "error": str(e), "missing": ["<translation failed>"], "segments": []}
    missing, per = [], []
    for s, en in zip(segs, back):
        flat = _loose(en)
        miss = sorted(tok for tok in protected.get(s["key"], set()) if not _in_back_translation(tok, en, flat))
        per.append({"segment": s["key"], "pass": not miss, "missing": miss, "text_en": en})
        missing += [f"{s['key']}:{m}" for m in miss]
    return {"pass": not missing, "missing": missing, "segments": per}
