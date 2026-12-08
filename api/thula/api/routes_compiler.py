"""Circular upload, Policy Compiler jobs, page text for clause highlighting, clause and archive search."""

from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from thula.compiler.compile import new_job, run_compile
from thula.config import settings
from thula.retrieval.archive import archive_search
from thula.retrieval.index import search_clauses
from thula.store import get_store, now_iso

router = APIRouter(tags=["compiler"])

MAX_PDF_BYTES = 20 * 1024 * 1024
LANGS = ("en", "si", "ta")


def _principal(request: Request) -> dict[str, Any]:
    """Shared auth (thula.api.deps) when present, else the local demo headers (docs/api.md)."""
    try:
        from thula.api import deps  # type: ignore[attr-defined]

        p = deps.principal_from_request(request)  # orchestrator's shared helper, when it lands
        return {"role": p.role, "uid": getattr(p, "uid", None)}
    except (ImportError, AttributeError):
        if settings().mode == "cloud":
            raise HTTPException(503, "auth not configured")
        return {"role": request.headers.get("X-Demo-Role", "public"), "uid": request.headers.get("X-Demo-User")}


def _require(request: Request, *roles: str) -> dict[str, Any]:
    p = _principal(request)
    if p["role"] not in roles + ("admin",):
        raise HTTPException(403, f"role '{p['role']}' may not do this")
    return p


# --------------------------------------------------------------------------- circulars


@router.post("/circulars", status_code=201)
async def upload_circular(request: Request, file: UploadFile = File(...), document: str = Form(...),
                          circular_no: str = Form(...), language: str = Form(...)) -> dict[str, Any]:
    p = _require(request, "board")
    if language not in LANGS:
        raise HTTPException(422, f"language must be one of {LANGS}")
    data = await file.read()
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF larger than 20 MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(415, "not a PDF")
    cid = "circ-" + uuid.uuid4().hex[:12]
    s = settings()
    rec: dict[str, Any] = {"document": document.strip(), "circular_no": circular_no.strip(), "language": language,
                           "filename": file.filename, "bytes": len(data), "uploaded_by": p.get("uid") or p["role"],
                           "created_at": now_iso(),
                           "rule_prefix": re.sub(r"[^A-Za-z0-9]", "", f"C{circular_no}")}
    if s.mode == "cloud" and s.circulars_bucket:
        from google.cloud import storage

        blob = storage.Client(project=s.project).bucket(s.circulars_bucket).blob(f"circulars/{cid}.pdf")
        blob.upload_from_string(data, content_type="application/pdf")
        rec["gcs_uri"] = f"gs://{s.circulars_bucket}/circulars/{cid}.pdf"
    else:
        path = s.local_data_dir / "uploads" / f"{cid}.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        rec["local_path"] = str(path)
    store = get_store()
    store.put("circulars", cid, rec)
    store.audit(rec["uploaded_by"], "upload_circular", cid, {"circular_no": rec["circular_no"], "language": language})
    return {"circular_id": cid, **rec}


@router.get("/circulars/{circular_id}")
def get_circular(circular_id: str) -> dict[str, Any]:
    c = get_store().get("circulars", circular_id)
    if c is None:
        raise HTTPException(404, "unknown circular")
    return {k: v for k, v in c.items() if k != "local_path"}


@router.get("/circulars/{circular_id}/pages/{n}")
def get_page(circular_id: str, n: int) -> dict[str, Any]:
    pg = get_store().get("circular_pages", f"{circular_id}:{n}")
    if pg is None:
        raise HTTPException(404, "page not available (circular not compiled yet?)")
    return pg


# --------------------------------------------------------------------------- compiler


class CompileRequest(BaseModel):
    circular_id: str
    rulebook_id: str = Field(min_length=1, max_length=80)
    engine: str | None = Field(default=None, pattern="^(documentai|gemini|fixture)$")


@router.post("/compiler/run", status_code=202)
def compile_run(body: CompileRequest, request: Request, tasks: BackgroundTasks) -> dict[str, Any]:
    p = _require(request, "board")
    store = get_store()
    if store.get("circulars", body.circular_id) is None:
        raise HTTPException(404, "unknown circular")
    job_id = new_job(store, body.circular_id, body.rulebook_id, p.get("uid") or p["role"])
    tasks.add_task(_run_safely, job_id, body.engine)
    return {"job_id": job_id, "status": "queued"}


def _run_safely(job_id: str, engine: str | None) -> None:
    try:
        run_compile(job_id, engine=engine)
    except Exception:  # noqa: BLE001 - error is recorded on the job document
        pass


@router.get("/compiler/jobs/{job_id}")
def compile_job(job_id: str) -> dict[str, Any]:
    j = get_store().get("jobs", job_id)
    if j is None:
        raise HTTPException(404, "unknown job")
    return j


# --------------------------------------------------------------------------- search


@router.get("/search/clauses")
def clauses_search(q: str = Query(min_length=2, max_length=500), language: str | None = None,
                   circular_id: str | None = None, k: int = Query(5, ge=1, le=20)) -> dict[str, Any]:
    return {"query": q, "results": search_clauses(q, language=language, circular_id=circular_id, k=k)}


@router.get("/search/archive")
def archive(q: str = Query(min_length=2, max_length=500), language: str | None = None,
            k: int = Query(5, ge=1, le=10)) -> dict[str, Any]:
    return archive_search(q, language=language, k=k)
