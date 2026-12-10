"""Request-understanding evaluation (project doc §8: field-level F1 >= 0.90) on ~60 SYNTHETIC requests.

Requests are built from REAL Nuwara Eliya school names (MoE 2024 list) written the way teachers write them
(full words instead of MoE abbreviations, some misspellings), with synthetic people. Fields scored:
preferred schools (resolved ids, order-insensitive F1), reason category, years at station.
Stub mode exercises the plumbing; live mode (THULA_AI_MODE=live) measures Gemini.

    python eval/intake/run.py [--n 60]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "api"))

from thula.ai import get_ai  # noqa: E402
from thula.config import settings  # noqa: E402
from thula.intake.extract import extract_request, resolve_request  # noqa: E402
from thula.intake.redact import redact  # noqa: E402
from thula.intake.schools import district_schools  # noqa: E402

REASON_TEXT = {
    "en": {"medical": "I need treatment for my illness at the hospital.", "spouse": "My wife works in Hatton.",
           "children_schooling": "My children go to school in Nuwara Eliya.",
           "hardship_service": "I have served in a difficult school.", "other": "I want to be closer to home."},
    "si": {"medical": "මට රෝගයක් සඳහා ප්‍රතිකාර අවශ්‍යයි.", "spouse": "මගේ බිරිඳ හැටන් හි සේවය කරයි.",
           "children_schooling": "මගේ දරුවන් නුවරඑළියේ පාසල් යයි.", "hardship_service": "මම දුෂ්කර පාසලක සේවය කළෙමි.",
           "other": "නිවසට ළඟ පාසලකට යාමට කැමැත්තෙමි."},
    "ta": {"medical": "எனக்கு நோய்க்கு சிகிச்சை தேவை.", "spouse": "என் மனைவி ஹட்டனில் பணிபுரிகிறார்.",
           "children_schooling": "என் பிள்ளைகள் நுவரெலியாவில் படிக்கிறார்கள்.",
           "hardship_service": "நான் கஷ்டப் பிரதேச பாடசாலையில் சேவையாற்றினேன்.",
           "other": "வீட்டிற்கு அருகில் செல்ல விரும்புகிறேன்."},
}
YEARS = {"en": "I have served {n} years at my school.", "si": "මම වසර {n} ක් සේවය කළෙමි.",
         "ta": "நான் {n} ஆண்டுகள் சேவையாற்றினேன்."}


def spoken(name: str, rng: random.Random) -> str:
    """How a teacher might write an MoE name: expand abbreviations, title case, sometimes a typo."""
    s = name.replace("M.M.V.", "Madhya Maha Vidyalaya").replace("M.V.", "Maha Vidyalaya").replace(
        "T.V.", "Tamil Vidyalaya").replace("K.V.", "Kanishta Vidyalaya").replace("P.V.", "Primary Vidyalaya")
    s = s.replace(" V.", " Vidyalaya").title()
    if rng.random() < 0.25 and len(s) > 8:
        i = rng.randrange(2, len(s) - 2)
        s = s[:i] + s[i + 1:]  # drop one character
    return s


def build(n: int, seed: int = 11) -> list[dict]:
    rng = random.Random(seed)
    refs = list(district_schools(settings().district))
    rows = []
    for i in range(n):
        lang = ["en", "si", "ta"][i % 3]
        picks = rng.sample(refs, rng.randint(1, 3))
        reason = list(REASON_TEXT["en"])[i % 5]
        years = rng.randint(2, 15)
        lines = [f"{k + 1}. {spoken(p.name, rng)}" for k, p in enumerate(picks)]
        text = "\n".join([YEARS[lang].format(n=years), REASON_TEXT[lang][reason], "Preferred schools:", *lines])
        rows.append({"id": f"req-{i:03d}", "text": text, "language": lang, "synthetic": True,
                     "gold": {"schools": [p.id for p in picks], "reason": reason, "years": years}})
    return rows


def f1(pred: set, gold: set) -> float:
    if not pred and not gold:
        return 1.0
    tp = len(pred & gold)
    p = tp / len(pred) if pred else 0.0
    r = tp / len(gold) if gold else 0.0
    return 2 * p * r / (p + r) if p + r else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=60)
    a = ap.parse_args()
    if a.n < 1:
        ap.error("--n must be positive")
    rows = build(a.n)
    s_f1 = reason_ok = years_ok = 0.0
    misses = []
    for r in rows:
        red = redact(r["text"], r["language"], use_guard=False)
        ex = extract_request(red.text, r["language"])
        res = resolve_request(ex, settings().district)
        sf = f1(set(res["preferred_schools"]), set(r["gold"]["schools"]))
        s_f1 += sf
        reason_ok += res["reason"] == r["gold"]["reason"]
        years_ok += (res["years_at_station"] or -1) == r["gold"]["years"]
        if sf < 1:
            misses.append({"id": r["id"], "gold": r["gold"]["schools"], "got": res["preferred_schools"],
                           "unresolved": res["unresolved_ranks"]})
    n = len(rows)
    out = {"dataset": f"synthetic intake requests v1 ({n}, real MoE school names, SYNTHETIC people)",
           "ai_live": settings().ai_live, "date": date.today().isoformat(),
           "f1_preferred_schools": round(s_f1 / n, 4), "acc_reason": round(reason_ok / n, 4),
           "acc_years": round(years_ok / n, 4),
           "field_f1_mean": round((s_f1 + reason_ok + years_ok) / (3 * n), 4), "school_misses": misses[:10],
           # answers per model: with the fallback, the configured model is not necessarily the one that answered
           "models_used": get_ai().models_used()}
    suffix = "" if n == 60 else f"-n-{n}"
    dest = REPO / "eval/intake/results" / f"{'live' if out['ai_live'] else 'stub'}-{out['date']}{suffix}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "school_misses"}, indent=2, ensure_ascii=False))
    print(f"school misses: {len(misses)}")


if __name__ == "__main__":
    main()
