"""Terraform's BigQuery files must match the code that writes and reads them (scripts/gen_bq_schema.py).

Before this test, infra/bq_schemas held an earlier design: in the cloud, plan exports and Ask Thula failed while
local runs (SQLite mirror, schema made by the API) passed.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from thula.analytics.export import TABLES, VIEWS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval"))

from run_all import EVAL_RUNS, bq_rows  # noqa: E402


def test_generated_files_are_current():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_bq_schema.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"stale BigQuery files; run python3 scripts/gen_bq_schema.py\n{r.stdout}{r.stderr}"


def test_terraform_creates_every_table_and_allowlisted_view():
    tables = {p.stem for p in (ROOT / "infra" / "bq_schemas").glob("*.json")}
    views = {p.stem for p in (ROOT / "infra" / "bq_views").glob("*.sql")}
    assert tables == set(TABLES) | {"eval_runs"}
    assert views == set(VIEWS)  # Ask Thula's allowlist: every view it may query exists, and no others


def test_view_files_read_only_base_tables_through_terraform_placeholders():
    for p in (ROOT / "infra" / "bq_views").glob("*.sql"):
        sql = p.read_text("utf-8")
        assert "CREATE" not in sql.upper().split("\n", 1)[1], p.name  # Terraform owns the CREATE
        refs = {line.split("`${project}.${dataset}`.")[1].split()[0].rstrip(";),")
                for line in sql.splitlines() if "`${project}.${dataset}`." in line}
        assert refs and refs <= set(TABLES), (p.name, refs)


def test_eval_rows_match_the_eval_runs_schema():
    summary = {"generated_at": "2026-12-09T13:00:00+00:00",
               "results": {"compiler": {"accuracy": 0.97}, "retrieval": {"recall_at_5": 0.9}}}
    rows = bq_rows(summary)
    assert [list(r) for r in rows] == [[c for c, _ in EVAL_RUNS]] * 2
    assert rows[0]["component"] == "compiler" and json.loads(rows[0]["result"]) == {"accuracy": 0.97}
    assert len({r["run_id"] for r in rows}) == 1
    schema = json.loads((ROOT / "infra" / "bq_schemas" / "eval_runs.json").read_text("utf-8"))
    assert [(c["name"], c["type"]) for c in schema] == EVAL_RUNS
