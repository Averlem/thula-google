import json

from eval.guard import run
from thula.intake.redact import Span


def test_guard_diagnostics_point_to_the_missed_gold_name(monkeypatch, tmp_path):
    row = {"id": "synthetic-1", "language": "en", "text": "Vemori / Telvora", "reason_category": "other",
           "synthetic": True, "heldout": True,
           "spans": [{"start": 0, "end": 6, "label": "NAME"}, {"start": 9, "end": 16, "label": "NAME"}]}
    path = tmp_path / "synthetic.jsonl"
    path.write_text(json.dumps(row), encoding="utf-8")
    monkeypatch.setattr(run, "predict", lambda *_: ([Span(0, 6, "NAME")], "other", "fixture"))
    result = run.evaluate("guard", data=path)
    assert result["missed_name_spans"] == [{"id": "synthetic-1", "span_index": 1, "answered_by": "fixture"}]
    assert result["per_label"]["NAME"]["recall"] == 0.5
