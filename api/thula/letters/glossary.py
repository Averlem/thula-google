"""Official terminology in English, Sinhala and Tamil.

data/glossary/terms.csv is the source. Every Sinhala and Tamil entry is machine-drafted and marked
`needs_native_review` until a native speaker signs it off. The same file is exported as a Cloud Translation
"equivalent term set" glossary (translation_glossary.csv), so the letters and the translation back-check use
identical terms.
"""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

from thula.config import REPO

TERMS_CSV = REPO / "data" / "glossary" / "terms.csv"
TRANSLATION_CSV = REPO / "data" / "glossary" / "translation_glossary.csv"
LANGS = ("en", "si", "ta")


@lru_cache(maxsize=1)
def terms() -> dict[str, dict[str, str]]:
    with TERMS_CSV.open(encoding="utf-8", newline="") as f:
        return {row["key"]: row for row in csv.DictReader(f)}


def term(key: str, lang: str) -> str:
    row = terms().get(key)
    if row is None:
        raise KeyError(f"glossary has no term '{key}'")
    return row.get(lang) or row["en"]


def subject_label(code: str, lang: str) -> str:
    row = terms().get(f"subject_{code}")
    return (row.get(lang) or row["en"]) if row else code.replace("_", " ")


def medium_label(code: str, lang: str) -> str:
    row = terms().get(f"medium_{code}")
    return (row.get(lang) or row["en"]) if row else code


def phrase_for_english(text: str, lang: str) -> str | None:
    """Translate a known English phrase (e.g. the appeal route) by exact glossary match."""
    for row in terms().values():
        if row["en"] == text:
            return row.get(lang) or row["en"]
    return None


def review_status(lang: str) -> str:
    """Review state of the drafted terms in this language."""
    if lang == "en":
        return "source"
    states = {row.get("review", "") for row in terms().values()}
    return "needs_native_review" if "needs_native_review" in states else "reviewed"


def export_translation_glossary(path: Path = TRANSLATION_CSV) -> Path:
    """Write an equivalent-term-set CSV: header row of language codes, then one row per term."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(LANGS)
        for row in terms().values():
            if all(row.get(lang) for lang in LANGS):
                w.writerow([row[lang] for lang in LANGS])
    return path


if __name__ == "__main__":
    print(export_translation_glossary())
