"""Letter faithfulness evaluation (project doc §8: "Letter faithfulness: 100% before release").

Measures two things and writes eval/results/letters.json:
  1. faithfulness  - share of composed letters that pass the Auditor (fixtures, plus a real plan if given)
  2. auditor recall - share of injected faults (wrong school, number, rule id, quote, promise, forged claim)
                      that the Auditor catches. Target: 100%.
Mode is recorded: in stub mode back-translation is a pass-through, so the back-translation check is NOT
measured; run with THULA_AI_MODE=live for that. Native-speaker language ratings are a separate, human step.

Usage:  .venv/bin/python eval/letters/run.py [--plan-id PLAN] [--max-people N] [--rephrase]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

os.environ.setdefault("THULA_MODE", "local")

from thula.ai import get_ai  # noqa: E402
from thula.letters.audit import audit_letter  # noqa: E402
from thula.letters.compose import LANGS  # noqa: E402
from thula.letters.service import compose_audited  # noqa: E402
from thula.letters.fixtures import fixtures  # noqa: E402
from thula.letters.mutations import MUTATIONS  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "results" / "letters.json"


def _facts_sets(plan_id: str | None, max_people: int) -> list[tuple[str, dict]]:
    sets = [(f"fixture:{n}", f) for n, f in fixtures().items()]
    if plan_id:
        try:
            from thula.service.plans import letter_facts
            from thula.store import get_store
        except ImportError as e:
            print(f"plan letters skipped: {e}", file=sys.stderr)
            return sets
        people = sorted({i["person_id"] for i in get_store().query("plan_items", [("plan_id", "==", plan_id)])})
        for pid in people[:max_people]:
            sets.append((f"plan:{plan_id}:{pid}", letter_facts(plan_id, pid)))
    return sets


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-id")
    ap.add_argument("--max-people", type=int, default=200)
    ap.add_argument("--rephrase", action="store_true")
    a = ap.parse_args()

    t0 = time.perf_counter()
    sets = _facts_sets(a.plan_id, a.max_people)
    letters = passed = rephrased = rejected = 0
    fail_checks: Counter[str] = Counter()
    rejected_checks: Counter[str] = Counter()
    rejected_examples = []
    mut_applied: Counter[str] = Counter()
    mut_caught: Counter[str] = Counter()
    failed_examples = []
    for name, facts in sets:
        for lang in LANGS:
            # the product's path: Gemini's phrasing is kept only if it passes the audit, else the template is used
            letter, res, rej = compose_audited(facts, lang, rephrase=a.rephrase)
            letters += 1
            rephrased += letter.phrasing == "gemini"
            if rej:
                rejected += 1
                rejected_checks.update(f["check"] for f in rej["failures"])
                if len(rejected_examples) < 10:
                    rejected_examples.append({"letter": f"{name}:{lang}", "failures": rej["failures"][:3]})
            passed += res["pass"]
            if not res["pass"]:
                fail_checks.update(f["check"] for f in res["failures"])
                if len(failed_examples) < 10:
                    failed_examples.append({"letter": f"{name}:{lang}", "failures": res["failures"][:3]})
            good = letter.to_dict()
            for m, fn in MUTATIONS.items():
                bad = fn(good, facts)
                if bad is None:
                    continue
                mut_applied[m] += 1
                mut_caught[m] += not audit_letter(bad, facts, back_translate=False)["pass"]

    total_applied, total_caught = sum(mut_applied.values()), sum(mut_caught.values())
    result = {
        "eval": "letters",
        "ai_mode": "live" if get_ai().live else "stub",
        "models_used": get_ai().models_used(),
        "note": ("Fixtures are hand-built from synthetic people and real MoE school names; this measures the "
                 "composer + Auditor pipeline, not language quality. Sinhala/Tamil templates are machine-drafted "
                 "(needs_native_review). In stub mode back-translation is a pass-through and is not measured."),
        "sources": {"fixtures": sum(1 for n, _ in sets if n.startswith("fixture:")),
                    "plan_people": sum(1 for n, _ in sets if n.startswith("plan:")), "plan_id": a.plan_id},
        "rephrase": a.rephrase,
        # what teachers receive (after the template fallback)
        "faithfulness": {"letters": letters, "passed_audit": passed,
                         "rate": round(passed / letters, 4) if letters else None,
                         "failure_checks": dict(fail_checks), "examples": failed_examples},
        # Gemini phrasing (with --rephrase): kept when it passes the audit, rejected (template used) when it does not
        "phrasing": {"gemini_kept": rephrased, "rejected_by_audit": rejected,
                     "rejected_checks": dict(rejected_checks), "rejected_examples": rejected_examples}
        if a.rephrase else None,
        "auditor_recall": {"injected": total_applied, "caught": total_caught,
                           "rate": round(total_caught / total_applied, 4) if total_applied else None,
                           "by_mutation": {m: {"injected": mut_applied[m], "caught": mut_caught[m]} for m in MUTATIONS}},
        "seconds": round(time.perf_counter() - t0, 2),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({k: result[k] for k in ("ai_mode", "faithfulness", "auditor_recall")}, ensure_ascii=False, indent=1)[:1500])
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
