"""Few-shot translation of Thula's Sinhala and Tamil wording, in the register of the official circular.

Why: the Sinhala and Tamil letter templates and web strings were machine-drafted and read as translated English.
The Ministry issued circular 20/2007 in English, Sinhala and Tamil, so the repo already holds an official parallel
text (data/circulars/NTTP-20-2007-{en,si,ta}.pages.json). Clauses that line up across the issues (same clause id,
same numbers, similar length) become few-shot examples of how the Ministry itself writes these sentences, and the
glossary terms that the official issue actually uses become required terms. Gemini (task "fewshot_translate")
then translates each string in that register.

Code checks every candidate: placeholders such as {school} must survive exactly, the attested glossary term must
be used wherever its English term appears, and nothing is applied automatically. The output is a review file of
candidates with the checks' results, for a native speaker to accept or correct (the strings stay
needs_native_review until then).

    THULA_AI_MODE=live .venv/bin/python -m thula.letters.fewshot --target letters --lang si --out FILE
    THULA_AI_MODE=live .venv/bin/python -m thula.letters.fewshot --target web --lang si --out FILE

Web strings default to the everyday register instead (a native speaker's ask: app text must not sound like a
circular): the examples are then the app's own reviewed wording. Rank candidates with thula.letters.naturalness.
"""

from __future__ import annotations

import argparse
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from thula.ai import get_ai, register_stub
from thula.config import REPO
from thula.letters import glossary as g

CIRCULARS = REPO / "data" / "circulars"
LANG_NAMES = {"si": "Sinhala", "ta": "Tamil"}
PLACEHOLDER = re.compile(r"\{[a-z_]+\}")
_DIGITS = re.compile(r"\d+")
_MARK = "STRINGS_JSON:"

SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"key": {"type": "string"}, "text": {"type": "string"}, "note": {"type": "string"}},
        "required": ["key", "text"]}}},
    "required": ["items"],
}


# --------------------------------------------------------------------------- examples from the official circular


@lru_cache(maxsize=4)
def _clauses(lang: str) -> dict[str, str]:
    from thula.compiler.ocr import load_fixture
    from thula.compiler.segment import segment

    path = CIRCULARS / f"NTTP-20-2007-{lang}.pages.json"
    return {c["clause"]: " ".join(c["text"].split()) for c in segment(load_fixture(path)) if c.get("text")}


def parallel_examples(lang: str, *, min_chars: int = 60, max_chars: int = 700) -> list[dict[str, str]]:
    """English and official-translation clause pairs that line up: same clause id, the same numbers in both, and a
    length ratio a translation can have. Clauses whose segmentation differs across the issues are left out."""
    en, other = _clauses("en"), _clauses(lang)
    out = []
    for cid, a in en.items():
        b = other.get(cid)
        if not b or cid == "preamble" or not (min_chars <= len(a) <= max_chars):
            continue
        ratio = len(b) / len(a)
        if sorted(_DIGITS.findall(a)) == sorted(_DIGITS.findall(b)) and 0.6 <= ratio <= 2.2:
            out.append({"clause": cid, "en": a, lang: b})
    return out


def attested_terms(lang: str) -> dict[str, str]:
    """Glossary terms (English -> target) whose target wording appears in the official issue of the circular, so
    the Ministry's own text backs them. Other glossary terms are machine-drafted and only suggested."""
    official = " ".join(_clauses(lang).values())
    return {row["en"]: row[lang] for row in g.terms().values() if row.get(lang) and row[lang] in official}


def suggested_terms(lang: str) -> dict[str, str]:
    att = attested_terms(lang)
    return {row["en"]: row[lang] for row in g.terms().values() if row.get(lang) and row["en"] not in att}


# --------------------------------------------------------------------------- prompt, checks, translation


EVERYDAY_N = 30  # in-app examples shown for the everyday register


