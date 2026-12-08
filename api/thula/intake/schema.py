"""Transfer-request extraction schema (what Gemini fills from redacted text; the teacher confirms every field)."""

from __future__ import annotations

from typing import Any

REASONS = ("medical", "spouse", "hardship_service", "children_schooling", "other")
LANGS = ("si", "ta", "en")
EVIDENCE = ("medical_board_report", "marriage_certificate", "spouse_employment_letter", "school_admission_letter",
            "service_letter", "other_document")

_conf = {"type": "number", "minimum": 0, "maximum": 1}

# Kept to the JSON-Schema subset Gemini structured output accepts (no if/then, no $ref).
EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "preferred_schools_text": {
            "type": "array", "maxItems": 5,
            "items": {"type": "string"},
            "description": "School names exactly as the teacher said or wrote them, in preference order.",
        },
        "reason_category": {"type": "string", "enum": list(REASONS)},
        "evidence": {"type": "array", "items": {"type": "string", "enum": list(EVIDENCE)}},
        "language": {"type": "string", "enum": list(LANGS)},
        "current_school_text": {"type": "string"},
        "years_at_station": {"type": "number", "minimum": 0, "maximum": 45},
        "confidence": {
            "type": "object",
            "properties": {"preferred_schools": _conf, "reason_category": _conf, "years_at_station": _conf},
            "required": ["preferred_schools", "reason_category"],
        },
        "needs_officer_judgement": {"type": "boolean"},
        "notes": {"type": "string", "maxLength": 300},
    },
    "required": ["preferred_schools_text", "reason_category", "language", "confidence", "needs_officer_judgement"],
}

# Final structured request after school resolution (stored in `requests`, status awaiting_teacher_confirmation).
REQUEST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": True,
    "required": ["teacher_id", "preferred_schools", "reason", "language", "status", "fields"],
    "properties": {
        "teacher_id": {"type": "string"},
        "preferred_schools": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
        "reason": {"enum": list(REASONS)},
        "evidence_ok": {"type": "boolean"},
        "language": {"enum": list(LANGS)},
        "status": {"enum": ["awaiting_teacher_confirmation", "submitted", "confirmed_by_principal", "rejected"]},
        "source": {"enum": ["chat", "voice", "scan", "form", "text"]},
        "needs_officer_judgement": {"type": "boolean"},
        "fields": {"type": "object"},
    },
}

LOW_CONFIDENCE = 0.6
