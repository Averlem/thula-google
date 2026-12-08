"""Letters: generate, read, read aloud, release (docs/api.md).

Access: board/admin read every letter; a teacher (or recruit) reads only their own, and only once released.
The role helper below reads the local demo headers; the orchestrator swaps in the shared Firebase deps.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field

from thula.letters import service

router = APIRouter(prefix="/letters", tags=["letters"])

STAFF = {"board", "admin"}


@dataclass
class Caller:
    role: str
    person_id: str | None


def caller(x_demo_role: str | None = Header(default=None), x_demo_teacher: str | None = Header(default=None)) -> Caller:
    return Caller((x_demo_role or "public").lower(), x_demo_teacher)


def _require_staff(c: Caller) -> None:
    if c.role not in STAFF:
        raise HTTPException(403, "Transfer Board role required")


class GenerateBody(BaseModel):
    plan_id: str
    person_ids: list[str] | None = None
    languages: list[str] | None = Field(default=None, description="subset of en, si, ta")
    rephrase: bool = False


class ReleaseBody(BaseModel):
    plan_id: str


def _view(doc: dict, c: Caller) -> dict:
    keys = ["id", "plan_id", "person_id", "language", "status", "segments", "text", "language_review",
            "phrasing", "created_at", "released_at"]
    v = {k: doc.get(k) for k in keys}
    if c.role in STAFF:
        v["audit"] = doc.get("audit")
    return v


def _readable(plan_id: str | None, person_id: str, lang: str, c: Caller) -> dict:
    is_staff = c.role in STAFF
    if not is_staff:
        if c.role not in ("teacher", "recruit") or c.person_id != person_id:
            raise HTTPException(403, "you can only read your own letter")
    if plan_id:
        doc = service.get_letter(plan_id, person_id, lang)
    else:
        doc = service.latest_plan_with_letter(person_id, lang, released_only=not is_staff)
    if doc is None or (not is_staff and doc.get("status") != "released"):
        raise HTTPException(404, "no released letter yet")
    return doc


@router.post("/generate")
def generate_letters(body: GenerateBody, c: Caller = Depends(caller)) -> dict:
    _require_staff(c)
    try:
        docs = service.generate(body.plan_id, body.person_ids, body.languages, rephrase=body.rephrase)
    except service.LetterError as e:
        raise HTTPException(400, str(e)) from e
    ready = sum(1 for d in docs if d["status"] == "ready")
    return {"plan_id": body.plan_id, "letters": len(docs), "ready": ready, "audit_failed": len(docs) - ready,
            "failed": [{"id": d["id"], "failures": d["audit"]["failures"]} for d in docs if d["status"] != "ready"]}


@router.post("/release")
def release_letters(body: ReleaseBody, c: Caller = Depends(caller)) -> dict:
    _require_staff(c)
    try:
        return service.release(body.plan_id, actor=f"{c.role}:{c.person_id or 'demo'}")
    except service.NotReleasable as e:
        raise HTTPException(409, str(e)) from e


@router.get("/{person_id}")
def read_letter(person_id: str, plan_id: str | None = Query(default=None), lang: str = Query(default="en"),
                c: Caller = Depends(caller)) -> dict:
    return _view(_readable(plan_id, person_id, lang, c), c)


@router.get("/{person_id}/audio")
def read_aloud(person_id: str, plan_id: str | None = Query(default=None), lang: str = Query(default="en"),
               c: Caller = Depends(caller)) -> Response:
    doc = _readable(plan_id, person_id, lang, c)
    try:
        data, mime = service.audio(doc)
    except service.ReadAloudUnavailable as e:
        raise HTTPException(503, f"{e}; please read the letter on screen") from e
    return Response(content=data, media_type=mime)
