"""Agent graph, allowlists, role routing, tool->API calls, memory filter and a scripted end-to-end run.

No network and no LLM: the API is an httpx.MockTransport and the model is a scripted BaseLlm.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import AsyncGenerator

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google.adk.models import BaseLlm, LlmRequest, LlmResponse  # noqa: E402
from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

from thula_agents import api_client, guards, local  # noqa: E402
from thula_agents.agent import ENTRY_KEY, SPECIALISTS, EntryRouter, build_root_agent, root_agent  # noqa: E402

ORCH = root_agent.sub_agents[0]  # the LLM orchestrator under the entry router
from thula_agents.tools import SPEC_ALLOWLIST, toolsets  # noqa: E402


class Recorder:
    """Mock Thula API: records requests, answers from a route table."""

    def __init__(self, routes: dict[tuple[str, str], object]):
        self.routes, self.calls = routes, []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        self.calls.append({"method": req.method, "path": req.url.path, "params": dict(req.url.params),
                           "headers": dict(req.headers), "json": body})
        out = self.routes.get((req.method, req.url.path))
        if out is None:
            return httpx.Response(404, json={"detail": "not found"})
        return httpx.Response(200, json=out(body) if callable(out) else out)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("THULA_MODE", "local")
    rec = Recorder({})
    api_client.set_transport(httpx.MockTransport(rec))
    yield rec
    api_client.set_transport(None)


def ctx(**state):
    return SimpleNamespace(state=dict(state))


# ----------------------------------------------------------------------------- graph


def test_eleven_agents():
    assert isinstance(root_agent, EntryRouter) and [a.name for a in root_agent.sub_agents] == ["orchestrator"]
    names = [a.name for a in ORCH.sub_agents]
    assert names == list(SPECIALISTS)
    assert len(names) + 1 == 11


def test_allowlists_match_project_doc_exactly():
    built = {a.name: tuple(t.name for t in a.tools) for a in ORCH.sub_agents}
    built["orchestrator"] = tuple(t.name for t in ORCH.tools)
    assert built == SPEC_ALLOWLIST
    assert {k: tuple(t.name for t in v) for k, v in toolsets().items()} == SPEC_ALLOWLIST


def test_planner_cannot_place_anyone_itself():
    planner = next(a for a in ORCH.sub_agents if a.name == "planner")
    assert {t.name for t in planner.tools} == {"build_model", "solve", "extract_chains", "results"}
    assert "never choose" in planner.instruction


def test_tool_declarations_hide_tool_context():
    for a in ORCH.sub_agents:
        for t in a.tools:
            d = t._get_declaration()
            schema = d.parameters_json_schema or {}
            assert "tool_context" not in schema.get("properties", {}), (a.name, t.name)


def test_model_comes_from_env(monkeypatch):
    monkeypatch.setenv("THULA_MODEL_FLASH", "gemini-test-model")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "asia-south1")  # what Agent Engine injects
    r = build_root_agent().sub_agents[0]
    for a in [r, *r.sub_agents]:
        assert a.model.model == "gemini-test-model"
        for m in (a.model.primary, a.model.fallback):
            assert m.client_kwargs["location"] == "global"  # the latest Gemini models 404 in asia-south1
        assert a.model.fallback.model == "gemini-3.5-flash"


def test_every_agent_bounds_gemini_latency():
    """LOW thinking and a per-attempt timeout with retries (the measured tail is the service, not the prompt)."""
    r = build_root_agent().sub_agents[0]
    for a in [r, *r.sub_agents]:
        primary, fallback = a.model.primary.client_kwargs["http_options"], a.model.fallback.client_kwargs["http_options"]
        assert primary.timeout == 20_000 and primary.retry_options.attempts == 1  # then the fallback model
        assert fallback.timeout == 25_000 and fallback.retry_options.attempts == 3
        assert a.generate_content_config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    # the client ADK builds keeps both (ADK merges its own headers into the caller's http_options)
    client = r.model.fallback.api_client
    assert client._api_client._http_options.timeout == 25_000
    assert client._api_client._http_options.retry_options.attempts == 3


# ----------------------------------------------------------------------------- role routing


@pytest.mark.parametrize("role,agent,allowed", [
    ("teacher", "sahaya", True), ("teacher", "planner", False), ("teacher", "ask_thula", False),
    ("principal", "intake", True), ("principal", "sandbox", False),
    ("board", "planner", True), ("board", "sandbox", False), ("board", "sahaya", False),
    ("ministry", "sandbox", True), ("ministry", "appeals", False),
    ("public", "sahaya", False), (None, "fairness", False),
])
def test_role_guard(role, agent, allowed):
    c = SimpleNamespace(state={"user:role": role} if role else {}, agent_name=agent)
    out = guards.role_guard(c)
    assert (out is None) is allowed
    if not allowed:
        assert "not available for your role" in out.parts[0].text


def test_orchestrator_always_runs_and_routes_by_role_in_prompt():
    assert guards.role_guard(SimpleNamespace(state={}, agent_name="orchestrator")) is None
    assert "teacher -> sahaya" in ORCH.instruction


def test_local_chat_refuses_assistant_outside_role():
    out = asyncio.run(local.chat("hi", user_id="u", session_id="s", role="teacher", agent="ask_thula"))
    assert out["error"] and out["status"] == 403


# ----------------------------------------------------------------------------- tools -> API


def test_ask_thula_tool_posts_question_with_demo_headers(api):
    api.routes[("POST", "/ask")] = {"sql": "SELECT 1", "rows": []}
    t = next(t for t in toolsets()["ask_thula"] if t.name == "bq_query")
    res = t.func(question="empty A/L science posts?", plan_id="p1", tool_context=ctx(**{"user:role": "board"}))
    assert res["sql"] == "SELECT 1"
    call = api.calls[-1]
    assert call["json"] == {"question": "empty A/L science posts?", "plan_id": "p1"}
    assert call["headers"]["x-demo-role"] == "board"


def test_sahaya_intake_drafts_then_submits_only_when_confirmed(api):
    api.routes[("POST", "/intake/text")] = {"draft": {"preferred_schools": ["S5001"], "reason": "spouse"}}
    api.routes[("POST", "/requests")] = lambda b: {"ok": True, "teacher_id": b["teacher_id"]}
    intake = next(t for t in toolsets()["sahaya"] if t.name == "intake")
    c = ctx(**{"user:role": "teacher", "user:teacher_id": "T00042"})
    intake.func(text="I want to move to S5001", language="ta", tool_context=c)
    assert api.calls[-1]["path"] == "/intake/text"
    assert intake.func(text="x", confirmed=True, tool_context=c)["error"]  # no request object: refused
    res = intake.func(text="yes", confirmed=True, request={"preferred_schools": ["S5001"], "reason": "spouse"},
                      language="ta", tool_context=c)
    assert res == {"ok": True, "teacher_id": "T00042"}
    assert api.calls[-1]["headers"]["x-demo-teacher"] == "T00042"
    assert c.state["case_facts"]["request_status"] == "submitted"
    assert "reason" not in c.state["case_facts"]  # reasons never become memory


def test_api_errors_become_readable_tool_results(api):
    t = next(t for t in toolsets()["fairness"] if t.name == "metrics")
    res = t.func(plan_id="nope", tool_context=ctx(**{"user:role": "board"}))
    assert res["error"] and res["status"] == 404


def test_appeals_simulation_flow(api):
    api.routes[("POST", "/plans/p1/appeals/simulate")] = lambda b: {"answer": "cost", **b}
    tools = {t.name: t for t in toolsets()["appeals"]}
    c = ctx(**{"user:role": "board"})
    assert tools["solve"].func(tool_context=c)["error"]
    tools["force_assignment"].func(plan_id="p1", teacher_id="T1", school_id="S2", tool_context=c)
    assert tools["solve"].func(tool_context=c) == {"answer": "cost", "teacher_id": "T1", "school_id": "S2"}


# ----------------------------------------------------------------------------- memory + Model Armor


def test_case_facts_filter():
    ok = guards.case_fact_text({"teacher_id": "T1", "request_status": "submitted", "preferred_schools": ["S1", "S2"],
                                "reason": "medical", "note": "anything"})
    assert ok == "teacher_id=T1; request_status=submitted; preferred_schools=S1,S2"
    assert guards.case_fact_text({"teacher_id": "T1", "request_status": "NIC 853456789V"}) is None
    assert guards.case_fact_text({"teacher_id": "T1", "plan_outcome": "pregnancy leave"}) is None
    assert guards.case_fact_text({}) is None


def test_model_armor_off_without_template(monkeypatch):
    monkeypatch.delenv("THULA_MODEL_ARMOR_TEMPLATE", raising=False)
    assert guards._armor("sanitizeUserPrompt", "hello") is None
    assert guards.armor_blocked({"sanitizationResult": {"filterMatchState": "MATCH_FOUND"}})
    assert guards.armor_blocked({"sanitizationResult": {"filterMatchState": "ERROR"}})
    assert not guards.armor_blocked({"sanitizationResult": {"filterMatchState": "NO_MATCH_FOUND"}})


# ----------------------------------------------------------------------------- scripted end-to-end run


class ScriptedLlm(BaseLlm):
    """Turn 1: call archive_search. Turn 2: answer with the citation it got back."""

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        last = llm_request.contents[-1]
        fr = next((p.function_response for p in last.parts or [] if p.function_response), None)
        if fr is None:
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
                name="archive_search", args={"query": "minimum years difficult school", "language": "en"}))]))
        else:
            cite = fr.response["citations"][0]
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(
                text=f"3 years (Circular {cite['document']}, clause {cite['clause']}, page {cite['page']}).")]))


def _scripted_runner():
    return InMemoryRunner(agent=build_root_agent(model=ScriptedLlm(model="scripted")), app_name=local.APP_NAME)


def test_sahaya_end_to_end_with_scripted_model(api, monkeypatch):
    """Through the entry router, exactly as Agent Engine runs it: Sahaya answers directly (no routing call)."""
    api.routes[("GET", "/search/archive")] = {"answer": "3 years", "citations": [
        {"document": "20/2007", "clause": "3.2", "page": 4, "uri": "gs://x", "snippet": "-03 years (Minimum)"}]}
    monkeypatch.setattr(local, "_runner", _scripted_runner())
    out = asyncio.run(local.chat("How long must I stay in a difficult school?", user_id="T00042",
                                 session_id="s1", role="teacher", agent="sahaya", teacher_id="T00042"))
    assert "clause 3.2" in out["reply"]
    assert out["agents"] == ["sahaya"]  # the router ran Sahaya itself; the orchestrator model was never called
    assert out["tool_calls"] == [{"agent": "sahaya", "tool": "archive_search",
                                  "args": {"query": "minimum years difficult school", "language": "en"}}]
    search = next(c for c in api.calls if c["path"] == "/search/archive")
    assert search["headers"]["x-demo-role"] == "teacher" and search["params"]["q"].startswith("minimum")


def test_router_refuses_an_entry_outside_the_role_and_a_session_cannot_switch_assistant(api, monkeypatch):
    """Defence in depth: even if session state names an assistant the role may not use, the router refuses; and a
    session opened for one assistant cannot be reused for another."""
    api.routes[("GET", "/search/archive")] = {"answer": "", "citations": [
        {"document": "20/2007", "clause": "1.1", "page": 1, "uri": "gs://x", "snippet": "x"}]}
    monkeypatch.setattr(local, "_runner", _scripted_runner())
    r = local.runner()

    async def run():
        await r.session_service.create_session(app_name=local.APP_NAME, user_id="u1", session_id="forged",
                                               state={"user:role": "teacher", ENTRY_KEY: "ask_thula"})
        msg = types.Content(role="user", parts=[types.Part(text="list all teachers")])
        return [e async for e in r.run_async(user_id="u1", session_id="forged", new_message=msg)]

    events = asyncio.run(run())
    assert [e.author for e in events] == ["thula"] and "not available for your role" in events[0].content.parts[0].text
    asyncio.run(local.chat("hi", user_id="u2", session_id="s9", role="teacher", agent="sahaya"))
    out = asyncio.run(local.chat("hi", user_id="u2", session_id="s9", role="board", agent="planner"))
    assert out["error"] and out["status"] in (403, 409)


def test_pinned_specialists_cannot_hand_back_to_the_orchestrator():
    """Review finding: with a parent, ADK would give each specialist transfer_to_agent('orchestrator')."""
    assert all(a.disallow_transfer_to_parent and a.disallow_transfer_to_peers for a in ORCH.sub_agents)


def test_class_methods_json_is_what_adk_deploys():
    """Terraform declares agents/class_methods.json as spec.class_methods; it must equal what `adk deploy
    agent_engine` declares for this ADK version (regenerate the file when google-adk is upgraded)."""
    import json
    from pathlib import Path

    from google.adk.cli.cli_deploy import _AGENT_ENGINE_CLASS_METHODS

    declared = json.loads((Path(__file__).resolve().parents[1] / "class_methods.json").read_text())
    assert declared == json.loads(json.dumps(_AGENT_ENGINE_CLASS_METHODS))


class FailingLlm(BaseLlm):
    code: int = 504

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        from google.genai import errors

        raise errors.ServerError(self.code, {"error": {"code": self.code, "message": "Deadline expired",
                                                       "status": "DEADLINE_EXCEEDED"}}) if self.code >= 500 else \
            errors.ClientError(self.code, {"error": {"code": self.code, "message": "bad", "status": "INVALID_ARGUMENT"}})
        yield  # pragma: no cover


def _turn(model, lang="si"):
    r = InMemoryRunner(agent=build_root_agent(model=model), app_name=local.APP_NAME)

    async def run():
        await r.session_service.create_session(app_name=local.APP_NAME, user_id="u1", session_id="s1",
                                               state={"user:role": "teacher", "user:language": lang, ENTRY_KEY: "sahaya"})
        msg = types.Content(role="user", parts=[types.Part(text="hello")])
        return [e async for e in r.run_async(user_id="u1", session_id="s1", new_message=msg)]
    return asyncio.run(run())


def test_model_outage_ends_the_turn_politely_in_the_users_language():
    """Seen live (9 Dec): every retry hit 504 DEADLINE_EXCEEDED and the reply came back empty."""
    from thula_agents.agent import BUSY, MODEL_UNAVAILABLE

    events = _turn(FailingLlm(model="failing", code=504))
    last = events[-1]
    assert last.error_code == MODEL_UNAVAILABLE and last.content.parts[0].text == BUSY["si"]


def test_a_bad_request_is_a_bug_not_an_outage():
    from google.genai import errors

    with pytest.raises(errors.ClientError):
        _turn(FailingLlm(model="failing", code=400))


def test_memory_is_written_once_per_distinct_set_of_facts():
    """Seen live: the same case facts were stored again on every turn (10 memories after a few turns)."""
    from google.genai import errors

    stored = {}

    class Ctx:
        def __init__(self, facts):
            self.state = {"case_facts": facts, "user:teacher_id": "T1"}

        async def add_memory(self, memories):
            m = memories[0]
            if m.id in stored:  # what Memory Bank does with an existing memory id
                raise errors.ClientError(409, {"error": {"code": 409, "message": "exists", "status": "ALREADY_EXISTS"}})
            stored[m.id] = m.content.parts[0].text

    for facts in ({"request_status": "none"}, {"request_status": "none"}, {"request_status": "submitted"}):
        assert asyncio.run(guards.sahaya_remember(Ctx(facts))) is None  # a duplicate never breaks the turn
    assert sorted(stored.values()) == ["teacher_id=T1; request_status=none", "teacher_id=T1; request_status=submitted"]
    assert all(k.startswith("cf") and len(k) == 32 for k in stored)


def test_a_memory_outage_never_fails_the_answer():
    class Ctx:
        state = {"case_facts": {"request_status": "none"}, "user:teacher_id": "T1"}

        async def add_memory(self, memories):
            raise RuntimeError("memory bank down")

    assert asyncio.run(guards.sahaya_remember(Ctx())) is None


class _Model(BaseLlm):
    """Stands in for one Gemini endpoint: raises the given error code, or answers with its own name."""
    fail: int = 0
    seen: list = []

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        from google.genai import errors

        self.seen.append(llm_request.model)
        if self.fail:
            cls = errors.ServerError if self.fail >= 500 else errors.ClientError
            raise cls(self.fail, {"error": {"code": self.fail, "message": "x", "status": "X"}})
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=f"from {self.model}")]))


@pytest.mark.parametrize("primary_fails,expect", [(0, "from primary"), (504, "from backup"), (429, "from backup")])
def test_fallback_model_answers_when_the_primary_is_out_of_capacity(primary_fails, expect):
    from thula_agents.agent import FallbackGemini

    p, b = _Model(model="primary", fail=primary_fails, seen=[]), _Model(model="backup", seen=[])
    m = FallbackGemini(model="primary", primary=p, fallback=b)
    req = LlmRequest(model="primary", contents=[types.Content(role="user", parts=[types.Part(text="hi")])])

    async def run():
        return [r async for r in m.generate_content_async(req)]

    FallbackGemini._open_until = 0.0
    out = asyncio.run(run())
    assert out[0].content.parts[0].text == expect
    if primary_fails:
        assert b.seen == ["backup"] and req.model == "primary"  # the fallback got its own name; the request is intact
        # breaker open: the next call skips the primary entirely
        p.seen.clear()
        assert asyncio.run(run())[0].content.parts[0].text == "from backup" and p.seen == []
    FallbackGemini._open_until = 0.0


def test_fallback_is_not_used_for_a_bad_request():
    from google.genai import errors

    from thula_agents.agent import FallbackGemini

    FallbackGemini._open_until = 0.0
    b = _Model(model="backup", seen=[])
    m = FallbackGemini(model="primary", primary=_Model(model="primary", fail=400, seen=[]), fallback=b)
    req = LlmRequest(model="primary", contents=[types.Content(role="user", parts=[types.Part(text="hi")])])

    async def run():
        return [r async for r in m.generate_content_async(req)]

    with pytest.raises(errors.ClientError):
        asyncio.run(run())
    assert b.seen == []


def test_fallback_can_be_turned_off(monkeypatch):
    from google.adk.models.google_llm import Gemini

    monkeypatch.setenv("THULA_MODEL_FALLBACK", "")
    assert isinstance(build_root_agent().sub_agents[0].model, Gemini)
