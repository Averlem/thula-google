"""thula-pipeline: Cloud Run service behind an Eventarc trigger on the uploads bucket.

Each finalized object under uploads/{teacher_id}/{job_id}/{filename} runs the intake pipeline once
(thula.intake.jobs.run_job). Responses:
- 200 for processed, skipped (already done) and poison events, so Eventarc does not redeliver them forever;
- 500 only for transient failures before the job started, so Eventarc retries.
Poison events go to the `dead_letter` collection.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, Response

from thula.intake.events import BadEvent, parse_event
from thula.intake.jobs import TERMINAL, job_id_for, run_job
from thula.store import get_store, now_iso

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("thula.pipeline")
app = FastAPI(title="thula-pipeline")


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.post("/")
async def on_event(request: Request) -> Response:
    body = await request.body()
    store = get_store()
    try:
        ev = parse_event(request.headers, body)
    except BadEvent as e:
        store.add("dead_letter", {"at": now_iso(), "error": "BadEvent", "message": str(e),
                                  "ce_id": request.headers.get("ce-id", "")})
        log.warning("poison event: %s", e)
        return Response(status_code=200)

    ids = ev.upload_ids()
    if ids is None:
        log.info("ignoring object outside uploads/: %s", ev.name)
        return Response(status_code=200)
    teacher_id, job_id = ids
    existing = store.get("jobs", job_id) or {}
    if existing.get("status") in TERMINAL and existing.get("origin", {}).get("generation") == ev.generation:
        return Response(status_code=200)  # duplicate delivery

    try:
        from google.cloud import storage

        blob = storage.Client().bucket(ev.bucket).get_blob(ev.name)
        if blob is None:
            return Response(status_code=200)  # deleted before we got to it
        data = blob.download_as_bytes()
    except Exception as e:  # noqa: BLE001
        log.warning("download failed for job %s: %s", job_id, type(e).__name__)
        return Response(status_code=500)  # Eventarc retries

    meta = ev.metadata | (blob.metadata or {})
    run_job(store, job_id=job_id or job_id_for(ev.key), teacher_id=teacher_id,
            mime=ev.content_type or blob.content_type, language=meta.get("language", "en"),
            source="voice" if (ev.content_type or "").startswith("audio/") else "scan", content=data,
            origin={"bucket": ev.bucket, "name": ev.name, "generation": ev.generation, "event_id": ev.id})
    return Response(status_code=200)
