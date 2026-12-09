"""Seams between workers: /api prefix, forwarded identity from the agents service, agent tool endpoints,
fairness and Ask Thula on a real plan."""

import pytest
from fastapi.testclient import TestClient

from thula.api import deps
from thula.api.app import app
from thula.service import data as data_svc
from thula.store import MemoryStore, set_store
from test_core_api import BOARD, TINY


@pytest.fixture()
def client():
    st = MemoryStore()
    set_store(st)
    data_svc.seed_demo(st, data=TINY)
    return TestClient(app)


def test_api_prefix_serves_same_routes(client):
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/api/district").json() == client.get("/district").json()
    assert client.post("/api/plans", json={}).status_code == 403


def test_forwarded_identity_only_from_agents_service(client, monkeypatch):
    def fake(token, host=None):
        return {"agents": deps.Principal("service", "thula-agents@p.iam.gserviceaccount.com"),
                "pipeline": deps.Principal("service", "thula-pipeline@p.iam.gserviceaccount.com")}[token]

    monkeypatch.setattr(deps, "_verify_bearer", fake)
    as_teacher = {"X-Thula-Role": "teacher", "X-Thula-Teacher": "kavitha"}
    r = client.get("/teachers/suresh", headers={"Authorization": "Bearer agents", **as_teacher})
    assert r.status_code == 403  # the agent acts with the end user's rights, not its own
    assert client.get("/teachers/kavitha", headers={"Authorization": "Bearer agents", **as_teacher}).status_code == 200
    escalate = {"Authorization": "Bearer agents", "X-Thula-Role": "admin"}
    assert client.post("/admin/reset-demo", headers=escalate).status_code == 400
    # any other service account ignores the headers and keeps its own (service) role
    r = client.get("/teachers/suresh", headers={"Authorization": "Bearer pipeline", **as_teacher})
    assert r.status_code == 200


def test_firebase_token_in_x_firebase_auth(client, monkeypatch):
    """Behind IAP the browser sends its Firebase ID token in X-Firebase-Auth (Authorization belongs to IAP)."""
    seen = []

    def fake(token, host=None):
        seen.append(token)
        return deps.Principal("teacher", "uid-k", "kavitha", None)

    monkeypatch.setattr(deps, "_verify_bearer", fake)
    assert client.get("/teachers/kavitha", headers={"X-Firebase-Auth": "Bearer fb-token"}).status_code == 200
    assert client.get("/teachers/suresh", headers={"X-Firebase-Auth": "Bearer fb-token"}).status_code == 403
    assert seen == ["fb-token", "fb-token"]
    # Authorization may carry the IAM/IAP layer's token at the same time: the Firebase header wins
    r = client.get("/teachers/kavitha", headers={"Authorization": "Bearer google-iam", "X-Firebase-Auth": "Bearer fb-token"})
    assert r.status_code == 200 and seen[-1] == "fb-token"


def test_agent_tool_endpoints(client):
    rb = client.get("/rulebooks/nttp-2007", headers=BOARD).json()
    rule = next(r for r in rb["rules"] if r["rule_id"] == "NTTP2007-3.2-min-service-difficult")
    v = client.post("/compiler/validate", json={"rule": {"rule_id": "x"}}, headers=BOARD).json()
    assert v["valid"] is False and v["errors"]
    clean = dict(rule)  # stored form: storage-only fields (id, rulebook_id, origin, circular_id) are ignored
    assert client.post("/compiler/validate", json={"rule": clean}, headers=BOARD).json() == {"valid": True, "errors": []}
    q = client.post("/compiler/quote-check", json={"rulebook_id": "nttp-2007", "rule_id": rule["rule_id"]},
                    headers=BOARD).json()
    assert q["checked"] and q["verified"], q
    assert client.post("/compiler/validate", json={"rule": clean}).status_code == 403
    assert not client.post("/compiler/validate", json={"rule": clean | {"bogus": 1}}, headers=BOARD).json()["valid"]

    g = client.post("/intake/guard", json={"text": "My NIC is 199012345678, call 0771234567", "language": "en"},
                    headers={"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}).json()
    assert "199012345678" not in g["redacted_text"] and g["pii_found"]["NIC"] == 1
    assert client.post("/intake/ocr", json={"uri": "gs://elsewhere/x"}, headers=BOARD).status_code == 422

    t = client.get("/letters/glossary", params={"term": "Transfer Board", "lang": "si"}).json()
    assert t["found"] and t["si"] and t["review"] == "needs_native_review"
    bt = client.post("/letters/back-translate", json={"text": "abc", "language": "ta"}, headers=BOARD)
    assert bt.status_code == 200 and "abc" in bt.json()["english"]
    assert client.post("/letters/back-translate", json={"text": "abc", "language": "ta"}).status_code == 403


def test_fairness_and_ask_on_a_real_plan(client):
    pid = client.post("/plans", json={}, headers=BOARD).json()["plan_id"]
    f = client.get(f"/fairness/{pid}", headers=BOARD)
    assert f.status_code == 200, f.text
    assert f.json()["plan_id"] == pid
    a = client.post("/ask", json={"question": "Which Tamil-medium A/L Science posts are still empty in this zone?",
                                  "plan_id": pid}, headers=BOARD)
    assert a.status_code == 200, a.text


def test_letters_end_to_end_on_a_real_plan(client):
    pid = client.post("/plans", json={}, headers=BOARD).json()["plan_id"]
    r = client.post("/letters/generate", json={"plan_id": pid, "languages": ["en", "si", "ta"]}, headers=BOARD)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["letters"] == 4 * 3 and body["audit_failed"] == 0, body["failed"]  # 3 teachers + 1 recruit
    kav = client.get(f"/letters/kavitha?lang=en&plan_id={pid}", headers=BOARD).json()
    text = str(kav)
    assert "School B" in text and "15" in text  # new school, appeal window from NTTP 4.1
    t = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}
    assert client.get("/letters/kavitha?lang=en", headers=t).status_code in (403, 404)  # not released yet
    client.post(f"/plans/{pid}/approve", json={"note": "ok"}, headers=BOARD)
    assert client.post("/letters/release", json={"plan_id": pid}, headers=BOARD).status_code == 200
    assert client.get("/letters/kavitha?lang=en", headers=t).status_code == 200
    assert client.get("/letters/suresh?lang=en", headers=t).status_code == 403


def test_assistant_offline_mode_cites_and_never_calls_a_model(client):
    t = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}
    r = client.post("/assistant/sahaya/query", json={"message": "minimum years of service in a difficult school"},
                    headers=t)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["offline"] and body["answer"].startswith("Offline demo mode") and body["session_id"]
    assert body["citations"][0]["clause"] == "3.2" and body["citations"][0]["page"] == 4
    m = {"X-Demo-Role": "ministry"}
    assert client.post("/assistant/sandbox/query", json={"message": "30 km"}, headers=m).json()["offline"]
    assert client.post("/assistant/sandbox/query", json={"message": "x"}, headers=t).status_code == 403
    assert client.post("/assistant/sahaya/query", json={"message": "x"}).status_code == 401


