"""Guard service: model entities are located in the text; model down -> rule-layer fallback."""

import importlib
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "guard"))
guard = importlib.import_module("app")

TEXT = "My name is Kumari Silva, I live in Hatton and I am pregnant. Call 0771234567."


def test_model_entities_are_located_and_merged(monkeypatch):
    monkeypatch.setattr(guard, "ask_model", lambda text, lang: {
        "entities": [{"text": "Hatton", "label": "ADDRESS"}, {"text": "not in text", "label": "NAME"},
                     {"text": "Kumari Silva", "label": "NAME"}, {"text": "x", "label": "BOGUS"}],
        "reason_category": "medical"})
    r = TestClient(guard.app).post("/redact", json={"text": TEXT, "language": "en"}).json()
    got = {(TEXT[s["start"]:s["end"]], s["label"]) for s in r["spans"]}
    assert ("Hatton", "ADDRESS") in got and ("Kumari Silva", "NAME") in got and ("0771234567", "PHONE") in got
    assert ("pregnant", "MEDICAL") in got
    assert r["reason_category"] == "medical" and r["model"] == guard.GUARD_MODEL


def test_model_down_falls_back_to_rules(monkeypatch):
    def boom(text, lang):
        raise ConnectionError("ollama down")

    monkeypatch.setattr(guard, "ask_model", boom)
    r = TestClient(guard.app).post("/redact", json={"text": TEXT}).json()
    assert r["model"] == "fallback:rules"
    assert {s["label"] for s in r["spans"]} >= {"NAME", "PHONE", "MEDICAL"}
