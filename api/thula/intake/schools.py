"""Resolve a school name the teacher said or wrote to a school id in the district.

The MoE list uses abbreviations ("M.V.", "M.M.V.", "T.V.") and English spellings; teachers say full names, in
Sinhala or Tamil, or misspell them. We score candidates by rapidfuzz on normalised names (70 %) plus embedding
similarity (30 %), and return the top 3. If the best match is not clearly ahead, the teacher is asked to pick.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from rapidfuzz import fuzz, process

from thula.ai import get_ai
from thula.store import cosine

ABBREV = [  # order matters: longest first
    (r"\bM\.?\s?M\.?\s?V\.?", " MADHYA MAHA VIDYALAYA "),
    (r"\bP\.?\s?T\.?\s?V\.?", " PRIMARY TAMIL VIDYALAYA "),
    (r"\bT\.?\s?M\.?\s?V\.?", " TAMIL MAHA VIDYALAYA "),
    (r"\bT\.?\s?V\.?(?=\s|$)", " TAMIL VIDYALAYA "),
    (r"\bK\.?\s?V\.?(?=\s|$)", " KANISHTA VIDYALAYA "),
    (r"\bP\.?\s?V\.?(?=\s|$)", " PRIMARY VIDYALAYA "),
    (r"\bP\.?\s?S\.?(?=\s|$)", " PRIMARY "),  # "Primary School" ("SCHOOL" is filler)
    (r"\bM\.?\s?V\.?(?=\s|$)", " MAHA VIDYALAYA "),
    (r"\bV\.(?=\s|$)", " VIDYALAYA "),
    (r"\bVIDYALAYAM\b", " VIDYALAYA "),
    # Romanised Sinhala, as Gemini writes a spoken name: "Prathamika Vidyalaya" is a primary school.
    (r"\bPRATHAMIKA\b|\bPRAATHAMIKA\b", " PRIMARY "),
    (r"\bMAHAVIDYALAYA\b", " MAHA VIDYALAYA "),
    (r"\bVIDDYALAYA\b|\bVIDHYALAYA\b|\bVIDYALAYA\b", " VIDYALAYA "),
    (r"\bCOLLAGE\b", " COLLEGE "),
]
FILLER = re.compile(r"\b(?:SCHOOL|THE|NO|NUMBER|OF)\b")
# Words that say what kind of school it is, not which one. Medium words (TAMIL, SINHALA) stay: they tell apart
# schools such as LINDULA SINHALA M.V. and LINDULA TAMIL V.
TYPE_WORDS = re.compile(r"\b(?:PRIMARY|VIDYALAYA|MAHA|MADHYA|KANISHTA|COLLEGE)\b")
# Share of the fuzzy score from the core; the full name (type words included) gives the rest. 0.5 measured best on
# all 543 schools, spoken and misspelled (api/tests/test_intake_schools.py); at 0.6+ one romanised variant
# ("Vidyasekara Vidyalaya") became a confident wrong match.
CORE_WEIGHT = 0.5
CONFIDENT_SCORE = 85.0  # clearly the same name ...
CONFIDENT_MARGIN = 5.0
CLEAR_LEAD_SCORE = 60.0  # ... or a typo'd name that is still far ahead of the next candidate
CLEAR_LEAD_MARGIN = 10.0

# Some transcripts keep the distinctive name in Latin letters and the type in the original script.
NATIVE_TYPES = [
    (re.compile(r"(?<!\S)(?:ප්‍රාථමික(?:\s+විද්‍යාලය)?|ஆரம்ப(?:ப்)?\s+(?:பள்ளி|பாடசாலை))\s*$"), " PRIMARY"),
    (re.compile(r"(?<!\S)(?:මහා\s+විද්‍යාලය|மகா\s+வித்தியாலயம்)\s*$"), " MAHA VIDYALAYA"),
]


def normalise(name: str) -> str:
    if not name.isascii() and re.search(r"[A-Za-z]", name):
        for pattern, replacement in NATIVE_TYPES:
            name = pattern.sub(replacement, name)
    s = " " + name.upper().replace("’", "'").replace(",", " ") + " "  # "M.V., NORWOOD": the comma blocks expansion
    for rx, rep in ABBREV:
        s = re.sub(rx, rep, s)
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = FILLER.sub(" ", s)
    s = re.sub(r"\b0+(\d)", r"\1", s)  # "NO 02" -> "2"
    return re.sub(r"\s+", " ", s).strip()


def core(norm: str) -> str:
    """The part of a normalised name that identifies the school ("VIDYASEKHARA" in VIDYASEKHARA PRIMARY)."""
    return re.sub(r"\s+", " ", TYPE_WORDS.sub(" ", norm)).strip() or norm


def name_score(q: str, ref_norm: str, **_: object) -> float:  # rapidfuzz passes score_cutoff
    """0..100. Generic words ("Primary", "Maha Vidyalaya") are shared by hundreds of schools, so half the score
    comes from the distinctive core alone; the full name still separates X M.V. from X P.V."""
    return CORE_WEIGHT * fuzz.WRatio(core(q), core(ref_norm)) + (1 - CORE_WEIGHT) * fuzz.WRatio(q, ref_norm)


@dataclass(frozen=True)
class SchoolRef:
    id: str
    name: str
    zone: str
    norm: str


@dataclass
class Match:
    school_id: str
    name: str
    zone: str
    score: float  # 0..100


def _seed_stamp() -> str:
    """Changes only when the demo data is re-seeded (not on every request), so caches stay valid between seeds."""
    from thula.store import get_store

    m = get_store().get("meta", "demo") or {}
    return m.get("seed_id") or m.get("seeded_at") or "unseeded"


def district_schools(district: str) -> tuple[SchoolRef, ...]:
    """Schools from the store if seeded, else straight from the MoE 2024 list."""
    return _district_schools(district, _seed_stamp())


@lru_cache(maxsize=4)
def _district_schools(district: str, stamp: str) -> tuple[SchoolRef, ...]:
    from thula.store import get_store

    rows = [r for r in get_store().query("schools") if not district or r.get("district", district) == district]
    if rows:
        return tuple(SchoolRef(r["id"], r["name"], r.get("zone", ""), normalise(r["name"])) for r in rows)
    try:
        from thula.synth import load_schools  # local / tests: read the MoE 2024 list directly
    except ImportError:  # slim images (pipeline) rely on the seeded `schools` collection; the stamp changes on seed
        return ()
    return tuple(SchoolRef(f"S{r['census_no']}", r["name"], r["zone"], normalise(r["name"])) for r in load_schools(district))


def _school_vectors(district: str) -> tuple[tuple[float, ...], ...]:
    return _school_vectors_at(district, _seed_stamp())


@lru_cache(maxsize=4)
def _school_vectors_at(district: str, stamp: str) -> tuple[tuple[float, ...], ...]:
    refs = district_schools(district)
    return tuple(tuple(v) for v in get_ai().embed([r.norm for r in refs], task_type="RETRIEVAL_DOCUMENT"))


def school_lookup(name_text: str, district: str, k: int = 3) -> dict:
    """Top-k candidates and whether the best one is confident enough to use without asking."""
    refs = district_schools(district)
    q = normalise(name_text)
    if not q or not refs or k < 1:
        return {"query": name_text, "candidates": [], "confident": False}
    fuzzy = process.extract(q, [r.norm for r in refs], scorer=name_score, limit=max(15, k))
    qv = get_ai().embed([q], task_type="RETRIEVAL_QUERY")[0]
    vecs = _school_vectors(district)
    scored = []
    for _, fscore, idx in fuzzy:
        sim = max(0.0, cosine(qv, list(vecs[idx]))) * 100
        scored.append((0.7 * fscore + 0.3 * sim, idx))
    scored.sort(key=lambda t: -t[0])
    # Confidence compares the best two candidates even when the caller displays only one.
    top = round(scored[0][0], 1)
    second = round(scored[1][0], 1) if len(scored) > 1 else 0.0
    lead = top - second
    confident = (top >= CONFIDENT_SCORE and lead >= CONFIDENT_MARGIN) or (top >= CLEAR_LEAD_SCORE and lead >= CLEAR_LEAD_MARGIN)
    cands = [Match(refs[i].id, refs[i].name, refs[i].zone, round(s, 1)) for s, i in scored[:k]]
    return {"query": name_text, "candidates": [c.__dict__ for c in cands], "confident": confident}
