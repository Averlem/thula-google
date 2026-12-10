"""Intake routes (docs/api.md, owner: pipeline worker).

POST /intake/text                  teacher typed or dictated text -> pipeline (sync, no OCR)
POST /intake/upload                photo / PDF / voice note. Local: runs inline. Cloud: stored in the uploads
                                   bucket at uploads/{teacher_id}/{job_id}/{filename}; Eventarc starts the pipeline.
GET  /intake/jobs/{job_id}         live status (the PWA also listens to Firestore jobs/{job_id})
POST /intake/jobs/{job_id}/confirm teacher confirms the fields -> requests/{teacher_id}
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from thula.api.deps import Principal, principal
from thula.api.ratelimit import rate_limit
from thula.config import settings
from thula.intake.jobs import confirm_job, job_id_for, kind_of, run_job
from thula.store import get_store

router = APIRouter(prefix="/intake", tags=["intake"])

MAX_UPLOAD = 10 * 1024 * 1024


Caller = Principal  # shared auth (thula.api.deps): Firebase token, agents service, or local demo headers
caller = principal


def _can_act_for(c: Principal, teacher_id: str) -> None:
    if c.role in ("admin", "service", "board"):
        return
    if c.role == "teacher" and c.teacher_id == teacher_id:
        return
    if c.role == "principal":  # principals may file on a teacher's behalf (project doc §10), own school only
        from thula.service import data as data_svc

        t = data_svc.load_instance(get_store()).teacher_by_id.get(teacher_id)
        if t and c.school_id and t.post_id.startswith(f"{c.school_id}|"):
            return
    raise HTTPException(403, "you can only submit your own request")


class TextIn(BaseModel):
    teacher_id: str
    text: str = Field(min_length=3, max_length=8000)
    language: str = Field(default="en", pattern="^(si|ta|en)$")
    source: str = Field(default="chat", pattern="^(chat|voice|text|form)$")


class ConfirmIn(BaseModel):
    preferred_schools: list[str] = Field(min_length=1, max_length=5)
    reason: str = Field(pattern="^(medical|spouse|hardship_service|children_schooling|other)$")
    evidence_ok: bool = False
    needs_officer_judgement: bool | None = None


@router.post("/text", dependencies=[Depends(rate_limit("intake"))])
def intake_text(body: TextIn, c: Caller = Depends(caller)) -> dict[str, Any]:
    _can_act_for(c, body.teacher_id)
    jid = "j" + uuid.uuid4().hex[:24]
    return run_job(get_store(), job_id=jid, teacher_id=body.teacher_id, mime="text/plain", language=body.language,
                   source=body.source, text=body.text)


@router.post("/upload", dependencies=[Depends(rate_limit("intake"))])
async def intake_upload(teacher_id: str = Form(...), language: str = Form("en"), file: UploadFile = File(...),
                        c: Caller = Depends(caller)) -> dict[str, Any]:
    _can_act_for(c, teacher_id)
    if language not in ("si", "ta", "en"):
        raise HTTPException(422, "language must be si, ta or en")
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (10 MB max)")
    mime = file.content_type or "application/octet-stream"
    if kind_of(mime) == "unsupported":
        raise HTTPException(415, f"unsupported type {mime}")
    source = "voice" if kind_of(mime) == "audio" else "scan"
    s = settings()
    if s.mode == "cloud" and s.uploads_bucket:
        from google.cloud import storage

        jid = "j" + uuid.uuid4().hex[:24]
        safe = "".join(ch for ch in (file.filename or "upload") if ch.isalnum() or ch in "._-")[:80] or "upload"
        blob = storage.Client(project=s.project).bucket(s.uploads_bucket).blob(f"uploads/{teacher_id}/{jid}/{safe}")
        blob.metadata = {"teacher_id": teacher_id, "language": language, "job_id": jid}
        blob.upload_from_string(data, content_type=mime)
        get_store().put("jobs", jid, {"teacher_id": teacher_id, "status": "queued", "source": source,
                                      "mime": mime, "language": language, "steps": []})
        return {"id": jid, "status": "queued"}
    jid = job_id_for(f"local/{teacher_id}/{uuid.uuid4().hex}")
    return run_job(get_store(), job_id=jid, teacher_id=teacher_id, mime=mime, language=language, source=source,
                   content=data)


@router.get("/jobs/{job_id}")
def intake_job(job_id: str, c: Caller = Depends(caller)) -> dict[str, Any]:
    job = get_store().get("jobs", job_id)
    if not job:
        raise HTTPException(404, "no such job")
    _can_act_for(c, job.get("teacher_id", ""))
    return job


@router.post("/jobs/{job_id}/confirm")
def intake_confirm(job_id: str, body: ConfirmIn, c: Caller = Depends(caller)) -> dict[str, Any]:
    store = get_store()
    job = store.get("jobs", job_id)
    if not job:
        raise HTTPException(404, "no such job")
    _can_act_for(c, job.get("teacher_id", ""))
    try:
        out = confirm_job(store, job_id, job["teacher_id"], body.model_dump(exclude_none=True))
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    # A new request changes the planner's input: without this, a cached instance plans without it (as for
    # POST /requests and principal confirmations in routes_core.py).
    from thula.service import data as data_svc

    data_svc.bump_version(store)
    return out


# ------------------------------------------------------------------ single steps (used by the ADK intake agent)


class UriIn(BaseModel):
    uri: str
    language: str = Field(default="en", pattern="^(si|ta|en)$")


def _read_upload(uri: str, c: Principal) -> tuple[bytes, str]:
    """Only objects in our own uploads bucket, under uploads/{teacher_id}/..., readable by that teacher or staff."""
    s = settings()
    prefix = f"gs://{s.uploads_bucket}/uploads/"
    if not s.uploads_bucket or not uri.startswith(prefix):
        raise HTTPException(422, "uri must be an object in the uploads bucket (upload it with /intake/upload first)")
    path = uri[len(f"gs://{s.uploads_bucket}/"):]
    _can_act_for(c, path.split("/")[1])
    from google.cloud import storage

    blob = storage.Client(project=s.project).bucket(s.uploads_bucket).get_blob(path)
    if blob is None:
        raise HTTPException(404, "no such upload")
    if (blob.size or 0) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (10 MB max)")
    return blob.download_as_bytes(), blob.content_type or "application/octet-stream"


@router.post("/ocr", dependencies=[Depends(rate_limit("intake"))])
def intake_ocr(body: UriIn, c: Principal = Depends(caller)) -> dict[str, Any]:
    from thula.intake.redact import redact
    from thula.intake.services import get_services

    data, mime = _read_upload(body.uri, c)
    r = redact(get_services().ocr(data, mime, body.language), body.language)
    return {"text": r.text, "pii_found": r.counts}  # redacted: raw OCR text never leaves the service


@router.post("/stt", dependencies=[Depends(rate_limit("intake"))])
def intake_stt(body: UriIn, c: Principal = Depends(caller)) -> dict[str, Any]:
    from thula.intake.redact import redact
    from thula.intake.services import get_services

    data, mime = _read_upload(body.uri, c)
    r = redact(get_services().stt(data, mime, body.language), body.language)
    return {"text": r.text, "pii_found": r.counts}


class GuardIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    language: str = Field(default="en", pattern="^(si|ta|en)$")


@router.post("/guard")
def intake_guard(body: GuardIn, c: Principal = Depends(caller)) -> dict[str, Any]:
    if c.role == "public":
        raise HTTPException(403, "sign in first")
    from thula.intake.redact import redact

    r = redact(body.text, body.language)
    return {"redacted_text": r.text, "reason_category": r.reason_category, "pii_found": r.counts, "guard": r.guard}