def everyday_examples(lang: str, skip: set[str] = frozenset()) -> list[dict[str, str]]:
    """The app's own reviewed wording (web/lib/i18n), as examples of the everyday tone. Short strings only, and
    none of the strings being translated, so a string is never its own example."""
    en, cur = web_strings(lang)
    rows = [{"key": k, "en": en[k], lang: cur[k]} for k in en if k in cur and k not in skip and cur[k] != en[k]
            and 8 <= len(en[k]) <= 120 and not k.startswith("privacy")]
    return rows[:: max(1, len(rows) // EVERYDAY_N)][:EVERYDAY_N]


def build_prompt(strings: dict[str, str], lang: str, *, context: str, register: str = "official") -> tuple[str, str]:
    name = LANG_NAMES[lang]
    if register == "everyday":
        return _everyday_prompt(strings, lang, context=context)
    examples = parallel_examples(lang)
    system = (
        f"You translate a government web application and its decision letters into {name} for Sri Lankan school "
        f"teachers. Write the way the Ministry of Education writes {name} in its official circulars: the examples "
        "below are clauses of circular 20/2007 next to the Ministry's own official translation. Match their "
        "vocabulary and sentence style, but keep sentences short and clear: a teacher reads these on a phone. Do "
        "not translate word for word from English; write what a Sri Lankan official would write. Copy every "
        "placeholder in curly braces, such as {school}, exactly, and keep numbers, rule ids and school names as "
        "they are. Use the required terms exactly. Add nothing the English does not say: no promises, no "
        "greetings, no extra advice. Return one item per key, with the same keys."
    )
    lines = [f"CONTEXT: {context}", "", f"EXAMPLES (English -> official {name}, circular 20/2007):"]
    for ex in examples:
        lines += [f"- [{ex['clause']}] EN: {ex['en']}", f"  {lang.upper()}: {ex[lang]}"]
    req, sug = attested_terms(lang), suggested_terms(lang)
    if req:
        lines += ["", "REQUIRED TERMS (from the official circular):"] + [f"- {k} = {v}" for k, v in req.items()]
    if sug:
        lines += ["", "SUGGESTED TERMS (drafts; use them unless the examples show a better official word):"]
        lines += [f"- {k} = {v}" for k, v in sug.items()]
    lines += ["", _MARK, json.dumps([{"key": k, "en": v} for k, v in strings.items()], ensure_ascii=False)]
    return system, "\n".join(lines)


def _everyday_prompt(strings: dict[str, str], lang: str, *, context: str) -> tuple[str, str]:
    """App text: the tone of a well-made Sri Lankan app, not the formal circular (a native speaker's ask)."""
    name = LANG_NAMES[lang]
    system = (
        f"You write the {name} text of a mobile-friendly web app for Sri Lankan school teachers. Write everyday "
        f"{name}, the way a good Sri Lankan app or a helpful colleague talks: short, warm, polite (address the reader "
        "as ඔබ in Sinhala, நீங்கள் in Tamil), with the common words people actually use. Do not use the formal "
        "register of government circulars, and do not translate word for word from English. Buttons are short "
        "commands. Keep product names (Google, Apple, Gemini, PDF, AI) in English; translate everything else. Copy "
        "every placeholder in curly braces exactly and keep numbers. Add nothing the English does not say. The "
        "examples are the app's own wording, already reviewed: match their tone. Return one item per key."
    )
    lines = [f"CONTEXT: {context}", "", f"EXAMPLES (English -> the app's {name}):"]
    for ex in everyday_examples(lang, set(strings)):
        lines += [f"- EN: {ex['en']}", f"  {lang.upper()}: {ex[lang]}"]
    lines += ["", _MARK, json.dumps([{"key": k, "en": v} for k, v in strings.items()], ensure_ascii=False)]
    return system, "\n".join(lines)


def _uses(term: str, text: str) -> bool:
    """The term is in the text, allowing for case endings (Sinhala and Tamil inflect the end of a noun)."""
    return all(w[:max(2, len(w) - 2)] in text for w in term.split())


def check(en: str, cand: str, lang: str) -> list[str]:
    """Problems a reviewer must see: lost or invented placeholders, a required term not used, an empty text."""
    problems = []
    if not cand.strip():
        return ["empty"]
    if sorted(PLACEHOLDER.findall(en)) != sorted(PLACEHOLDER.findall(cand)):
        problems.append(f"placeholders changed: {sorted(PLACEHOLDER.findall(en))} -> {sorted(PLACEHOLDER.findall(cand))}")
    for term_en, term_tr in attested_terms(lang).items():
        if term_en.lower() in en.lower() and not _uses(term_tr, cand):
            problems.append(f"required term not used: {term_en} = {term_tr}")
    if sorted(_DIGITS.findall(en)) != sorted(_DIGITS.findall(cand)):
        problems.append("numbers differ from the English")
    return problems


def translate(strings: dict[str, str], lang: str, *, context: str, current: dict[str, str] | None = None,
              batch: int = 25, register: str = "official") -> dict[str, Any]:
    """Candidates for every string, with checks. `current` is the wording in use now, kept for the reviewer."""
    if lang not in LANG_NAMES:
        raise ValueError(f"lang must be one of {sorted(LANG_NAMES)}")
    ai = get_ai()
    keys = list(strings)
    rows = []
    for i in range(0, len(keys), batch):
        part = {k: strings[k] for k in keys[i:i + batch]}
        system, prompt = build_prompt(part, lang, context=context, register=register)
        out = ai.generate_json("fewshot_translate", prompt, SCHEMA, system=system)
        got = {it.get("key"): it for it in (out or {}).get("items", [])}
        for k, en in part.items():
            cand = (got.get(k) or {}).get("text", "")
            rows.append({"key": k, "en": en, "current": (current or {}).get(k), "candidate": cand,
                         "model_note": (got.get(k) or {}).get("note"), "problems": check(en, cand, lang),
                         "review": "needs_native_review"})
    return {"language": lang, "context": context, "mode": "live" if ai.live else "stub",
            "warning": None if ai.live else "STUB: candidates are the English text, not translations.",
            "register": register,
            "examples_used": ([e["key"] for e in everyday_examples(lang)] if register == "everyday"
                              else [e["clause"] for e in parallel_examples(lang)]),
            "required_terms": attested_terms(lang), "items": rows,
            "with_problems": sum(1 for r in rows if r["problems"])}


def _stub(prompt: str, schema: dict[str, Any] | None) -> dict[str, Any]:
    data = json.loads(str(prompt).split(_MARK, 1)[1])
    return {"items": [{"key": d["key"], "text": d["en"]} for d in data]}


register_stub("fewshot_translate", _stub)


# --------------------------------------------------------------------------- sources: letter templates, web strings


def letter_strings(lang: str) -> tuple[dict[str, str], dict[str, str]]:
    from thula.letters.compose import T

    return dict(T["en"]), dict(T[lang])


_TS_ENTRY = re.compile(r'^\s{2}([a-z0-9_]+):\s*"((?:[^"\\]|\\.)*)",', re.MULTILINE)


def web_strings(lang: str) -> tuple[dict[str, str], dict[str, str]]:
    """English and current strings from web/lib/i18n/{en,lang}.ts (simple "key": "text", entries only)."""
    def read(code: str) -> dict[str, str]:
        text = (REPO / "web" / "lib" / "i18n" / f"{code}.ts").read_text("utf-8")
        return {k: json.loads(f'"{v}"') for k, v in _TS_ENTRY.findall(text)}
    return read("en"), read(lang)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--target", choices=["letters", "web"], required=True)
    ap.add_argument("--lang", choices=sorted(LANG_NAMES), required=True)
    ap.add_argument("--keys", nargs="*", help="only these keys")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--register", choices=["everyday", "official"],
                    help="tone: everyday (default for web) or the official circular's (default for letters)")
    a = ap.parse_args(argv)
    register = a.register or ("official" if a.target == "letters" else "everyday")
    en, cur = letter_strings(a.lang) if a.target == "letters" else web_strings(a.lang)
    if a.keys:
        en = {k: v for k, v in en.items() if k in a.keys}
    context = ("Decision letters from a Zonal Education Office's Transfer Board to a teacher" if a.target == "letters"
               else "Buttons, labels and short messages in the Thula web app for teachers, principals and officers")
    res = translate(en, a.lang, context=context, current=cur, register=register)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: res[k] for k in ("language", "mode", "warning", "with_problems")}
                     | {"items": len(res["items"]), "examples": len(res["examples_used"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
