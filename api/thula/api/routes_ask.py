"""Ask Thula, fairness, and the assistants' chat endpoint (agents worker; see docs/api.md).

POST /ask                          {question, plan_id?, zone?} -> {question, sql, columns, rows, map_layer, explanation}
GET  /fairness/{plan_id}           -> equity report (audit only)
POST /assistant/{agent}/query      {session_id?, message, language} -> {session_id, reply, agents, tool_calls}

Roles: /ask and /fairness for board, ministry, admin. /assistant for any signed-in role; which assistants a role
may reach is enforced again inside the agents (role guard).
"""

from __future__ import annotations

import json
import logging
import os
import sys
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from thula.api.ratelimit import rate_limit
from thula.analytics.ask import UnsafeSQL, ask
from thula.analytics.bundle import PlanNotAvailable, get_plan_bundle
from thula.analytics.export import export_plan, get_mirror
from thula.analytics.fairness import fairness_report
from thula.config import REPO, settings
from thula.store import get_store, now_iso

log = logging.getLogger("thula.api.ask")
router = APIRouter(tags=["ask"])

ANALYST_ROLES = {"board", "ministry", "admin"}
ASSISTANTS = {"orchestrator", "sahaya", "policy_compiler", "intake", "planner", "explainer", "auditor", "sandbox",
              "appeals", "fairness", "ask_thula"}

# Which assistants each role may use. The same table is enforced again inside the agent graph (EntryRouter and
# every agent's role guard, agents/thula_agents/guards.py ROLE_AGENTS); api/tests/test_assistant_sessions.py keeps
# the two identical. Kept here so the API checks it without importing ADK, which its image does not ship.
ROLE_ASSISTANTS: dict[str, frozenset[str]] = {
    "teacher": frozenset({"sahaya"}),
    "principal": frozenset({"sahaya", "intake"}),
    "board": frozenset({"policy_compiler", "intake", "planner", "explainer", "auditor", "appeals", "fairness",
                        "ask_thula"}),
    "ministry": frozenset({"sandbox", "fairness", "ask_thula", "planner"}),
    "admin": frozenset({"sahaya", "policy_compiler", "intake", "planner", "explainer", "auditor", "sandbox", "appeals",
                        "fairness", "ask_thula"}),
    "public": frozenset(),
}


# ----------------------------------------------------------------------------- caller identity


@dataclass
class Caller:
    role: str
    uid: str
    teacher_id: str | None = None
    school_id: str | None = None
    zone: str | None = None


def caller(request: Request) -> Caller:
    """Shared deps (thula.api.deps.get_principal) when present; local demo headers otherwise."""
    try:
        from thula.api import deps  # type: ignore[attr-defined]

        p = deps.get_principal(request)
        return Caller(role=p.role, uid=getattr(p, "uid", p.role), teacher_id=getattr(p, "teacher_id", None),
                      school_id=getattr(p, "school_id", None), zone=getattr(p, "zone", None))
    except (ImportError, AttributeError):
        pass
    if settings().mode == "cloud":
        raise HTTPException(503, "authentication is not configured")
    h = request.headers
    role = h.get("X-Demo-Role", "public")
    tid, sid = h.get("X-Demo-Teacher"), h.get("X-Demo-School")
    return Caller(role=role, uid=tid or sid or f"demo-{role}", teacher_id=tid, school_id=sid, zone=h.get("X-Demo-Zone"))


def _require(c: Caller, roles: set[str]) -> None:
    if c.role not in roles:
        raise HTTPException(403, f"role '{c.role}' may not use this endpoint")


# ----------------------------------------------------------------------------- plans in the analytics store

_exported: list[str] = []


def ensure_exported(plan_id: str) -> None:
    if plan_id in get_mirror().plans and settings().mode != "cloud":
        return
    if plan_id in _exported:
        return
    try:
        bundle = get_plan_bundle(plan_id)
    except PlanNotAvailable as e:
        raise HTTPException(503, str(e)) from e
    except KeyError as e:
        raise HTTPException(404, f"plan {plan_id} not found") from e
    export_plan(bundle)
    _exported.append(plan_id)


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    plan_id: str | None = None
    zone: str | None = None


@router.post("/ask", dependencies=[Depends(rate_limit("ai"))])
def post_ask(body: AskBody, c: Caller = Depends(caller)) -> dict[str, Any]:
    _require(c, ANALYST_ROLES)
    plan_id = body.plan_id or (_exported[-1] if _exported else None)
    if plan_id:
        ensure_exported(plan_id)
    try:
        return ask(body.question, plan_id=plan_id, zone=body.zone or c.zone)
    except UnsafeSQL as e:
        raise HTTPException(422, f"the generated query was refused: {e}") from e


