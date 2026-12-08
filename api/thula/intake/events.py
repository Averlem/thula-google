"""Eventarc CloudEvents for Cloud Storage "object finalized", in both HTTP modes.

Binary mode: attributes in `ce-*` headers, body = the event data (the GCS object resource as JSON).
Structured mode: Content-Type application/cloudevents+json, body = {specversion, type, source, id, data: {...}}.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Mapping

FINALIZED = "google.cloud.storage.object.v1.finalized"
_UPLOAD_PATH = re.compile(r"^uploads/(?P<teacher>[A-Za-z0-9_-]{1,40})/(?P<job>j[0-9a-f]{24})/[^/]+$")


class BadEvent(ValueError):
    pass


@dataclass(frozen=True)
class StorageEvent:
    id: str
    type: str
    bucket: str
    name: str
    generation: str
    content_type: str | None
    metadata: dict[str, str]

    @property
    def key(self) -> str:
        return f"{self.bucket}/{self.name}#{self.generation}"

    def upload_ids(self) -> tuple[str, str] | None:
        """(teacher_id, job_id) when the object follows uploads/{teacher_id}/{job_id}/{filename}."""
        m = _UPLOAD_PATH.match(self.name)
        return (m["teacher"], m["job"]) if m else None


def parse_event(headers: Mapping[str, str], body: bytes) -> StorageEvent:
    h = {k.lower(): v for k, v in headers.items()}
    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError:
        raise BadEvent("body is not JSON") from None
    if h.get("content-type", "").startswith("application/cloudevents+json") or (
            isinstance(payload, dict) and "specversion" in payload and "data" in payload):
        attrs, data = payload, payload.get("data") or {}
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError:
                raise BadEvent("structured event data is not JSON") from None
    elif "ce-type" in h:
        attrs = {"id": h.get("ce-id", ""), "type": h["ce-type"], "source": h.get("ce-source", "")}
        data = payload
    else:
        raise BadEvent("not a CloudEvent (no ce-* headers, not structured)")
    if attrs.get("type") != FINALIZED:
        raise BadEvent(f"unexpected event type {attrs.get('type')!r}")
    if not isinstance(data, dict) or not data.get("bucket") or not data.get("name"):
        raise BadEvent("event data has no bucket/name")
    return StorageEvent(
        id=str(attrs.get("id", "")), type=attrs["type"], bucket=data["bucket"], name=data["name"],
        generation=str(data.get("generation", "0")), content_type=data.get("contentType"),
        metadata={str(k): str(v) for k, v in (data.get("metadata") or {}).items()},
    )
