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

from typing import AsyncGenerator

from google.adk.agents import BaseAgent, LlmAgent
from google.adk.events import Event
from google.adk.models.google_llm import Gemini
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
        async for event in agent.run_async(ctx):
            yield event


def build_root_agent(model: str | None = None) -> EntryRouter:
    return EntryRouter(name="thula", description="Entry router for the Thula assistants.",
                       sub_agents=[build_orchestrator(model)])


def gemini(name: str) -> Gemini:
    """The model with an explicit Vertex AI location (settings.gemini_location), whatever region the runtime is in."""
    s = agent_settings()
    return Gemini(model=name, client_kwargs={"vertexai": True, "project": s.project, "location": s.gemini_location})


def build_orchestrator(model=None) -> LlmAgent:
    model = model or agent_settings().model
    if isinstance(model, str):
        model = gemini(model)
    tools = toolsets()
    gen = types.GenerateContentConfig(temperature=0.1)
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
