"""Assistant sessions: the entry assistant reaches Agent Engine, and a session continues only for its owner.

No cloud calls: the Agent Engine HTTP session is replaced by a fake that records requests.
"""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from thula.api import routes_ask
from thula.api.app import app
from thula.service import data as data_svc
from thula.store import MemoryStore, get_store, set_store
from test_core_api import TINY

TEACHER = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha", "X-Demo-User": "kavitha"}
OTHER_TEACHER = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "suresh", "X-Demo-User": "suresh"}
MINISTRY = {"X-Demo-Role": "ministry", "X-Demo-User": "min-1"}


class FakeResp:
    def __init__(self, status=200, body=None, lines=()):
        self.status_code, self._body, self._lines = status, body or {}, lines
        self.text = json.dumps(self._body)

    def json(self):
        return self._body

    def iter_lines(self, decode_unicode=True):
        return iter(self._lines)


class FakeEngine:
    """Records :query (create session) and :streamQuery calls; answers like ADK on Agent Engine."""

    def __init__(self):
        self.calls, self.n = [], 0

    def post(self, url, json=None, **kw):
        self.calls.append({"url": url, "json": json})
        if url.endswith(":query"):
            self.n += 1
            return FakeResp(body={"output": {"id": f"engine-{self.n}"}})
        return FakeResp(lines=['data: {"author": "sahaya", "content": {"parts": [{"text": "ok"}]}}'])


@pytest.fixture()
def engine(monkeypatch):
    set_store(MemoryStore())
    data_svc.seed_demo(get_store(), data=TINY)
    fake = FakeEngine()
    monkeypatch.setenv("THULA_AGENT_ENGINE", "projects/p/locations/us-central1/reasoningEngines/123")
    monkeypatch.setattr(routes_ask, "settings", lambda: SimpleNamespace(mode="cloud", ai_live=True))
    monkeypatch.setattr(routes_ask, "_engine_session", lambda: fake)
    return TestClient(app), fake


def _ask(client, agent, headers, session_id=None):
    body = {"message": "How long must I stay?", "language": "en"} | ({"session_id": session_id} if session_id else {})
    return client.post(f"/assistant/{agent}/query", json=body, headers=headers)


def test_new_session_carries_identity_and_entry_assistant(engine):
    client, fake = engine
    r = _ask(client, "sahaya", TEACHER)
    assert r.status_code == 200 and r.json()["session_id"] == "engine-1" and r.json()["runtime"] == "agent_engine"
    create = fake.calls[0]["json"]
    assert create["class_method"] == "async_create_session"
    assert create["input"]["state"] == {"user:role": "teacher", "user:language": "en", "entry_agent": "sahaya",
                                        "user:teacher_id": "kavitha"}
    turn = fake.calls[1]["json"]["input"]
    assert turn["session_id"] == "engine-1" and turn["user_id"] == create["input"]["user_id"]


def test_owner_continues_the_session(engine):
    client, fake = engine
    sid = _ask(client, "sahaya", TEACHER).json()["session_id"]
    fake.calls.clear()
    r = _ask(client, "sahaya", TEACHER, sid)
    assert r.json()["session_id"] == sid
    assert [c["url"].rsplit(":", 1)[-1] for c in fake.calls] == ["streamQuery?alt=sse"]  # no new session


def test_another_users_session_id_starts_a_fresh_session(engine):
    client, fake = engine
    sid = _ask(client, "sahaya", TEACHER).json()["session_id"]
    fake.calls.clear()
    r = _ask(client, "sahaya", OTHER_TEACHER, sid)
    assert r.json()["session_id"] != sid
    assert fake.calls[0]["json"]["class_method"] == "async_create_session"
    assert all(c["json"]["input"].get("session_id") != sid for c in fake.calls)  # never reaches the victim's session


def test_unknown_or_stale_session_id_starts_a_fresh_session(engine):
    client, fake = engine
    r = _ask(client, "sahaya", TEACHER, "id-from-before-the-reset")
    assert r.status_code == 200 and r.json()["session_id"] == "engine-1"


def test_role_allowlist_is_checked_before_the_engine_is_called(engine):
    client, fake = engine
    assert _ask(client, "ask_thula", TEACHER).status_code == 403
    assert _ask(client, "sandbox", TEACHER).status_code == 403
    assert fake.calls == []
    assert _ask(client, "sandbox", MINISTRY).status_code == 200
    assert fake.calls[0]["json"]["input"]["state"]["entry_agent"] == "sandbox"


