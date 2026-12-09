"""Circular upload, Policy Compiler jobs, page text for clause highlighting, clause and archive search."""

from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from thula.api.ratelimit import rate_limit
from thula.compiler.compile import new_job, run_compile
from thula.config import settings
from thula.retrieval.archive import archive_search
from thula.retrieval.index import search_clauses
from thula.store import get_store, now_iso

router = APIRouter(tags=["compiler"])

MAX_PDF_BYTES = 20 * 1024 * 1024
LANGS = ("en", "si", "ta")


def _principal(request: Request) -> dict[str, Any]:
    """Shared auth (thula.api.deps): Firebase token, our service accounts, or local demo headers."""
    from thula.api import deps

    p = deps.principal_from_request(request)
    return {"role": p.role, "uid": p.uid, "actor": p.actor}


def _require(request: Request, *roles: str) -> dict[str, Any]:
    p = _principal(request)
    if p["role"] not in roles + ("admin", "service"):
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


@router.post("/compiler/run", status_code=202, dependencies=[Depends(rate_limit("ai"))])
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
def compile_job(job_id: str, request: Request) -> dict[str, Any]:
    _require(request, "board")
    j = get_store().get("jobs", job_id)
    # `jobs` also holds teachers' intake jobs: only compile jobs are served here (intake has its own scoped route).
    if j is None or j.get("type") != "compile":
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


# --------------------------------------------------------------------------- checks used by the agents


class ValidateIn(BaseModel):
    rule: dict[str, Any]


@router.post("/compiler/validate")
def validate(request: Request, body: ValidateIn) -> dict[str, Any]:
    _require(request, "board", "ministry")
    from thula.rules.rulebook import validate_rule

    storage_only = {"id", "rulebook_id", "origin", "circular_id", "created_at", "created_by", "updated_at"}
    errors = validate_rule({k: v for k, v in body.rule.items() if k not in storage_only})
    return {"valid": not errors, "errors": errors}


class QuoteCheckIn(BaseModel):
    rulebook_id: str
    rule_id: str


def _page_text(language: str, page: int) -> tuple[str | None, str]:
    """Text of one page of the circular transcription/OCR kept in the repo (data/circulars/*.pages.json)."""
    import json

    from thula.config import REPO

    for f in sorted((REPO / "data" / "circulars").glob(f"*-{language}.pages.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        for pg in doc.get("pages", []):
            if pg.get("page") == page:
                return " ".join(ln["text"] for ln in pg.get("lines", [])), f.name
    return None, ""


@router.post("/compiler/quote-check")
def quote_check(request: Request, body: QuoteCheckIn) -> dict[str, Any]:
    _require(request, "board", "ministry")
    from thula.compiler.compile import verify_quote
    from thula.service import rulebooks as rb_svc

    rule = next((r for r in rb_svc.latest(get_store(), body.rulebook_id) if r["rule_id"] == body.rule_id), None)
    if rule is None:
        raise HTTPException(404, "rule not found")
    src = rule.get("source", {})
    text, origin = _page_text(src.get("language", "en"), int(src.get("page", 0)))
    if text is None:
        return {"rule_id": body.rule_id, "checked": False, "reason": "no page text for this source page"}
    ok, score = verify_quote(src.get("quote", ""), text)
    return {"rule_id": body.rule_id, "checked": True, "verified": ok, "score": score, "page": src.get("page"),
            "quote": src.get("quote"), "against": origin}
