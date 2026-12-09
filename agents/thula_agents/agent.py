"""The agent graph: one orchestrator with ten specialist sub-agents (11 agents, project doc §5.3), under a
deterministic entry router.

ADK loads `root_agent` from this module (agents_dir/thula_agents/agent.py) both for the local runner and for
`adk api_server` inside the Agent Engine image, so the same graph runs in-process and on Agent Engine.

Routing: the API writes the assistant a page asked for (`entry_agent`) into session state when it opens the
session. The router runs that specialist directly, with no model call spent on routing and no chance for the model
to pick another assistant. Only the open chat (`entry_agent` = "orchestrator") is routed by the LLM orchestrator.
Either way every specialist's role guard still runs.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import AsyncGenerator, ClassVar

import httpx
from google.adk.agents import BaseAgent, LlmAgent
from google.adk.events import Event
from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.genai import errors as genai_errors
from google.genai import types

from thula_agents import guards, prompts
from thula_agents.api_client import ROLE_KEY
from thula_agents.settings import agent_settings
from thula_agents.tools import toolsets

# Session-scoped (no "user:" prefix): one session serves one assistant. Written by the API, never by a tool.
ENTRY_KEY = "entry_agent"

SPECIALISTS: dict[str, tuple[str, str]] = {
    # name: (description used for routing, instruction)
    "sahaya": ("Teacher assistant: policy questions with citations, applications, status, letters, appeal drafts.",
               prompts.SAHAYA),
    "policy_compiler": ("Turns a circular into cited draft rules for officer approval.", prompts.POLICY_COMPILER),
    "intake": ("Turns forms, scans and voice notes into structured, redacted requests.", prompts.INTAKE),
    "planner": ("Runs the CP-SAT placement engine and reports plans and replacement chains.", prompts.PLANNER),
    "explainer": ("Explains one person's placement, the deciding rules and what would have changed it.",
                  prompts.EXPLAINER),
    "auditor": ("Checks letters and rules against the plan and the source text; blocks mismatches.", prompts.AUDITOR),
    "sandbox": ("Policy lab: tests a proposed rule change in a sandbox and compares results.", prompts.SANDBOX),
    "appeals": ("Simulates granting an appeal and shows the knock-on effects.", prompts.APPEALS),
    "fairness": ("Equity report for a plan by medium, zone and gender.", prompts.FAIRNESS),
    "ask_thula": ("Answers officers' data questions with read-only SQL over allowlisted views.", prompts.ASK_THULA),
}


log = logging.getLogger("thula.agents")

MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"  # Event.error_code the API turns into HTTP 503 + Retry-After
BUSY = {
    "en": "The assistant is busy right now. Please try again in a minute.",
    "si": "සහායකයා මේ මොහොතේ කාර්යබහුලයි. කරුණාකර විනාඩියකින් නැවත උත්සාහ කරන්න.",
    "ta": "உதவியாளர் இப்போது பணிச்சுமையில் உள்ளது. தயவுசெய்து ஒரு நிமிடத்தில் மீண்டும் முயற்சிக்கவும்.",
}


def model_unavailable(e: BaseException) -> bool:
    """Capacity failures of the model service (after every retry): 429, 5xx, timeouts. Anything else, such as a 400
    from a malformed request, is a bug and must surface."""
    if isinstance(e, genai_errors.APIError):
        return e.code == 429 or (e.code or 0) >= 500
    return isinstance(e, (httpx.TimeoutException, asyncio.TimeoutError))


class FallbackGemini(BaseLlm):
    """Primary Gemini model; when it is out of capacity (429, 5xx, timeout) before answering, the fallback model
    answers the same request. Bugs (e.g. a 400) are not retried on another model."""

    primary: BaseLlm
    fallback: BaseLlm
    # After a capacity failure the primary is skipped for this long (shared by every agent in the process): a turn
    # makes several model calls, and each would otherwise wait out the primary's timeout first.
    breaker_s: float = 120.0
    _open_until: ClassVar[float] = 0.0

    async def generate_content_async(self, llm_request, stream: bool = False):
        if time.monotonic() < FallbackGemini._open_until:
            async for r in self._from_fallback(llm_request, stream):
                yield r
            return
        started = False
        try:
            async for r in self.primary.generate_content_async(llm_request, stream):
                started = True
                yield r
            return
        except Exception as e:
            if started or not model_unavailable(e):
                raise
            FallbackGemini._open_until = time.monotonic() + self.breaker_s
            log.warning("primary model %s unavailable (%s); answering with %s for %.0f s", self.primary.model,
                        getattr(e, "code", type(e).__name__), self.fallback.model, self.breaker_s)
        async for r in self._from_fallback(llm_request, stream):
            yield r

    async def _from_fallback(self, llm_request, stream: bool):
        request = llm_request.model_copy(deep=True)
        request.model = self.fallback.model
        async for r in self.fallback.generate_content_async(request, stream):
            yield r


class EntryRouter(BaseAgent):
    """Runs the assistant named in session state; falls back to the LLM orchestrator for the open chat."""

    async def _run_async_impl(self, ctx) -> AsyncGenerator[Event, None]:
        orchestrator = self.sub_agents[0]
        state = ctx.session.state
        target = state.get(ENTRY_KEY) or "orchestrator"
        agent = orchestrator if target == "orchestrator" else orchestrator.find_sub_agent(target)
        if agent is None or (target != "orchestrator" and target not in guards.allowed_agents(state.get(ROLE_KEY))):
            yield Event(author=self.name, invocation_id=ctx.invocation_id,
                        content=types.Content(role="model", parts=[types.Part(
                            text="This assistant is not available for your role. Please contact your zonal office.")]))
            return
        try:
            async for event in agent.run_async(ctx):
                yield event
        except Exception as e:  # every retry failed (see RETRY): say so instead of an empty reply
            if not model_unavailable(e):
                raise
            log.warning("model unavailable for %s: %s %s", target, type(e).__name__, getattr(e, "code", ""))
            lang = state.get("user:language") if state.get("user:language") in BUSY else "en"
            yield Event(author=self.name, invocation_id=ctx.invocation_id, error_code=MODEL_UNAVAILABLE,
                        error_message=type(e).__name__,
                        content=types.Content(role="model", parts=[types.Part(text=BUSY[lang])]))


def build_root_agent(model: str | None = None) -> EntryRouter:
    return EntryRouter(name="thula", description="Entry router for the Thula assistants.",
                       sub_agents=[build_orchestrator(model)])


# Gemini latency from this project is heavy-tailed (gemini-3.8-flash, 12 Sahaya-sized calls per setting, 9 Dec 2026):
# median ~4.7 s with default or LOW thinking, but calls over 15 s were 4/12 by default (max 47 s) and 1/12 at LOW
# (max 35 s); a two-call Sahaya turn took 74 s. So thinking is LOW, and each attempt gives up after 25 s and is retried:
# the slow tail is the service, and a fresh attempt is usually fast.
# Later the same evening one model was congested on its own (gemini-3.8-flash median 67 s, gemini-3.5-flash 1.9 s,
# 6 calls each, same minute), which no retry fixes: the primary gets one 20 s attempt, then the fallback model answers.
THINKING = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
ATTEMPT_TIMEOUT_MS = 25_000
RETRY = types.HttpRetryOptions(attempts=3, initial_delay=0.5, max_delay=2.0)
PRIMARY_TIMEOUT_MS = 20_000
PRIMARY_RETRY = types.HttpRetryOptions(attempts=1)


def gemini(name: str, *, timeout_ms: int = ATTEMPT_TIMEOUT_MS, retry: types.HttpRetryOptions = RETRY) -> Gemini:
    """The model with an explicit Vertex AI location (settings.gemini_location), whatever region the runtime is in."""
    s = agent_settings()
    return Gemini(model=name, client_kwargs={
        "vertexai": True, "project": s.project, "location": s.gemini_location,
        "http_options": types.HttpOptions(timeout=timeout_ms, retry_options=retry)})


def agent_model(name: str) -> BaseLlm:
    """The primary model, with the configured fallback model behind it (none when THULA_MODEL_FALLBACK is "")."""
    fb = agent_settings().fallback_model
    if not fb or fb == name:
        return gemini(name)
    return FallbackGemini(model=name, primary=gemini(name, timeout_ms=PRIMARY_TIMEOUT_MS, retry=PRIMARY_RETRY),
                          fallback=gemini(fb))


def build_orchestrator(model=None) -> LlmAgent:
    model = model or agent_settings().model
    if isinstance(model, str):
        model = agent_model(model)
    tools = toolsets()
    gen = types.GenerateContentConfig(temperature=0.1, thinking_config=THINKING)
    subs = []
    for name, (desc, instruction) in SPECIALISTS.items():
        before_agent = [guards.role_guard]
        after_agent = []
        if name == "sahaya":
            before_agent.append(guards.sahaya_recall)
            after_agent.append(guards.sahaya_remember)
        subs.append(LlmAgent(
            name=name,
            model=model,
            description=desc,
            instruction=instruction,
            tools=list(tools[name]),
            generate_content_config=gen,
            before_agent_callback=before_agent,
            after_agent_callback=after_agent or None,
            before_model_callback=guards.armor_before_model,
            after_model_callback=guards.armor_after_model,
            disallow_transfer_to_peers=True,
            # The EntryRouter pins a session to one assistant: no hand-back to the orchestrator, which could then
            # pick a different one. (Open chat is unaffected: the router starts at the orchestrator every turn.)
            disallow_transfer_to_parent=True,
        ))
    return LlmAgent(
        name="orchestrator",
        model=model,
        description="Routes each message to the right Thula assistant for the signed-in role.",
        instruction=prompts.ORCHESTRATOR,
        sub_agents=subs,
        generate_content_config=gen,
        before_agent_callback=guards.role_guard,
        before_model_callback=guards.armor_before_model,
        after_model_callback=guards.armor_after_model,
    )


root_agent = build_root_agent()
