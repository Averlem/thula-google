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

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from thula.config import settings
from thula.intake.jobs import confirm_job, job_id_for, kind_of, run_job
from thula.store import get_store

router = APIRouter(prefix="/intake", tags=["intake"])

MAX_UPLOAD = 10 * 1024 * 1024


class Caller(BaseModel):
    role: str
    teacher_id: str | None = None


def caller(x_demo_role: str | None = Header(default=None), x_demo_teacher: str | None = Header(default=None)) -> Caller:
    """Local role helper; the orchestrator replaces this with the shared Firebase-token dependency."""
    return Caller(role=(x_demo_role or "public"), teacher_id=x_demo_teacher)


def _can_act_for(c: Caller, teacher_id: str) -> None:
    if c.role == "teacher" and c.teacher_id == teacher_id:
        return
    if c.role in ("principal", "admin"):  # principals may file on a teacher's behalf (project doc §10)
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


@router.post("/text")
def intake_text(body: TextIn, c: Caller = Depends(caller)) -> dict[str, Any]:
    _can_act_for(c, body.teacher_id)
    jid = "j" + uuid.uuid4().hex[:24]
    return run_job(get_store(), job_id=jid, teacher_id=body.teacher_id, mime="text/plain", language=body.language,
                   source=body.source, text=body.text)


@router.post("/upload")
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
        return confirm_job(store, job_id, job["teacher_id"], body.model_dump(exclude_none=True))
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
