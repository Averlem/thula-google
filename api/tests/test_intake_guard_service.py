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


def test_dedicated_name_field_preserves_offsets_and_health(monkeypatch):
    assert "names" in guard.SCHEMA["required"]
    text = "Sender: L. Vemori\nSigned, L. Vemori. Recovering from a sprain."
    monkeypatch.setattr(guard, "ask_model", lambda *_: {
        "medical": ["sprain"], "names": ["L. Vemori"], "entities": [], "reason_category": "medical"})
    out = guard.redact_endpoint(guard.RedactIn(text=text))
    assert [(s["start"], text[s["start"]:s["end"]], s["label"]) for s in out["spans"]] == [
        (text.index("L. Vemori"), "L. Vemori", "NAME"),
        (text.rindex("L. Vemori"), "L. Vemori", "NAME"),
        (text.index("sprain"), "sprain", "MEDICAL")]


def test_model_request_turns_thinking_off(monkeypatch):
    """With thinking on, Gemma 4 wrote ~600 hidden tokens per request: 90-110 s on Cloud Run's 4 vCPU, so every
    call hit the 60 s timeout and the guard silently ran on rules only (9 Dec 2026). Off: 13-15 s."""
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": '{"entities": [], "reason_category": "other"}'}}

    def fake_post(url, timeout, json):
        sent.update(json, url=url, timeout=timeout)
        return Resp()

    monkeypatch.setattr(guard.httpx, "post", fake_post)
    assert guard.ask_model(TEXT, "en") == {"entities": [], "reason_category": "other"}
    assert sent["think"] is False and sent["keep_alive"] == -1
    assert sent["options"]["temperature"] == 0 and sent["options"]["num_predict"] <= 512
    assert sent["format"] == guard.SCHEMA and sent["timeout"] == guard.TIMEOUT



def test_medical_details_have_their_own_field_filled_first(monkeypatch):
    """Held-out set, 9 Dec 2026: with one mixed list Gemma left out medical words (recall 0.05)."""
    assert list(guard.SCHEMA["properties"])[0] == "medical" and "medical" in guard.SCHEMA["required"]
    monkeypatch.setattr(guard, "ask_model", lambda text, lang: {
        "medical": ["kidney stones"], "entities": [{"text": "Nimal Perera", "label": "NAME"}],
        "reason_category": "medical"})
    out = guard.redact_endpoint(guard.RedactIn(text="Nimal Perera has kidney stones.", language="en"))
    labels = {(o["start"], o["label"]) for o in out["spans"]}
    assert (0, "NAME") in labels and (17, "MEDICAL") in labels and out["model"] == guard.GUARD_MODEL
