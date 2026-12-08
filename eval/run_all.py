"""Run every eval/<name>/run.py that exists, then collect eval/results/*.json into eval/results/summary.json.

Each run.py owns its own arguments and writes eval/results/<name>.json with at least {"eval": <name>}.
Cloud mode (--bigquery) also appends each result to BigQuery `<project>.<dataset>.eval_runs` (not run locally).

Run:  python eval/run_all.py [--skip plan] [--only compiler,retrieval] [--bigquery]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

EVAL = Path(__file__).resolve().parent
RESULTS = EVAL / "results"


def discover() -> list[str]:
    return sorted(p.parent.name for p in EVAL.glob("*/run.py"))


def run_one(name: str) -> dict:
    t0 = time.perf_counter()
    proc = subprocess.run([sys.executable, str(EVAL / name / "run.py")], capture_output=True, text=True)
    return {"eval": name, "returncode": proc.returncode, "wall_s": round(time.perf_counter() - t0, 1),
            "stderr_tail": proc.stderr[-2000:] if proc.returncode else ""}


def collect() -> dict:
    out = {}
    for p in sorted(RESULTS.glob("*.json")):
        if p.name == "summary.json" or p.stem.startswith("plan_seed_"):  # checkpoints, not results
            continue
        try:
            d = json.loads(p.read_text("utf-8"))
        except json.JSONDecodeError as e:
            out[p.stem] = {"error": f"unreadable: {e}"}
            continue
        out[p.stem] = d.get("summary", d)
    return out


def to_bigquery(summary: dict, project: str, dataset: str) -> None:  # pragma: no cover - cloud only
    from google.cloud import bigquery

    client = bigquery.Client(project=project)
    table = f"{project}.{dataset}.eval_runs"
    at = summary["generated_at"]
    rows = [{"generated_at": at, "eval": name, "result_json": json.dumps(res)} for name, res in summary["results"].items()]
    errors = client.insert_rows_json(table, rows)
    if errors:
        raise RuntimeError(errors)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--skip", default="")
    ap.add_argument("--collect-only", action="store_true")
    ap.add_argument("--bigquery", action="store_true")
    a = ap.parse_args()
    names = [n for n in discover() if (not a.only or n in a.only.split(",")) and n not in a.skip.split(",")]
    runs = [] if a.collect_only else [run_one(n) for n in names]
    for r in runs:
        print(f"{r['eval']}: rc={r['returncode']} {r['wall_s']} s" + (f"\n{r['stderr_tail']}" if r["returncode"] else ""))
    RESULTS.mkdir(parents=True, exist_ok=True)
    summary = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "runs": runs,
               "results": collect(),
               "note": "Targets are in the project doc §8; these are the measured values. Synthetic data is labelled per eval."}
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=1))
    print(f"collected {len(summary['results'])} result files -> {RESULTS / 'summary.json'}")
    if a.bigquery:
        sys.path.insert(0, str(EVAL.parent / "api"))
        from thula.config import settings

        s = settings()
        to_bigquery(summary, s.project, s.bq_dataset)
    if any(r["returncode"] for r in runs):
        sys.exit(1)


if __name__ == "__main__":
    main()
