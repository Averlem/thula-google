import json
import sys

import pytest

from eval import run_all
from eval.guard import run as guard
from eval.intake import run as intake
from eval.plan import run as plan
from thula.intake.redact import Span


def test_span_metrics_at_half_coverage_and_wrong_label(tmp_path, monkeypatch):
    path = tmp_path / "example.jsonl"
    path.write_text(json.dumps({"text": "ABCD EFGH", "language": "en", "reason_category": "other",
        "spans": [{"start": 0, "end": 4, "label": "NAME"}, {"start": 5, "end": 9, "label": "NAME"}]}))
    monkeypatch.setattr(guard, "predict", lambda *_: ([Span(0, 2, "NAME"), Span(5, 8, "ADDRESS")], "other", "rules"))
    result = guard.evaluate("rules", data=path)
    assert result["redaction_recall_any_label"] == 1
    assert result["per_label"]["NAME"]["recall"] == 0.5
    assert result["per_label"]["NAME"]["precision"] == 1
    assert result["per_label"]["ADDRESS"]["precision"] == 0


def test_intake_school_field_uses_set_f1():
    assert intake.f1({"a", "b"}, {"b", "c", "d"}) == pytest.approx(2 / 5)
    assert intake.f1(set(), {"a"}) == 0


def test_short_runs_cannot_replace_full_results(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "REPO", tmp_path)
    monkeypatch.setattr(guard, "evaluate", lambda *_: {"date": "2026-12-10"})
    monkeypatch.setattr(sys, "argv", ["guard", "--limit", "1"])
    guard.main()
    assert [p.name for p in (tmp_path / "eval/guard/results").iterdir()] == [
        "rules-synthetic_guard_v1-2026-12-10-limit-1.json"]

    monkeypatch.setattr(intake, "REPO", tmp_path)
    monkeypatch.setattr(sys, "argv", ["intake", "--n", "1"])
    intake.main()
    assert len(list((tmp_path / "eval/intake/results").glob("stub-*-n-1.json"))) == 1


def test_collection_excludes_circular_partial_and_stub_results(tmp_path, monkeypatch):
    root = tmp_path / "eval"
    monkeypatch.setattr(run_all, "EVAL", root)
    monkeypatch.setattr(run_all, "RESULTS", root / "results")
    for file in ["results/retrieval.stub.json", "guard/results/rules-synthetic_guard_v1-2026-12-10.json",
                 "guard/results/guard-heldout_guard_v1-2026-12-10-limit-1.json",
                 "guard/results/rules-heldout_guard_v1-2026-12-09.json", "intake/results/stub-2026-12-10.json",
                 "intake/results/live-2026-12-10-n-2.json", "intake/results/live-2026-12-09.json"]:
        path = root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
    assert set(run_all.collect()) == {"guard_rules_heldout_guard_v1", "intake"}


def test_failed_runner_preserves_previous_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(run_all, "RESULTS", tmp_path)
    monkeypatch.setattr(run_all, "discover", lambda: ["guard"])
    monkeypatch.setattr(run_all, "run_one", lambda n: {"eval": n, "returncode": 1, "wall_s": 0, "stderr_tail": ""})
    monkeypatch.setattr(sys, "argv", ["run_all", "--bigquery"])
    path = tmp_path / "summary.json"
    path.write_text("previous")
    with pytest.raises(SystemExit):
        run_all.main()
    assert path.read_text() == "previous"


def test_plan_report_with_zero_why_not_cases():
    saved = json.loads((plan.RESULTS / "plan.json").read_text(encoding="utf-8"))
    run = saved["runs"][0]
    run["timing"]["why_not"] = {"n": 0, "mean_s": None, "median_s": None, "answers": {}}
    assert "why-not timing unavailable" in plan.markdown(saved["summary"], [run])
