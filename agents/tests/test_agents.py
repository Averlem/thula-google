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
from thula_agents.agent import SPECIALISTS, build_root_agent, root_agent  # noqa: E402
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
    assert root_agent.name == "orchestrator"
    names = [a.name for a in root_agent.sub_agents]
    assert names == list(SPECIALISTS)
    assert len(names) + 1 == 11


def test_allowlists_match_project_doc_exactly():
    built = {a.name: tuple(t.name for t in a.tools) for a in root_agent.sub_agents}
    built["orchestrator"] = tuple(t.name for t in root_agent.tools)
    assert built == SPEC_ALLOWLIST
    assert {k: tuple(t.name for t in v) for k, v in toolsets().items()} == SPEC_ALLOWLIST


def test_planner_cannot_place_anyone_itself():
    planner = next(a for a in root_agent.sub_agents if a.name == "planner")
    assert {t.name for t in planner.tools} == {"build_model", "solve", "extract_chains", "results"}
    assert "never choose" in planner.instruction


def test_tool_declarations_hide_tool_context():
    for a in root_agent.sub_agents:
        for t in a.tools:
            d = t._get_declaration()
            schema = d.parameters_json_schema or {}
            assert "tool_context" not in schema.get("properties", {}), (a.name, t.name)


def test_model_comes_from_env(monkeypatch):
    monkeypatch.setenv("THULA_MODEL_FLASH", "gemini-test-model")
    r = build_root_agent()
    assert r.model == "gemini-test-model" and all(a.model == "gemini-test-model" for a in r.sub_agents)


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
    assert "teacher -> sahaya" in root_agent.instruction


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


def test_sahaya_end_to_end_with_scripted_model(api):
    api.routes[("GET", "/search/archive")] = {"answer": "3 years", "citations": [
        {"document": "20/2007", "clause": "3.2", "page": 4, "uri": "gs://x", "snippet": "-03 years (Minimum)"}]}
    sahaya = next(a for a in build_root_agent(model=ScriptedLlm(model="scripted")).sub_agents if a.name == "sahaya")
    sahaya.parent_agent = None
    local._runners["sahaya"] = InMemoryRunner(agent=sahaya, app_name=local.APP_NAME)
    try:
        out = asyncio.run(local.chat("How long must I stay in a difficult school?", user_id="T00042",
                                     session_id="s1", role="teacher", agent="sahaya", teacher_id="T00042"))
    finally:
        local._runners.pop("sahaya", None)
    assert "clause 3.2" in out["reply"]
    assert out["tool_calls"] == [{"agent": "sahaya", "tool": "archive_search",
                                  "args": {"query": "minimum years difficult school", "language": "en"}}]
    search = next(c for c in api.calls if c["path"] == "/search/archive")
    assert search["headers"]["x-demo-role"] == "teacher" and search["params"]["q"].startswith("minimum")