@router.get("/fairness/{plan_id}")
def get_fairness(plan_id: str, c: Caller = Depends(caller)) -> dict[str, Any]:
    _require(c, ANALYST_ROLES)
    try:
        b = get_plan_bundle(plan_id)
    except PlanNotAvailable as e:
        raise HTTPException(503, str(e)) from e
    except KeyError as e:
        raise HTTPException(404, f"plan {plan_id} not found") from e
    return {"plan_id": plan_id, **fairness_report(b.inst, b.assignment, b.granted)}


# ----------------------------------------------------------------------------- assistants


class AssistantBody(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # Also a store document id: a strict charset keeps it a valid Firestore id (no "/", "." and no leading "_", so
    # never the reserved "__x__" form).
    session_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-][A-Za-z0-9_-]{0,127}$")
    language: str = Field(default="en", pattern="^(si|ta|en)$")
    base_plan_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")  # policy lab: the plan a sandbox scenario is compared against


@router.post("/assistant/{agent}/query", dependencies=[Depends(rate_limit("ai"))])
async def assistant_query(agent: str, body: AssistantBody, c: Caller = Depends(caller)) -> dict[str, Any]:
    if agent not in ASSISTANTS:
        raise HTTPException(404, f"unknown assistant {agent}")
    if c.role == "public":
        raise HTTPException(401, "sign in to use the assistants")
    # Checked here and again inside the agent graph (EntryRouter + each agent's role guard): defence in depth.
    if agent != "orchestrator" and agent not in ROLE_ASSISTANTS.get(c.role, frozenset()):
        raise HTTPException(403, f"{agent} is not available for role {c.role}")
    # A session continues only if this caller opened it for this assistant; anything else (another user's id, a
    # stale id from before the nightly reset, another assistant's conversation) starts a fresh session.
    session_id = await run_in_threadpool(_owned_session, body.session_id, c, agent)
    message = body.message
    if agent == "sandbox" and body.base_plan_id:
        message = f"[base plan {body.base_plan_id}] {message}"
    turn = body.model_copy(update={"message": message})
    if settings().mode == "cloud":
        # In the cloud the assistants run on Vertex AI Agent Engine; the API image does not ship ADK.
        if not os.environ.get("THULA_AGENT_ENGINE"):
            raise HTTPException(503, "the assistants are not deployed (Terraform components.agents)")
        # Blocking HTTP (session + SSE stream): off the event loop so one long turn does not stall the instance.
        out = await run_in_threadpool(_agent_engine_query, agent, turn, c, session_id)
        await run_in_threadpool(_record_session, out["session_id"], c, agent)
        return _shape(out) | {"runtime": "agent_engine"}
    session_id = session_id or uuid.uuid4().hex
    await run_in_threadpool(_record_session, session_id, c, agent)
    if not settings().ai_live:
        return _offline(agent, body, c, session_id)
    out = await _local_agents().chat(message, user_id=c.uid, session_id=session_id, role=c.role, agent=agent,
                                     teacher_id=c.teacher_id, school_id=c.school_id, language=body.language)
    if out.get("error"):
        raise HTTPException(out.get("status", 400), out.get("detail"))
    return _shape(out) | {"runtime": "in_process"}


SESSIONS = "assistant_sessions"  # session id -> who opened it, for which assistant (cleared by the nightly reset)


def _owner(c: Caller, agent: str) -> dict[str, Any]:
    # All identity fields, not only uid: local demo users can share a uid (demo-teacher) while their teacher ids
    # differ, and the session's state carries the teacher/school id its tools act for.
    return {"uid": c.uid, "role": c.role, "teacher_id": c.teacher_id, "school_id": c.school_id, "agent": agent}


def _owned_session(session_id: str | None, c: Caller, agent: str) -> str | None:
    if not session_id:
        return None
    rec = get_store().get(SESSIONS, session_id)
    if rec and all(rec.get(k) == v for k, v in _owner(c, agent).items()):
        return session_id
    return None


def _record_session(session_id: str, c: Caller, agent: str) -> None:
    store = get_store()
    if store.get(SESSIONS, session_id) is None:
        store.put(SESSIONS, session_id, _owner(c, agent) | {"created_at": now_iso()})


CITING_TOOLS = {"archive_search", "clause_search", "rule_lookup"}


def _shape(out: dict[str, Any]) -> dict[str, Any]:
    """Reply in the web contract: answer, citations from the retrieval tools' own results, sandbox scenario."""
    citations, scenario = [], None
    for tr in out.get("tool_results", []):
        resp = tr.get("response") or {}
        resp = resp.get("result", resp) if isinstance(resp, dict) else resp
        if tr.get("tool") in CITING_TOOLS and isinstance(resp, dict):
            citations += resp.get("citations") or []
        if tr.get("tool") in ("edit_scenario", "compare") and isinstance(resp, dict) and resp.get("plan_id"):
            scenario = resp
    return out | {"answer": out.get("reply", ""), "citations": citations, "scenario": scenario,
                  "handoff": any(t.get("tool") == "intake" for t in out.get("tool_calls", []))}


