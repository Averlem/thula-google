"""thula-guard: Gemma privacy guard on Cloud Run (CPU only; the Free Trial has no GPUs).

POST /redact {text, language} -> {spans:[{start,end,label}], reason_category, model}

The model runs in Ollama inside the same container (see Dockerfile). It is asked for entity *strings* and a
reason category under a JSON schema; we locate the strings in the text ourselves, because model-produced character
offsets are unreliable. The rule layer (NIC, phone, email, address, self-introduced names, medical terms) always
runs as well. If the model is unreachable or times out, the rule layer + keyword classifier answer alone and
`model` says "fallback:rules". The service never logs request text.

Config: OLLAMA_URL (default http://127.0.0.1:11434), GUARD_MODEL (default gemma4:e4b; check the tag on build day),
GUARD_TIMEOUT seconds (default 60). LoRA: build a derived model (see README.md) and set GUARD_MODEL to it.
"""

from __future__ import annotations

import logging
import os

import httpx
from fastapi import FastAPI
from pydantic import BaseModel, Field

from thula.intake.redact import LABELS, classify_reason_keywords, locate, merge_spans, rule_spans

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("thula.guard")

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
GUARD_MODEL = os.environ.get("GUARD_MODEL", "gemma4:e4b")
TIMEOUT = float(os.environ.get("GUARD_TIMEOUT", "60"))
REASONS = ["medical", "spouse", "hardship_service", "children_schooling", "other"]

# Health details get their own field, filled first. With one mixed list and thinking off, Gemma listed names and
# NIC numbers and left out the medical words while still calling the request medical (held-out set, 9 Dec 2026:
# MEDICAL recall 0.05, reason accuracy 0.93). The examples below are deliberately not words from the held-out set.
SYSTEM = (
    "You are a privacy filter for Sri Lankan teacher transfer requests written in Sinhala, Tamil, English or a mix. "
    "Copy personal data exactly as it appears in the text (copy the characters, do not translate or correct). "
    "First, in 'medical', list every word or phrase about anyone's health: an illness, disease, condition, "
    "injury, disability, pregnancy, operation or surgery, treatment, therapy, medicine or medical test (for "
    "example 'asthma', 'a broken leg', 'chemotherapy', 'insulin', 'high blood pressure'). "
    "Next, in 'names', copy every person's name, including initials, in the original script and spelling. "
    "Check the sender line, introductions, relatives and other people mentioned in the body, and closing signatures. "
    "Include short or romanised names. Exclude school names, towns and offices. "
    "Then, in 'entities', list the remaining personal data: "
    "ADDRESS = home or postal addresses; NIC = national identity card numbers; PHONE = phone numbers; "
    "EMAIL = email addresses. Then give the main reason for the transfer request: medical, spouse, "
    "hardship_service, children_schooling or other. School names are not personal data."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "medical": {"type": "array", "items": {"type": "string"}},
        "names": {"type": "array", "items": {"type": "string"}},
        "entities": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "label": {"type": "string", "enum": [
                label for label in LABELS if label not in ("MEDICAL", "NAME")]}},
            "required": ["text", "label"]}},
        "reason_category": {"type": "string", "enum": REASONS},
    },
    "required": ["medical", "names", "entities", "reason_category"],
}


def model_entities(out: dict) -> list[tuple[str, str]]:
    """Read dedicated fields and accept entities from the previous schema."""
    pairs = [(m, "MEDICAL") for m in out.get("medical") or [] if isinstance(m, str)]
    pairs += [(name, "NAME") for name in out.get("names") or [] if isinstance(name, str)]
    pairs += [(e.get("text", ""), e["label"]) for e in out.get("entities") or [] if e.get("label") in LABELS]
    return pairs

app = FastAPI(title="thula-guard")


class RedactIn(BaseModel):
    text: str = Field(max_length=20000)
    language: str = "en"


def ask_model(text: str, language: str) -> dict:
    # think=False: Gemma 4 otherwise writes ~600 hidden reasoning tokens first; on 4 vCPU that took 90-110 s per
    # request against 13 s without (Cloud Run benchmark, 9 Dec 2026). num_predict bounds a runaway answer.
    r = httpx.post(f"{OLLAMA_URL}/api/chat", timeout=TIMEOUT, json={
        "model": GUARD_MODEL, "stream": False, "format": SCHEMA, "think": False, "keep_alive": -1,
        "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 512},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": f"Language: {language}\nText:\n{text}"}]})
    r.raise_for_status()
    import json

    return json.loads(r.json()["message"]["content"])


@app.get("/healthz")
def healthz() -> dict:
    try:
        tags = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=3).json().get("models", [])
        ready = any(m.get("name", "").startswith(GUARD_MODEL) for m in tags)
    except Exception:  # noqa: BLE001
        ready = False
    return {"ok": True, "model": GUARD_MODEL, "model_ready": ready}


@app.post("/redact")
def redact_endpoint(body: RedactIn) -> dict:
    spans = rule_spans(body.text)
    reason, model = classify_reason_keywords(body.text), "fallback:rules"
    try:
        out = ask_model(body.text, body.language)
        for value, label in model_entities(out):
            spans += locate(body.text, value, label)
        if out.get("reason_category") in REASONS:
            reason = out["reason_category"]
        model = GUARD_MODEL
    except Exception as e:  # noqa: BLE001 - fall back, never echo the text
        log.warning("model unavailable: %s", type(e).__name__)
    merged = merge_spans(spans)
    return {"spans": [{"start": s.start, "end": s.end, "label": s.label} for s in merged],
            "reason_category": reason, "model": model}
