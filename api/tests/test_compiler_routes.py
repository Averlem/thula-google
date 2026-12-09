"""HTTP flow: upload -> compile job -> page text -> search, with role checks."""

import pytest
from fastapi.testclient import TestClient

from thula.config import REPO, settings
from thula.store import MemoryStore, set_store

BOARD = {"X-Demo-Role": "board", "X-Demo-User": "board-officer-01"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("THULA_MODE", "local")
    monkeypatch.setenv("THULA_LOCAL_DATA", str(tmp_path))
    settings.cache_clear()
    set_store(MemoryStore())
    from thula.api.app import app

    yield TestClient(app)
    settings.cache_clear()


def _upload(client, headers=BOARD, data=None):
    pdf = (REPO / "data/raw/circulars/NTTP-20-2007-en.pdf").read_bytes() if data is None else data
    return client.post("/circulars", headers=headers, files={"file": ("nttp.pdf", pdf, "application/pdf")},
                       data={"document": "National Teacher Transfer Policy (2007)", "circular_no": "20/2007",
                             "language": "en"})


def test_full_flow(client):
    r = _upload(client)
    assert r.status_code == 201, r.text
    cid = r.json()["circular_id"]
    r = client.post("/compiler/run", headers=BOARD, json={"circular_id": cid, "rulebook_id": "nttp-2007"})
    assert r.status_code == 202
    jid = r.json()["job_id"]
    assert client.get(f"/compiler/jobs/{jid}").status_code == 403  # board only (jobs also hold intake documents)
    assert client.get(f"/compiler/jobs/{jid}", headers={"X-Demo-Role": "teacher"}).status_code == 403
    job = client.get(f"/compiler/jobs/{jid}", headers=BOARD).json()
    assert job["status"] == "done" and job["counts"]["accepted"] == 14
    page = client.get(f"/circulars/{cid}/pages/5").json()
    assert any("further excess" in ln["text"] for ln in page["lines"])
    assert "local_path" not in client.get(f"/circulars/{cid}").json()
    hits = client.get("/search/clauses", params={"q": "minimum years in a difficult school", "k": 3}).json()["results"]
    assert hits[0]["clause"] == "3.2" and "embedding" not in hits[0]
    arch = client.get("/search/archive", params={"q": "Who is on the appeal board?"}).json()
    assert arch["engine"] == "local_clause_index" and arch["citations"][0]["clause"] == "2.5"


def test_roles_and_validation(client):
    assert _upload(client, headers={"X-Demo-Role": "teacher"}).status_code == 403
    assert _upload(client, data=b"hello").status_code == 415
    assert client.post("/compiler/run", headers={"X-Demo-Role": "ministry"},
                       json={"circular_id": "x", "rulebook_id": "r"}).status_code == 403
    assert client.post("/compiler/run", headers=BOARD, json={"circular_id": "missing", "rulebook_id": "r"}).status_code == 404
    assert client.get("/circulars/missing/pages/1").status_code == 404