def _offline(agent: str, body: AssistantBody, c: Caller, session_id: str) -> dict[str, Any]:
    """No model in stub mode: answer from the clause index (retrieval only), clearly labelled, never invented."""
    from thula.retrieval.archive import archive_search

    if agent == "sandbox":
        return {"session_id": session_id, "offline": True, "citations": [], "scenario": None, "handoff": False,
                "answer": "Offline demo mode: the policy lab assistant needs the live model. Use the form to "
                          "set the distance limit, zone moves or coverage floors directly."}
    res = archive_search(body.message, language=body.language)
    hits = res.get("results", [])[:3]
    if not hits:
        answer = "Offline demo mode: no matching clause found in the indexed circulars."
    else:
        top = hits[0]
        answer = (f"Offline demo mode (no AI model): the closest clause is {top['title']}, page {top['page']}: "
                  f"\"{(top['snippets'] or [''])[0][:600]}\"")
    cites = [ci | {"snippet": (h["snippets"] or [""])[0][:300]} for ci, h in zip(res.get("citations", []), hits)]
    return {"session_id": session_id, "offline": True, "answer": answer, "citations": cites, "scenario": None,
            "handoff": False, "engine": res.get("engine")}


def _local_agents():
    path = str(REPO / "agents")
    if path not in sys.path:
        sys.path.insert(0, path)
    from thula_agents import local  # noqa: PLC0415

    return local


# Agent Engine REST (ADK app on Agent Engine): sessions via :query async_create_session, turns via
# :streamQuery?alt=sse with class_method async_stream_query and input {user_id, session_id, message}.


def _engine_session():
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return AuthorizedSession(creds)


def _agent_engine_query(agent: str, body: AssistantBody, c: Caller, session_id: str | None) -> dict[str, Any]:
    """One turn on Agent Engine. A new session carries the verified identity and the entry assistant in its state
    (the EntryRouter in the agent graph runs that assistant directly)."""
    name = os.environ["THULA_AGENT_ENGINE"]  # projects/{p}/locations/{loc}/reasoningEngines/{id}
    loc = name.split("/")[3]
    base = f"https://{loc}-aiplatform.googleapis.com/v1/{name}"
    http = _engine_session()
    state = {"user:role": c.role, "user:language": body.language, "entry_agent": agent}
    if c.teacher_id:
        state["user:teacher_id"] = c.teacher_id
    if c.school_id:
        state["user:school_id"] = c.school_id
    if not session_id:
        r = http.post(f"{base}:query", json={"class_method": "async_create_session",
                                             "input": {"user_id": c.uid, "state": state}}, timeout=30)
        if r.status_code >= 400:
            raise HTTPException(502, f"agent engine session: {r.text[:300]}")
        session_id = (r.json().get("output") or {}).get("id")
        if not session_id:
            raise HTTPException(502, "agent engine returned no session id")
    r = http.post(f"{base}:streamQuery?alt=sse", json={
        "class_method": "async_stream_query",
        "input": {"user_id": c.uid, "session_id": session_id, "message": body.message}}, timeout=120, stream=True)
    if r.status_code >= 400:
        raise HTTPException(502, f"agent engine query: {r.text[:300]}")
    reply, agents, tools, results, errors = [], [], [], [], []
    for line in r.iter_lines(decode_unicode=True):
        if not line:
            continue
        payload = line[5:].strip() if line.startswith("data:") else line.strip()
        try:
            ev = json.loads(payload)
        except ValueError:
            continue
        author = ev.get("author")
        if ev.get("error_code"):
            errors.append(ev["error_code"])
        if author and author not in agents and author != "user":
            agents.append(author)
        for part in ((ev.get("content") or {}).get("parts") or []):
            if part.get("text") and not part.get("thought"):
                reply.append(part["text"])
            if part.get("function_call"):
                tools.append({"agent": author, "tool": part["function_call"].get("name"),
                              "args": part["function_call"].get("args", {})})
            if part.get("function_response"):
                results.append({"tool": part["function_response"].get("name"),
                                "response": part["function_response"].get("response", {})})
    text = "".join(reply).strip()
    if "MODEL_UNAVAILABLE" in errors:  # the agents' model failed every retry; text is the polite notice
        raise HTTPException(503, text or "The assistant is busy right now. Please try again in a minute.",
                            headers={"Retry-After": "30"})
    if not text:
        raise HTTPException(502, f"the assistant returned no answer{f' ({errors[0]})' if errors else ''}")
    return {"session_id": session_id, "reply": text, "agents": agents, "tool_calls": tools, "tool_results": results}
