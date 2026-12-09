"""Policy Compiler evaluation: compiled rules vs the gold labels for circular 20/2007.

    THULA_MODE=local .venv/bin/python eval/compiler/run.py            # stub mode: pipeline check only
    THULA_AI_MODE=live THULA_MODE=cloud .venv/bin/python eval/compiler/run.py --engine documentai   # real numbers

A compiled rule matches a gold rule when kind, clause and the key parameters agree (match_key). Precision and recall
are over rules; citation_verified_rate is the share of compiled rules whose quote was found in the source clause.
In stub mode the "model" returns the gold labels, so the numbers only prove the pipeline, never model quality.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "api"))

from thula.ai import get_ai  # noqa: E402
from thula.compiler.compile import compile_clauses  # noqa: E402
from thula.compiler.ocr import ocr_circular  # noqa: E402
from thula.compiler.segment import segment  # noqa: E402

GOLD = REPO / "data" / "rulebooks" / "nttp-2007.gold.json"


def match_key(r: dict) -> tuple:
    k, p, at = r["kind"], r.get("params", {}), r.get("applies_to", {})
    classes = tuple(sorted(at.get("school_classes") or []))
    key: tuple = (k, r["source"]["clause"].replace(" ", ""))
    if k in ("min_service_before_transfer", "max_service_at_station"):
        key += (float(p.get("years", -1)), classes)
    elif k == "first_appointment_school_class":
        key += (tuple(sorted(p.get("school_classes", []))),)
    elif k == "no_involuntary_transfer":
        key += (p.get("condition"), p.get("age"))
    elif k == "eligibility_match":
        key += (tuple(sorted(p.get("match", []))),)
    elif k == "school_classification":
        key += (tuple(sorted(p.get("classes", []))),)
    elif k == "reason_priority":
        key += (tuple(sorted(p.get("requires_evidence", []))),)
    elif k == "hardship_credit":
        key += (classes,)
    return key


def score(compiled: list[dict], gold: list[dict]) -> dict:
    ck = [match_key(r) for r in compiled]
    gk = [match_key(r) for r in gold]
    remaining = list(gk)
    tp = 0
    for k in ck:
        if k in remaining:
            remaining.remove(k)
            tp += 1
    prec = tp / len(ck) if ck else None
    rec = tp / len(gk) if gk else None
    return {"compiled": len(ck), "gold": len(gk), "true_positive": tp,
            "precision": round(prec, 4) if prec is not None else None,
            "recall": round(rec, 4) if rec is not None else None,
            "missed": [list(k) for k in remaining],
            "extra": [list(k) for k in ck if k not in gk]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default=None, choices=[None, "fixture", "documentai", "gemini"])
    ap.add_argument("--out", type=Path, default=REPO / "eval" / "results" / "compiler.json")
    a = ap.parse_args()
    ai = get_ai()
    ocr = ocr_circular(REPO / "data/raw/circulars/NTTP-20-2007-en.pdf", language="en", circular_no="20/2007",
                       document="National Teacher Transfer Policy (2007)", engine=a.engine)
    clauses = segment(ocr)
    res = compile_clauses(clauses, ocr, prefix="NTTP2007")
    gold = json.loads(GOLD.read_text("utf-8"))["rules"]
    sc = score(res["rules"], gold)
    # Procedural records say a clause has no enforceable constraint (no solver effect, thula.rules.rulebook). The
    # gold set labels 2 of them; the compiler writes one for most such clauses, so overall precision mostly counts
    # those. This second score compares the rules that change a plan, on both sides; the overall score is unchanged.
    enf = score([r for r in res["rules"] if r["kind"] != "procedural"], [r for r in gold if r["kind"] != "procedural"])
    rules = res["rules"]
    out = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "live" if ai.live else "stub",
        "warning": None if ai.live else "STUB: the compiler returned gold labels; these numbers test the pipeline, not a model.",
        "model": res["model"], "models_used": ai.models_used(), "ocr_engine": ocr["engine"], "circular": "20/2007 (en)", "clauses": len(clauses),
        **sc,
        "enforceable_rules": {k: enf[k] for k in ("compiled", "gold", "true_positive", "precision", "recall", "missed")},
        "citation_verified_rate": round(sum(1 for r in rules if r["source"].get("quote_verified")) / len(rules), 4) if rules else None,
        "needs_interpretation": sum(1 for r in rules if r["status"] == "needs_interpretation"),
        "rejected_candidates": len(res["rejected"]),
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in out.items() if k not in ("missed", "extra")}, indent=1))


if __name__ == "__main__":
    main()
