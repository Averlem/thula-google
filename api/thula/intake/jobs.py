"""The intake pipeline (project doc Figure 4): screen -> read -> redact -> extract -> resolve -> draft request.

Every step writes its status to `jobs/{job_id}` so the teacher sees progress (the PWA polls the job).
Idempotent: a job id is derived from bucket/object#generation (uploads) or from a caller-supplied key, and a job
that already reached a terminal state is not run again. Transient errors are retried with backoff; anything that
still fails is recorded in `dead_letter` (with no document content) and the job is marked failed.

Privacy: the raw OCR/STT text is held in memory only. Only the redacted text and entity counts are stored.
"""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Any, Callable

from thula.config import settings
from thula.intake.extract import extract_request, resolve_request
from thula.intake.redact import redact
from thula.intake.services import Services, TransientError, get_services
from thula.store import Store, now_iso

log = logging.getLogger("thula.intake.jobs")

TERMINAL = {"awaiting_teacher_confirmation", "blocked", "failed", "confirmed"}
STEPS = ("screen", "read", "redact", "extract", "resolve")
AUDIO = ("audio/", "video/webm", "video/mp4")
MAX_ATTEMPTS = 3


def job_id_for(key: str) -> str:
    return "j" + hashlib.sha256(key.encode()).hexdigest()[:24]


def kind_of(mime: str | None) -> str:
    if not mime or mime.startswith("text/"):
        return "text"
    if mime == "application/pdf":
        return "pdf"
    if mime.startswith("image/"):
        return "image"
    if mime.startswith(AUDIO):
        return "audio"
    return "unsupported"


class _Job:
    def __init__(self, store: Store, job_id: str) -> None:
        self.store, self.id = store, job_id

    def step(self, name: str, status: str, **detail: Any) -> None:
        doc = self.store.get("jobs", self.id) or {}
        steps = [s for s in doc.get("steps", []) if s["name"] != name]
        steps.append({"name": name, "status": status, "at": now_iso(), **detail})
        steps.sort(key=lambda s: STEPS.index(s["name"]) if s["name"] in STEPS else 99)
        self.store.put("jobs", self.id, {"steps": steps, "status": f"{name}:{status}", "updated_at": now_iso()},
                       merge=True)

    def finish(self, status: str, **fields: Any) -> None:
        self.store.put("jobs", self.id, {"status": status, "updated_at": now_iso(), **fields}, merge=True)


def _retry(fn: Callable[[], Any], what: str) -> Any:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return fn()
        except TransientError as e:
            if attempt == MAX_ATTEMPTS:
                raise
            log.warning("%s transient (%s), retry %d", what, e, attempt)
            time.sleep(0.5 * 2 ** attempt)


