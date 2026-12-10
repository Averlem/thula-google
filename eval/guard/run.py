"""Privacy-guard evaluation on the SYNTHETIC label set (project doc §8: PII recall >= 0.98, category acc >= 0.90).

Modes:
  rules   - rule layer + keyword classifier only (always available, no network)
  guard   - the Gemma guard service (--guard-url http://localhost:8081)
  gemini  - zero-shot Gemini baseline (THULA_AI_MODE=live; sends synthetic text only)

Metrics per label: recall (gold span covered >= 50 % by a prediction of the same label) and precision.
"redaction recall" counts a gold span as hidden if ANY predicted span covers it: that is the privacy number.
Results are SYNTHETIC-SET numbers and are written to eval/guard/results/<mode>-<dataset>-<date>.json.
--data picks the set: the templated synthetic_guard_v1 (default) or the held-out heldout_guard_v1.

    python eval/guard/run.py --mode rules
    python eval/guard/run.py --mode rules --data guard/train/data/heldout_guard_v1.jsonl
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "api"))

from thula.intake.redact import LABELS, Span, call_guard, locate, merge_spans, redact  # noqa: E402

DATA = REPO / "guard/train/data/synthetic_guard_v1.jsonl"


def _cover(a: dict | Span, b: dict | Span) -> float:
    """Fraction of a covered by b."""
    a0, a1 = (a["start"], a["end"]) if isinstance(a, dict) else (a.start, a.end)
    b0, b1 = (b["start"], b["end"]) if isinstance(b, dict) else (b.start, b.end)
    return max(0, min(a1, b1) - max(a0, b0)) / max(1, a1 - a0)


RETRIES = [0]  # guard calls retried after a transport error, reported in the results


def predict(mode: str, text: str, language: str, guard_url: str | None) -> tuple[list[Span], str, str]:
    """Spans, reason and what actually answered (the guard falls back to its rules when Gemma does not answer)."""
    if mode == "rules":
        r = redact(text, language, use_guard=False)
        return r.spans, r.reason_category, "rules"
    if mode == "guard":
        from thula.intake.redact import GuardUnavailable

        for attempt in range(3):  # a transport error (e.g. the local proxy) is retried; the guard's own answer is not
            try:
                g = call_guard(text, language, guard_url or "", timeout=300.0)
                break
            except GuardUnavailable:
                if attempt == 2:
                    raise
                RETRIES[0] += 1
                time.sleep(10)
        return [Span(s["start"], s["end"], s["label"]) for s in g["spans"]], g["reason_category"], g.get("model", "?")
    if mode == "gemini":
        sys.path.insert(0, str(REPO / "guard"))
        from app import SCHEMA, SYSTEM, model_entities  # same instructions as the guard: a fair zero-shot baseline

        from thula.ai import get_ai

        out = get_ai().generate_json("guard_zero_shot", f"Language: {language}\nText:\n{text}", SCHEMA, system=SYSTEM)
        spans = [s for value, label in model_entities(out) for s in locate(text, value, label)]
        return merge_spans(spans), out.get("reason_category", "other"), get_ai().last_model or "?"  # who answered
    raise SystemExit(f"unknown mode {mode}")


def evaluate(mode: str, guard_url: str | None = None, limit: int | None = None, data: Path = DATA) -> dict:
    rows = [json.loads(line) for line in data.read_text("utf-8").splitlines()][:limit]
    tp_r, fn_r, tp_p, fp_p = defaultdict(int), defaultdict(int), defaultdict(int), defaultdict(int)
    hidden = total = correct_reason = 0
    answered_by: Counter = Counter()
    row_s: list[float] = []
    name_misses = []
    t0 = time.perf_counter()
    for r in rows:
        t_row = time.perf_counter()
        pred, reason, by = predict(mode, r["text"], r["language"] if r["language"] != "mixed" else "si", guard_url)
        row_s.append(time.perf_counter() - t_row)
        answered_by[by] += 1
        correct_reason += reason == r["reason_category"]
        for span_index, g in enumerate(r["spans"]):
            total += 1
            hidden += any(_cover(g, p) >= 0.5 for p in pred)
            if any(p.label == g["label"] and _cover(g, p) >= 0.5 for p in pred):
                tp_r[g["label"]] += 1
            else:
                fn_r[g["label"]] += 1
                if g["label"] == "NAME" and r.get("heldout") and mode == "guard":
                    name_misses.append({"id": r["id"], "span_index": span_index, "answered_by": by})
        for p in pred:
            if any(g["label"] == p.label and _cover(p, g) >= 0.5 for g in r["spans"]):
                tp_p[p.label] += 1
            else:
                fp_p[p.label] += 1
    per_label = {}
    for lab in LABELS:
        rec_d, pre_d = tp_r[lab] + fn_r[lab], tp_p[lab] + fp_p[lab]
        if rec_d or pre_d:
            per_label[lab] = {"recall": round(tp_r[lab] / rec_d, 4) if rec_d else None,
                              "precision": round(tp_p[lab] / pre_d, 4) if pre_d else None,
                              "gold": rec_d, "predicted": pre_d}
    return {
        "dataset": f"{data.stem} (SYNTHETIC{', templated' if data == DATA else ''}; not real-world accuracy)",
        "mode": mode, "examples": len(rows), "date": date.today().isoformat(),
        "redaction_recall_any_label": round(hidden / total, 4) if total else None,
        "reason_accuracy": round(correct_reason / len(rows), 4) if rows else None,
        "per_label": per_label, "seconds": round(time.perf_counter() - t0, 2),
        # Who answered each row. In guard mode a row answered by "fallback:rules" is the rule layer, not Gemma.
        "answered_by": dict(answered_by),
        "guard_call_retries": RETRIES[0],
        **({"missed_name_spans": name_misses} if mode == "guard" and any(r.get("heldout") for r in rows) else {}),
        "seconds_per_row": {"median": round(statistics.median(row_s), 2), "max": round(max(row_s), 2)} if row_s else None,
        **({"warning": f"{sum(n for k, n in answered_by.items() if k.startswith('fallback'))} of {len(rows)} rows were "
                       "answered by the guard's rule fallback, not the model"}
           if any(k.startswith("fallback") for k in answered_by) else {}),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["rules", "guard", "gemini"], default="rules")
    ap.add_argument("--guard-url")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--data", type=Path, default=DATA)
    a = ap.parse_args()
    if a.limit is not None and a.limit <= 0:
        ap.error("--limit must be positive")
    data = a.data.resolve()
    res = evaluate(a.mode, a.guard_url, a.limit, data)
    suffix = f"-limit-{a.limit}" if a.limit is not None else ""
    out = REPO / "eval/guard/results" / f"{a.mode}-{data.stem}-{res['date']}{suffix}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
