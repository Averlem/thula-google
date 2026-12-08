"""Thula ADK agents. `root_agent` is what ADK's loader and the Agent Engine image serve."""

from thula_agents import agent  # noqa: F401  (ADK loader convention: agents_dir/thula_agents/agent.py)
from thula_agents.agent import root_agent  # noqa: F401
