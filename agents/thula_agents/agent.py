"""The agent graph: one orchestrator with ten specialist sub-agents (11 agents, project doc §5.3).

ADK loads `root_agent` from this module (agents_dir/thula_agents/agent.py) both for the local runner and for
`adk api_server` inside the Agent Engine image.
"""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.genai import types

from thula_agents import guards, prompts
from thula_agents.settings import agent_settings
from thula_agents.tools import toolsets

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


def build_root_agent(model: str | None = None) -> LlmAgent:
    model = model or agent_settings().model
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