def test_assistant_reply_shaping():
    from thula.api.routes_ask import _shape

    out = _shape({"reply": "3 years.", "tool_calls": [{"tool": "intake"}], "tool_results": [
        {"tool": "archive_search", "response": {"citations": [{"clause": "3.2", "page": 2}]}},
        {"tool": "edit_scenario", "response": {"plan_id": "P1", "comparison": []}}]})
    assert out["answer"] == "3 years." and out["citations"] == [{"clause": "3.2", "page": 2}]
    assert out["scenario"]["plan_id"] == "P1" and out["handoff"] is True


def test_service_token_audience_must_be_this_service(monkeypatch):
    from google.oauth2 import id_token

    seen = {}

    def fake_verify(token, req, audience=None):
        seen["aud"] = audience
        return {"email": "thula-agents@demo.iam.gserviceaccount.com", "email_verified": True}

    monkeypatch.setattr(id_token, "verify_firebase_token", lambda *a, **k: (_ for _ in ()).throw(ValueError()))
    monkeypatch.setattr(id_token, "verify_oauth2_token", fake_verify)
    monkeypatch.setattr(deps, "settings", lambda: type("S", (), {"project": "demo", "mode": "cloud"})())
    p = deps._verify_bearer("t", "thula-api-123.asia-south1.run.app")
    assert p.role == "service" and seen["aud"] == "https://thula-api-123.asia-south1.run.app"
    with pytest.raises(Exception):
        deps._verify_bearer("t", None)


def test_school_lookup_follows_reseeding():
    from thula.intake.schools import district_schools

    st = MemoryStore()
    set_store(st)
    data_svc.seed_demo(st, data=TINY)
    assert {r.id for r in district_schools("Test")} == {"A", "B", "C"}
    data_svc.seed_demo(st, data=TINY | {"schools": TINY["schools"][:2]})
    assert {r.id for r in district_schools("Test")} == {"A", "B"}


def test_job_and_why_not_access_is_scoped(client):
    """Regression (live smoke test findings): intake jobs are not readable through the compiler route, and
    why-not follows the plan-items rules (teachers/principals: approved plans only; principals: own school)."""
    t = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "T00042"}
    job = client.post("/intake/text", json={"teacher_id": "T00042", "text": "I request a transfer to a school near Hatton.",
                                            "language": "en"}, headers=t).json()
    assert client.get(f"/compiler/jobs/{job['id']}", headers=BOARD).status_code == 404  # not a compile job
    assert client.get(f"/compiler/jobs/{job['id']}").status_code == 403
    plan = client.post("/plans", json={}, headers=BOARD).json()
    pid = plan["plan_id"] if "plan_id" in plan else plan["id"]
    tid = client.get(f"/plans/{pid}/items", headers=BOARD).json()[0]["person_id"]
    mine = {"X-Demo-Role": "teacher", "X-Demo-Teacher": tid}
    assert client.get(f"/plans/{pid}/why-not/{tid}", headers=mine).status_code == 403  # draft plan
    assert client.get(f"/plans/{pid}/why-not/{tid}", headers=BOARD).status_code == 200
    other_school = {"X-Demo-Role": "principal", "X-Demo-School": "S-nowhere"}
    assert client.post(f"/plans/{pid}/approve", json={"note": "ok"}, headers=BOARD).status_code == 200
    assert client.get(f"/plans/{pid}/why-not/{tid}", headers=mine).status_code == 200  # approved: own case
    assert client.get(f"/plans/{pid}/why-not/{tid}", headers=other_school).status_code == 403
