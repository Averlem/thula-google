"""Local chat runner (ADK InMemoryRunner) so the API can serve the assistants without Agent Engine.

Identity (role, teacher/school id, language) is written into session state by the caller (the API, after it
has authenticated the user); the model never sets it. `agent` selects the entry point: "orchestrator" (routes
by role) or a specialist name such as "sahaya" or "ask_thula".
"""

from __future__ import annotations

import asyncio
from typing import Any

from google.adk.runners import InMemoryRunner
from google.genai import types

from thula_agents.agent import build_root_agent
from thula_agents.api_client import ROLE_KEY, SCHOOL_KEY, TEACHER_KEY
from thula_agents.guards import allowed_agents

APP_NAME = "thula_agents"
_runners: dict[str, InMemoryRunner] = {}


def _entry(agent: str):
    root = build_root_agent()
    if agent == "orchestrator":
        return root
    for sub in root.sub_agents:
        if sub.name == agent:
            sub.parent_agent = None
            return sub
    raise KeyError(f"unknown agent {agent}")


def runner_for(agent: str = "orchestrator") -> InMemoryRunner:
    if agent not in _runners:
        _runners[agent] = InMemoryRunner(agent=_entry(agent), app_name=APP_NAME)
    return _runners[agent]


def session_state(role: str, teacher_id: str | None = None, school_id: str | None = None,
                  language: str = "en") -> dict[str, Any]:
    st: dict[str, Any] = {ROLE_KEY: role, "user:language": language}
    if teacher_id:
        st[TEACHER_KEY] = teacher_id
    if school_id:
        st[SCHOOL_KEY] = school_id
    return st


async def chat(message: str, *, user_id: str, session_id: str, role: str, agent: str = "orchestrator",
               teacher_id: str | None = None, school_id: str | None = None, language: str = "en") -> dict[str, Any]:
    if agent != "orchestrator" and agent not in allowed_agents(role):
        return {"error": True, "status": 403, "detail": f"{agent} is not available for role {role}"}
    r = runner_for(agent)
    svc = r.session_service
    sess = await svc.get_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
    if sess is None:
        await svc.create_session(app_name=APP_NAME, user_id=user_id, session_id=session_id,
                                 state=session_state(role, teacher_id, school_id, language))
    msg = types.Content(role="user", parts=[types.Part(text=message)])
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    authors: list[str] = []
    async for ev in r.run_async(user_id=user_id, session_id=session_id, new_message=msg):
        if ev.author and ev.author not in authors and ev.author != "user":
            authors.append(ev.author)
        for fc in ev.get_function_calls() or []:
            tool_calls.append({"agent": ev.author, "tool": fc.name, "args": dict(fc.args or {})})
        for fr in ev.get_function_responses() or []:
            tool_results.append({"tool": fr.name, "response": fr.response})
        if ev.is_final_response() and ev.content and ev.content.parts:
            text_parts.extend(p.text for p in ev.content.parts if getattr(p, "text", None))
    return {"session_id": session_id, "reply": "\n".join(text_parts).strip(), "agents": authors, "tool_calls": tool_calls,
            "tool_results": tool_results}


def chat_sync(message: str, **kw: Any) -> dict[str, Any]:
    return asyncio.run(chat(message, **kw))
