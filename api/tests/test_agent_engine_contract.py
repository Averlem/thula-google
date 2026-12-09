"""Contract test: the API's Agent Engine client against the real ADK server the engine container runs.

The engine container starts `adk api_server ... --gemini_enterprise_app_name=thula_agents` (agents/entrypoint.sh).
Agent Engine forwards `:query` to /api/reasoning_engine and `:streamQuery` to /api/stream_reasoning_engine. Here the
same FastAPI app is built in-process with the same options, and routes_ask._agent_engine_query talks to it through
a bridge, so a mismatch in routes, class-method names, input shapes, session state or event parsing fails here,
not after a 20-minute deploy. No network: a scripted model answers, and credentials are stubbed.
"""

import sys
from typing import AsyncGenerator

import pytest

pytest.importorskip("google.adk")

from thula.api import routes_ask  # noqa: E402
from thula.config import REPO  # noqa: E402

if str(REPO / "agents") not in sys.path:
    sys.path.insert(0, str(REPO / "agents"))

from fastapi.testclient import TestClient  # noqa: E402
from google.adk.models import BaseLlm, LlmRequest, LlmResponse  # noqa: E402
from google.genai import types  # noqa: E402


class ScriptedLlm(BaseLlm):
    """Answers with who it is and the role it was given, so the test can see which agent ran."""

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="scripted reply")]))


class _Resp:
    def __init__(self, r):
        self.status_code, self.text, self._r = r.status_code, r.text, r

    def json(self):
        return self._r.json()

    def iter_lines(self, decode_unicode=True):
        return iter(self.text.splitlines())


class Bridge:
    """Stands in for Agent Engine's front end: :query and :streamQuery go to the container's two routes."""

    def __init__(self, client):
        self.client, self.paths = client, []

    def post(self, url, json=None, **kw):
        path = "/api/stream_reasoning_engine" if ":streamQuery" in url else "/api/reasoning_engine"
        self.paths.append(path)
        return _Resp(self.client.post(path, json=json))


@pytest.fixture()
def engine(monkeypatch):
    import google.auth
    from google.auth.credentials import AnonymousCredentials
    from google.adk.cli.fast_api import get_fast_api_app

    import thula_agents
    from thula_agents import agent

    scripted = agent.build_root_agent(model=ScriptedLlm(model="scripted"))
    monkeypatch.setattr(agent, "root_agent", scripted)
    monkeypatch.setattr(thula_agents, "root_agent", scripted)
    monkeypatch.setattr(google.auth, "default", lambda *a, **k: (AnonymousCredentials(), "test-project"))
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "asia-south1")
    app = get_fast_api_app(agents_dir=str(REPO / "agents"), web=False, use_local_storage=False,
                           gemini_enterprise_app_name="thula_agents")  # the flag entrypoint.sh passes
    bridge = Bridge(TestClient(app))
    monkeypatch.setenv("THULA_AGENT_ENGINE", "projects/p/locations/asia-south1/reasoningEngines/123")
    monkeypatch.setattr(routes_ask, "_engine_session", lambda: bridge)
    return bridge


def _turn(agent, role, session_id=None, **ids):
    caller = routes_ask.Caller(role=role, uid=f"u-{role}", **ids)
    body = routes_ask.AssistantBody(message="How long must I stay in a difficult school?", language="en")
    return routes_ask._agent_engine_query(agent, body, caller, session_id)


def test_new_session_then_turn_runs_the_pinned_assistant(engine):
    out = _turn("sahaya", "teacher", teacher_id="T00042")
    assert engine.paths == ["/api/reasoning_engine", "/api/stream_reasoning_engine"]
    assert out["session_id"] and out["reply"] == "scripted reply"
    assert out["agents"] == ["sahaya"]  # the EntryRouter ran Sahaya directly, read from session state


def test_continuing_a_session_skips_creation(engine):
    sid = _turn("sahaya", "teacher", teacher_id="T00042")["session_id"]
    engine.paths.clear()
    out = _turn("sahaya", "teacher", sid, teacher_id="T00042")
    assert engine.paths == ["/api/stream_reasoning_engine"] and out["session_id"] == sid


def test_role_guard_inside_the_engine_refuses_a_foreign_assistant(engine):
    """Even if the API check were bypassed, the graph refuses: a teacher's session pinned to ask_thula."""
    out = _turn("ask_thula", "teacher", teacher_id="T00042")
    assert "not available for your role" in out["reply"] and out["agents"] == ["thula"]


def test_open_chat_goes_through_the_llm_orchestrator(engine):
    out = _turn("orchestrator", "board")
    assert out["agents"][0] == "orchestrator"


def test_every_class_method_we_call_is_declared_for_terraform():
    import json

    declared = {m["name"] for m in json.loads((REPO / "agents" / "class_methods.json").read_text())}
    assert {"async_create_session", "async_stream_query"} <= declared


def test_model_outage_reaches_the_api_as_503_through_adks_real_server(engine, monkeypatch):
    """The router's MODEL_UNAVAILABLE event must survive ADK's own SSE serialisation, so the API answers 503 with
    the localised notice instead of an empty 200 (seen live, 9 Dec)."""
    from fastapi import HTTPException
    from google.genai import errors

    async def outage(self, llm_request, stream=False):
        raise errors.ServerError(504, {"error": {"code": 504, "message": "Deadline expired",
                                                 "status": "DEADLINE_EXCEEDED"}})
        yield  # pragma: no cover

    monkeypatch.setattr(ScriptedLlm, "generate_content_async", outage)
    with pytest.raises(HTTPException) as e:
        _turn("sahaya", "teacher", teacher_id="T00042")
    assert e.value.status_code == 503 and e.value.headers["Retry-After"] == "30"
    assert e.value.detail.startswith("The assistant is busy")
