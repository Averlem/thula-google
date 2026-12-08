"""Letters service + routes: generate, audit gating, release only after Board approval, access control, audio."""

import os

os.environ.setdefault("THULA_MODE", "local")

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from thula.api import routes_letters  # noqa: E402
from thula.letters import service  # noqa: E402
from thula.letters.fixtures import fixtures  # noqa: E402
from thula.store import MemoryStore, set_store  # noqa: E402

BOARD = {"X-Demo-Role": "board"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    store = MemoryStore()
    set_store(store)
    fx = {f["person_id"]: f for f in fixtures().values()}
    monkeypatch.setattr(service, "_default_facts", lambda plan_id, pid: dict(fx[pid], plan_id=plan_id))
    monkeypatch.setattr(service, "_AUDIO_DIR_OVERRIDE", tmp_path / "audio")
    for pid in fx:
        store.put("plan_items", f"p1:{pid}", {"plan_id": "p1", "person_id": pid})
    store.put("plans", "p1", {"status": "draft"})
    app = FastAPI()
    app.include_router(routes_letters.router)
    return TestClient(app), store


def test_generate_requires_board(client):
    c, _ = client
    assert c.post("/letters/generate", json={"plan_id": "p1"}).status_code == 403
    assert c.post("/letters/generate", json={"plan_id": "p1"}, headers={"X-Demo-Role": "teacher"}).status_code == 403


def test_generate_all_and_release_after_approval(client):
    c, store = client
    r = c.post("/letters/generate", json={"plan_id": "p1"}, headers=BOARD).json()
    assert r["letters"] == 8 + 6  # preferred language + English for 8 people; 2 are English-only
    assert r["audit_failed"] == 0 and r["ready"] == r["letters"]

    # A teacher cannot read before release.
    h = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "T-KAVITHA"}
    assert c.get("/letters/T-KAVITHA", params={"plan_id": "p1", "lang": "ta"}, headers=h).status_code == 404

    # Release is refused until the Board approves the plan.
    assert c.post("/letters/release", json={"plan_id": "p1"}, headers=BOARD).status_code == 409
    store.put("plans", "p1", {"status": "approved"})
    rel = c.post("/letters/release", json={"plan_id": "p1"}, headers=BOARD).json()
    assert rel["released"] == 14 and rel["blocked_by_audit"] == 0
    assert any(a["action"] == "letters.release" for a in store.query("audit_log"))

    got = c.get("/letters/T-KAVITHA", params={"plan_id": "p1", "lang": "ta"}, headers=h)
    assert got.status_code == 200
    body = got.json()
    assert body["status"] == "released" and "WATAWALA" not in body["segments"][0]["text"]
    assert "NEWTON TAMIL V." in body["text"] and "audit" not in body
    # latest released letter without plan_id
    assert c.get("/letters/T-KAVITHA", params={"lang": "ta"}, headers=h).status_code == 200
    # someone else's letter
    other = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "T-NIMAL"}
    assert c.get("/letters/T-KAVITHA", params={"plan_id": "p1", "lang": "ta"}, headers=other).status_code == 403
    # board sees audit details
    assert "audit" in c.get("/letters/T-KAVITHA", params={"plan_id": "p1", "lang": "ta"}, headers=BOARD).json()


def test_audit_failure_blocks_release(client, monkeypatch):
    c, store = client
    from thula.letters import audit as audit_mod

    real = service.audit_letter
    monkeypatch.setattr(service, "audit_letter",
                        lambda letter, facts: real(letter, facts) | {"pass": False, "failures": [{"check": "forced"}]})
    r = c.post("/letters/generate", json={"plan_id": "p1", "person_ids": ["T-NIMAL"], "languages": ["si"]}, headers=BOARD).json()
    assert r["audit_failed"] == 1
    store.put("plans", "p1", {"status": "approved"})
    assert c.post("/letters/release", json={"plan_id": "p1"}, headers=BOARD).json()["blocked_by_audit"] == 1
    h = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "T-NIMAL"}
    assert c.get("/letters/T-NIMAL", params={"plan_id": "p1", "lang": "si"}, headers=h).status_code == 404
    assert audit_mod  # module import sanity


def test_audio_cached_and_fallback(client, monkeypatch):
    c, store = client
    c.post("/letters/generate", json={"plan_id": "p1", "person_ids": ["T-PRIYA"], "languages": ["en"]}, headers=BOARD)
    a1 = c.get("/letters/T-PRIYA/audio", params={"plan_id": "p1", "lang": "en"}, headers=BOARD)
    assert a1.status_code == 200 and a1.headers["content-type"] == "audio/wav" and a1.content[:4] == b"RIFF"

    from thula.ai import get_ai

    def boom(text, lang):
        raise RuntimeError("si-LK preview voice unavailable")

    monkeypatch.setattr(get_ai(), "tts", boom)
    assert c.get("/letters/T-PRIYA/audio", params={"plan_id": "p1", "lang": "en"}, headers=BOARD).status_code == 200  # cache hit
    c.post("/letters/generate", json={"plan_id": "p1", "person_ids": ["T-NIMAL"], "languages": ["si"]}, headers=BOARD)
    r = c.get("/letters/T-NIMAL/audio", params={"plan_id": "p1", "lang": "si"}, headers=BOARD)
    assert r.status_code == 503 and "read the letter on screen" in r.json()["detail"]


def test_generate_unknown_plan(client):
    c, _ = client
    assert c.post("/letters/generate", json={"plan_id": "nope"}, headers=BOARD).status_code == 400