def run_job(store: Store, *, job_id: str, teacher_id: str, mime: str | None, language: str,
            source: str, content: bytes | None = None, text: str | None = None,
            district: str | None = None, services: Services | None = None, origin: dict[str, Any] | None = None,
            ) -> dict[str, Any]:
    """Run (or skip, if already done) one intake job. Returns the job document."""
    existing = store.get("jobs", job_id)
    if existing and existing.get("status") in TERMINAL:
        return existing
    attempts = int((existing or {}).get("attempts", 0)) + 1
    store.put("jobs", job_id, {"teacher_id": teacher_id, "source": source, "mime": mime, "language": language,
                               "status": "queued", "attempts": attempts, "created_at": (existing or {}).get(
                                   "created_at", now_iso()), "origin": origin or {}, "steps": []}, merge=True)
    job = _Job(store, job_id)
    svc = services or get_services()
    district = district or settings().district
    kind = kind_of(mime) if content is not None else "text"
    try:
        if kind == "unsupported":
            job.finish("failed", error="unsupported file type")
            return store.get("jobs", job_id)  # type: ignore[return-value]

        # 1. screen what we were given (PDF bytes directly; other media are screened as text after reading)
        job.step("screen", "running")
        if kind == "pdf":
            sc = _retry(lambda: svc.screen_pdf(content), "screen_pdf")  # type: ignore[arg-type]
            if sc.blocked:
                job.step("screen", "blocked", filters=sc.matched)
                job.finish("blocked", reason="upload failed the safety screen")
                return store.get("jobs", job_id)  # type: ignore[return-value]

        # 2. read
        job.step("read", "running", kind=kind)
        if kind == "text":
            raw = text if text is not None else (content or b"").decode("utf-8", errors="replace")
        elif kind == "audio":
            raw = _retry(lambda: svc.stt(content, mime or "", language), "stt")  # type: ignore[arg-type]
        else:
            raw = _retry(lambda: svc.ocr(content, mime or "", language), "ocr")  # type: ignore[arg-type]
        job.step("read", "done", chars=len(raw))
        if not raw.strip():
            job.finish("failed", error="no readable text found")
            return store.get("jobs", job_id)  # type: ignore[return-value]

        sc = _retry(lambda: svc.screen_text(raw), "screen_text")
        if sc.blocked:
            job.step("screen", "blocked", filters=sc.matched)
            job.finish("blocked", reason="text failed the safety screen")
            return store.get("jobs", job_id)  # type: ignore[return-value]
        job.step("screen", "done", filters=sc.matched)

        # 3. redact inside our project (rules + Gemma guard)
        job.step("redact", "running")
        red = redact(raw, language)
        del raw
        job.step("redact", "done", counts=red.counts, guard=red.guard, model=red.model)

        # 4. extract from redacted text only
        job.step("extract", "running")
        extracted = extract_request(red.text, language)
        if red.reason_source == "guard":  # the guard saw the unredacted reason; prefer its category
            extracted["reason_category"] = red.reason_category
        job.step("extract", "done")

        # 5. resolve schools, then a draft request the teacher must confirm
        job.step("resolve", "running")
        resolved = resolve_request(extracted, district)
        job.step("resolve", "done", unresolved=resolved["unresolved_ranks"])
        draft = {
            "teacher_id": teacher_id, "job_id": job_id, "source": source, "status": "awaiting_teacher_confirmation",
            "preferred_schools": resolved["preferred_schools"], "reason": resolved["reason"],
            "evidence_ok": False, "language": resolved["language"] or language,
            "needs_officer_judgement": resolved["needs_officer_judgement"],
            "fields": {"extracted": extracted, "school_choices": resolved["school_choices"],
                       "low_confidence_fields": resolved["low_confidence_fields"],
                       "years_at_station": resolved["years_at_station"]},
            "redacted_text": red.text, "redaction": {"counts": red.counts, "guard": red.guard, "model": red.model},
            "created_at": now_iso(),
        }
        store.put("requests", f"draft-{job_id}", draft)
        job.finish("awaiting_teacher_confirmation", request_id=f"draft-{job_id}",
                   result={k: draft[k] for k in ("preferred_schools", "reason", "language", "needs_officer_judgement")}
                   | {"school_choices": resolved["school_choices"]})
    except Exception as e:  # noqa: BLE001 - recorded without document content
        log.error("job %s failed at %s: %s", job_id, (store.get("jobs", job_id) or {}).get("status"), type(e).__name__)
        store.put("dead_letter", job_id, {"job_id": job_id, "at": now_iso(), "error": type(e).__name__,
                                          "message": str(e)[:300], "origin": origin or {}, "attempts": attempts})
        job.finish("failed", error=type(e).__name__)
    return store.get("jobs", job_id)  # type: ignore[return-value]


def confirm_job(store: Store, job_id: str, teacher_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    """The teacher confirmed (and possibly corrected) the draft: write the real request, keyed by teacher."""
    job = store.get("jobs", job_id)
    if not job or job.get("teacher_id") != teacher_id:
        raise PermissionError("not your job")
    if job.get("status") != "awaiting_teacher_confirmation":
        raise ValueError(f"job is {job.get('status')}, not awaiting confirmation")
    draft = store.get("requests", job["request_id"]) or {}
    prefs = list(dict.fromkeys(fields.get("preferred_schools", draft.get("preferred_schools", []))))[:5]
    if not prefs:
        raise ValueError("at least one preferred school is required")
    reason = fields.get("reason", draft.get("reason", "other"))
    req = {
        "teacher_id": teacher_id, "preferred_schools": prefs, "reason": reason,
        "evidence_ok": bool(fields.get("evidence_ok", False)), "language": draft.get("language", "en"),
        "source": draft.get("source", "text"), "status": "submitted", "job_id": job_id,
        "needs_officer_judgement": bool(fields.get("needs_officer_judgement", draft.get("needs_officer_judgement"))),
        "submitted_at": now_iso(),
    }
    store.put("requests", teacher_id, req)
    store.delete("requests", job["request_id"])
    store.put("jobs", job_id, {"status": "confirmed", "updated_at": now_iso()}, merge=True)
    store.audit(teacher_id, "request.confirm", f"requests/{teacher_id}", {"job_id": job_id, "source": req["source"]})
    return req