def test_session_for_one_assistant_is_not_reused_for_another(engine):
    client, fake = engine
    admin = {"X-Demo-Role": "admin", "X-Demo-User": "adm"}
    sid = _ask(client, "sahaya", admin).json()["session_id"]
    r = _ask(client, "fairness", admin, sid)
    assert r.json()["session_id"] != sid


# ----------------------------------------------------------------------------- review findings (9 Dec 2026)


def test_api_role_table_matches_the_agents_guard_table():
    """The API checks ROLE_ASSISTANTS without importing ADK; the agent graph enforces guards.ROLE_AGENTS."""
    guards = pytest.importorskip("thula_agents.guards") if _agents_on_path() else pytest.skip("agents/ not present")
    assert routes_ask.ROLE_ASSISTANTS == guards.ROLE_AGENTS


def _agents_on_path() -> bool:
    import sys

    from thula.config import REPO

    path = str(REPO / "agents")
    if (REPO / "agents").exists() and path not in sys.path:
        sys.path.insert(0, path)
    return (REPO / "agents").exists()


def test_cloud_without_engine_is_a_clear_503_not_an_import_error(engine, monkeypatch):
    client, _ = engine
    monkeypatch.delenv("THULA_AGENT_ENGINE")
    import builtins

    real_import = builtins.__import__

    def no_adk(name, *a, **kw):  # the API image ships no ADK and no agents/ folder
        if name.startswith(("google.adk", "thula_agents")):
            raise ModuleNotFoundError(name)
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_adk)
    r = _ask(client, "sahaya", TEACHER)
    assert r.status_code == 503 and "not deployed" in r.json()["detail"]


@pytest.mark.parametrize("bad", ["a/b", "..", "__x__", "x" * 129, "id with spaces"])
def test_session_id_must_be_a_safe_document_id(engine, bad):
    client, fake = engine
    assert _ask(client, "sahaya", TEACHER, bad).status_code == 422
    assert fake.calls == []


def test_demo_users_sharing_a_uid_do_not_share_sessions(engine):
    """Local demo: no X-Demo-User, so two teachers can share uid 'demo-teacher'; their teacher ids differ."""
    client, fake = engine
    kavitha, suresh = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}, {"X-Demo-Role": "teacher",
                                                                                "X-Demo-Teacher": "suresh"}
    sid = _ask(client, "sahaya", kavitha).json()["session_id"]
    assert _ask(client, "sahaya", suresh, sid).json()["session_id"] != sid
    assert routes_ask._owned_session(sid, routes_ask.Caller("teacher", "demo-teacher", teacher_id="suresh"),
                                     "sahaya") is None


def test_offline_mode_keeps_the_session_across_turns(monkeypatch):
    set_store(MemoryStore())
    data_svc.seed_demo(get_store(), data=TINY)
    client = TestClient(app)
    first = client.post("/assistant/sahaya/query", json={"message": "minimum years in a difficult school"},
                        headers=TEACHER).json()
    second = client.post("/assistant/sahaya/query", json={"message": "and in a congenial school",
                                                          "session_id": first["session_id"]}, headers=TEACHER).json()
    assert first["offline"] and second["session_id"] == first["session_id"]


@pytest.mark.parametrize("line,status", [
    ('data: {"author": "thula", "error_code": "MODEL_UNAVAILABLE", "content": {"parts": [{"text": "busy"}]}}', 503),
    ('data: {"author": "sahaya", "content": {"parts": []}}', 502),
])
def test_engine_outage_or_empty_reply_is_an_error_not_an_empty_answer(engine, line, status):
    """Seen live (9 Dec): Gemini 504s on every retry gave HTTP 200 with an empty answer."""
    client, fake = engine
    fake.post = lambda url, json=None, **kw: (FakeResp(body={"output": {"id": "engine-x"}}) if url.endswith(":query")
                                              else FakeResp(lines=[line]))
    r = _ask(client, "sahaya", TEACHER)
    assert r.status_code == status
    if status == 503:
        assert r.json()["detail"] == "busy" and r.headers["retry-after"] == "30"
