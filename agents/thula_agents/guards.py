"""Callbacks: role-based access, Model Armor screening, and case-fact-only memory.

- Role guard (before_agent_callback): a sub-agent refuses to run for a role it is not allowed to serve.
  Routing by role is deterministic and enforced here, not left to the model.
- Model Armor (before/after_model_callback): when THULA_MODEL_ARMOR_TEMPLATE is set, user prompts and model
  responses are sanitised through the Model Armor REST API
  (POST https://modelarmor.{loc}.rep.googleapis.com/v1/projects/{p}/locations/{loc}/templates/{t}:sanitizeUserPrompt
   and :sanitizeModelResponse; a match is sanitizationResult.filterMatchState == "MATCH_FOUND").
- Memory (Sahaya after_agent_callback): only case facts built by code from tool results are written to
  Memory Bank (never free text from the conversation), and they pass a sensitive-content filter first.
  Recall uses before_agent_callback + search_memory, so no extra tool is added to Sahaya's allowlist.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from google.genai import types

from thula_agents.api_client import ROLE_KEY, TEACHER_KEY
from thula_agents.settings import agent_settings

log = logging.getLogger("thula.agents")

# Which agents each role may use (project doc §3.1 views; §5.3 "role-based permissions per user type").
ROLE_AGENTS: dict[str, frozenset[str]] = {
    "teacher": frozenset({"sahaya"}),
    "principal": frozenset({"sahaya", "intake"}),
    "board": frozenset({"policy_compiler", "intake", "planner", "explainer", "auditor", "appeals", "fairness", "ask_thula"}),
    "ministry": frozenset({"sandbox", "fairness", "ask_thula", "planner"}),
    "admin": frozenset({"sahaya", "policy_compiler", "intake", "planner", "explainer", "auditor", "sandbox", "appeals",
                        "fairness", "ask_thula"}),
    "public": frozenset(),
}


def allowed_agents(role: str | None) -> frozenset[str]:
    return ROLE_AGENTS.get(role or "public", frozenset())


def _text(msg: str) -> types.Content:
    return types.Content(role="model", parts=[types.Part(text=msg)])


def role_guard(callback_context) -> types.Content | None:
    role = callback_context.state.get(ROLE_KEY)
    name = callback_context.agent_name
    if name == "orchestrator":
        return None
    if name not in allowed_agents(role):
        log.warning("role guard: role=%s blocked from agent=%s", role, name)
        return _text("This assistant is not available for your role. Please contact your zonal office.")
    return None


# ----------------------------------------------------------------------------- Model Armor

_armor_session = None


def _armor(kind: str, text: str) -> dict[str, Any] | None:
    s = agent_settings()
    if not s.model_armor_template or not text.strip():
        return None
    global _armor_session
    if _armor_session is None:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        _armor_session = AuthorizedSession(creds)
    loc = s.model_armor_location
    url = (f"https://modelarmor.{loc}.rep.googleapis.com/v1/projects/{s.project}/locations/{loc}"
           f"/templates/{s.model_armor_template}:{kind}")
    body = {"userPromptData": {"text": text}} if kind == "sanitizeUserPrompt" else {"modelResponseData": {"text": text}}
    try:
        r = _armor_session.post(url, json=body, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001 - fail closed below
        log.error("model armor %s failed: %s", kind, e)
        return {"sanitizationResult": {"filterMatchState": "ERROR"}}


def armor_blocked(result: dict[str, Any] | None) -> bool:
    if not result:
        return False
    state = result.get("sanitizationResult", {}).get("filterMatchState")
    return state in ("MATCH_FOUND", "ERROR")  # fail closed when screening is configured but unavailable


def _last_user_text(llm_request) -> str:
    for c in reversed(llm_request.contents or []):
        if c.role == "user":
            return " ".join(p.text for p in (c.parts or []) if getattr(p, "text", None))
    return ""


def armor_before_model(callback_context, llm_request):
    from google.adk.models import LlmResponse

    if armor_blocked(_armor("sanitizeUserPrompt", _last_user_text(llm_request))):
        return LlmResponse(content=_text("I can't help with that request. If you need help with a transfer, "
                                         "please ask about your application or the transfer rules."))
    return None


def armor_after_model(callback_context, llm_response):
    from google.adk.models import LlmResponse

    if llm_response.content is None or llm_response.partial:
        return None
    text = " ".join(p.text for p in (llm_response.content.parts or []) if getattr(p, "text", None))
    if armor_blocked(_armor("sanitizeModelResponse", text)):
        return LlmResponse(content=_text("I can't share that answer. A human officer can help you; ask me to "
                                         "connect you with your zonal office."))
    return None


# ----------------------------------------------------------------------------- Memory Bank: case facts only

_SENSITIVE = re.compile(
    r"\b\d{9}[vVxX]\b|\b\d{12}\b"  # NIC (old / new)
    r"|\b0\d{9}\b|\+94\d{9}"  # phone numbers
    r"|medical|illness|disease|pregnan|cancer|surgery|disab|diagnos|hospital|divorce|spouse|husband|wife|religio|caste"
    r"|රෝග|ගැබ්|වෛද්‍ය|நோய்|கர்ப்ப|மருத்துவ",
    re.IGNORECASE,
)

CASE_FACT_KEYS = ("teacher_id", "current_school_id", "request_status", "preferred_schools", "language", "plan_outcome")


def case_fact_text(facts: dict[str, Any]) -> str | None:
    """Render allowed case facts as one memory line, or None if anything sensitive slipped in."""
    kept = {k: facts[k] for k in CASE_FACT_KEYS if facts.get(k) not in (None, "", [])}
    if not kept:
        return None
    line = "; ".join(f"{k}={','.join(v) if isinstance(v, list) else v}" for k, v in kept.items())
    return None if _SENSITIVE.search(line) else line


async def sahaya_recall(callback_context) -> types.Content | None:
    """Load this teacher's remembered case facts into session state before Sahaya runs."""
    if callback_context.state.get("temp:case_memory_loaded"):
        return None
    callback_context.state["temp:case_memory_loaded"] = True
    try:
        res = await callback_context.search_memory("transfer case facts")
    except (ValueError, NotImplementedError):
        return None
    lines = []
    for m in getattr(res, "memories", [])[:5]:
        for p in (m.content.parts or []):
            if getattr(p, "text", None) and not _SENSITIVE.search(p.text):
                lines.append(p.text)
    callback_context.state["temp:case_memory"] = "\n".join(lines)
    return None


async def sahaya_remember(callback_context) -> types.Content | None:
    """After Sahaya's turn, write case facts (from tool results kept in state) to Memory Bank."""
    facts = dict(callback_context.state.get("case_facts") or {})
    facts.setdefault("teacher_id", callback_context.state.get(TEACHER_KEY))
    line = case_fact_text(facts)
    if not line:
        return None
    from google.adk.memory.memory_entry import MemoryEntry

    # The id comes from the content: the same facts again are refused by Memory Bank as a duplicate (seen live: one
    # memory per turn), while changed facts (e.g. a request now submitted) are a new memory.
    memory_id = memory_id_for(line)
    try:
        await callback_context.add_memory(memories=[MemoryEntry(
            id=memory_id, content=types.Content(role="user", parts=[types.Part(text=line)]))])
    except Exception as e:  # noqa: BLE001 - memory is best effort: never fail the teacher's answer over it
        if getattr(e, "code", None) == 409 or "ALREADY_EXISTS" in str(e):
            return None
        log.warning("memory not stored: %s", type(e).__name__)
    return None


def memory_id_for(line: str) -> str:
    import hashlib

    return "cf" + hashlib.sha256(line.encode("utf-8")).hexdigest()[:30]
