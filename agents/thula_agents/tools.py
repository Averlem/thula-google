"""Agent tools: thin calls to the Thula API. Tool names follow project doc §5.3 exactly.

Several agents have a tool with the same name but a different job ("solve" for Planner, Sandbox and Appeals;
"intake" for Sahaya and Appeals). Each gets its own function, renamed to the §5.3 name, so every agent's
allowlist is exactly its row in §5.3.

Endpoints owned by other parts of the API and not yet in docs/api.md are marked REQUESTED.
"""

from __future__ import annotations

from typing import Any, Callable

from google.adk.tools import FunctionTool, ToolContext

from thula_agents.api_client import TEACHER_KEY, call, identity, safe
from thula_agents.settings import agent_settings

LANGS = ("si", "ta", "en")


def _named(name: str, fn: Callable[..., Any]) -> FunctionTool:
    fn.__name__ = name
    fn.__qualname__ = name
    return FunctionTool(safe(fn))


def _state(ctx: ToolContext | None) -> dict[str, Any]:
    if ctx is None:
        return {}
    st = ctx.state
    return st.to_dict() if hasattr(st, "to_dict") else dict(st)  # ADK State is not a plain Mapping


def _me(ctx: ToolContext | None) -> str | None:
    return _state(ctx).get(TEACHER_KEY)


def _remember(ctx: ToolContext | None, **facts: Any) -> None:
    """Keep case facts (structured, from tool results) for Sahaya's memory callback. Never free text."""
    if ctx is None:
        return
    cur = dict(ctx.state.get("case_facts") or {})
    cur.update({k: v for k, v in facts.items() if v not in (None, "", [])})
    ctx.state["case_facts"] = cur


# ----------------------------------------------------------------------------- Sahaya


def _archive_search(query: str, language: str = "en", tool_context: ToolContext | None = None) -> dict:
    """Search the circular archive (Vertex AI Search) for policy answers with citations.

    Args:
      query: The teacher's question, in their own words.
      language: si, ta or en.
    Returns: {answer, citations:[{document, clause, page, uri, snippet}]}. Quote only what is returned.
    """
    return call("GET", "/search/archive", _state(tool_context), params={"q": query, "language": language})


def _sahaya_intake(text: str, language: str = "en", confirmed: bool = False,
                   request: dict | None = None, tool_context: ToolContext | None = None) -> dict:
    """Turn the teacher's words into a transfer application, or submit one they have confirmed.

    Call first with confirmed=false and the teacher's text: you get a structured draft (preferred schools,
    reason category) to read back field by field. Only after the teacher confirms every field, call again with
    confirmed=true and the confirmed `request` object to submit it.
    Args:
      text: What the teacher said or typed.
      language: si, ta or en.
      confirmed: True only after the teacher confirmed every field.
      request: The confirmed draft (required when confirmed is true).
    """
    st = _state(tool_context)
    if not confirmed:
        return call("POST", "/intake/text", st, json={"text": text, "language": language, "teacher_id": _me(tool_context)})
    if not request:
        return {"error": True, "detail": "confirmed=true needs the confirmed request object"}
    body = dict(request, teacher_id=_me(tool_context), source="chat", language=language)
    res = call("POST", "/requests", st, json=body)
    _remember(tool_context, request_status="submitted", language=language,
              preferred_schools=list(request.get("preferred_schools") or []))
    return res


def _my_status(tool_context: ToolContext | None = None) -> dict:
    """The signed-in teacher's own case: current school, request and its status, and any decision letter."""
    st = _state(tool_context)
    tid = _me(tool_context)
    if not tid:
        return {"error": True, "detail": "no teacher is signed in"}
    out = {"teacher": call("GET", f"/teachers/{tid}", st)}
    t = out["teacher"] if isinstance(out["teacher"], dict) else {}
    req = t.get("request") or {}
    _remember(tool_context, current_school_id=t.get("school_id") or (t.get("post_id") or "").split("|")[0] or None,
              request_status=req.get("status") or ("on file" if req else "none"),
              preferred_schools=list(req.get("preferred_schools") or []))
    try:
        out["letter"] = call("GET", f"/letters/{tid}", st)
    except Exception:  # noqa: BLE001 - no letter yet is normal
        out["letter"] = None
    return out


def _letter_tts(language: str = "en", tool_context: ToolContext | None = None) -> dict:
    """Get the audio of the teacher's decision letter so the app can play it aloud.

    Args:
      language: si, ta or en.
    Returns: {audio_url} for the app's player (Gemini-TTS; Sinhala voice is in preview).
    """
    tid = _me(tool_context)
    if not tid:
        return {"error": True, "detail": "no teacher is signed in"}
    return {"audio_url": f"{agent_settings().api_url}/letters/{tid}/audio?lang={language}", "language": language}


# ----------------------------------------------------------------------------- Policy Compiler


def _clause_search(query: str, language: str = "en", circular: str | None = None,
                   tool_context: ToolContext | None = None) -> dict:
    """Find the exact clauses (with page and layout box) that support a rule.

    Args:
      query: What the rule is about, e.g. "minimum years in a difficult school".
      language: si, ta or en.
      circular: Optional circular number filter, e.g. "20/2007".
    """
    return call("GET", "/search/clauses", _state(tool_context), params={"q": query, "language": language, "circular_id": circular})


def _schema_validate(rule: dict, tool_context: ToolContext | None = None) -> dict:
    """Validate one draft rule against the Thula rule JSON Schema. Returns {valid, errors[]}. REQUESTED endpoint."""
    return call("POST", "/compiler/validate", _state(tool_context), json={"rule": rule})


def _run_rule_tests(rule_id: str, rulebook_id: str | None = None, tool_context: ToolContext | None = None) -> dict:
    """Run a rule's embedded test cases. Returns each case with expected vs actual."""
    rid = rulebook_id or agent_settings().default_rulebook
    return call("GET", f"/rulebooks/{rid}/rules/{rule_id}/tests", _state(tool_context))


# ----------------------------------------------------------------------------- Intake


def _docai_ocr(upload_uri: str, language: str = "en", tool_context: ToolContext | None = None) -> dict:
    """OCR a scanned form or circular (Document AI) already uploaded to the uploads bucket. REQUESTED endpoint."""
    return call("POST", "/intake/ocr", _state(tool_context), json={"uri": upload_uri, "language": language})


def _stt(upload_uri: str, language: str = "si", tool_context: ToolContext | None = None) -> dict:
    """Transcribe an uploaded voice note (Speech-to-Text, Chirp). REQUESTED endpoint."""
    return call("POST", "/intake/stt", _state(tool_context), json={"uri": upload_uri, "language": language})


def _gemma_guard(text: str, tool_context: ToolContext | None = None) -> dict:
    """Redact personal data and classify the reason category (Gemma guard). REQUESTED endpoint.

    Returns {redacted_text, reason_category, pii_found}. Never repeat the unredacted text.
    """
    return call("POST", "/intake/guard", _state(tool_context), json={"text": text})


def _school_lookup(name: str, zone: str | None = None, tool_context: ToolContext | None = None) -> dict:
    """Find schools in the district by (partial) name, optionally within a zone. Returns up to 5 matches."""
    d = call("GET", "/district", _state(tool_context))
    q = name.strip().lower()
    hits = [s for s in d.get("schools", [])
            if q in str(s.get("name", "")).lower() and (not zone or str(s.get("zone", "")).lower() == zone.lower())]
    hits.sort(key=lambda s: (not str(s["name"]).lower().startswith(q), len(str(s["name"]))))
    return {"matches": [{k: s.get(k) for k in ("id", "name", "zone", "school_class")} for s in hits[:5]]}


# ----------------------------------------------------------------------------- Planner


def _build_model(rulebook_id: str | None = None, scenario: dict | None = None,
                 tool_context: ToolContext | None = None) -> dict:
    """Prepare a planning run: which approved rulebook and which scenario settings. Does not solve anything."""
    spec = {"rulebook_id": rulebook_id or agent_settings().default_rulebook, "scenario": scenario or {}}
    if tool_context is not None:
        tool_context.state["temp:plan_spec"] = spec
    return {"prepared": spec}


def _planner_solve(tool_context: ToolContext | None = None) -> dict:
    """Run the CP-SAT placement engine on the prepared model. The allocation always comes from the solver."""
    st = _state(tool_context)
    spec = st.get("temp:plan_spec") or {"rulebook_id": agent_settings().default_rulebook, "scenario": {}}
    plan = call("POST", "/plans", st, json=spec)
    if tool_context is not None and isinstance(plan, dict) and plan.get("plan_id"):
        tool_context.state["last_plan_id"] = plan["plan_id"]
    return plan


def _extract_chains(plan_id: str, min_released: int = 1, tool_context: ToolContext | None = None) -> dict:
    """Replacement chains of a plan (recruit fills A's post, A moves to B's school, B goes home)."""
    chains = call("GET", f"/plans/{plan_id}/chains", _state(tool_context), params={"min_released": min_released})
    return {"count": len(chains) if isinstance(chains, list) else None, "chains": chains[:20] if isinstance(chains, list) else chains}


def _results(plan_id: str, tool_context: ToolContext | None = None) -> dict:
    """Plan summary: stage values and metrics before / baseline / Thula."""
    return call("GET", f"/plans/{plan_id}", _state(tool_context))


# ----------------------------------------------------------------------------- Explainer


def _counterfactual(plan_id: str, teacher_id: str, school_id: str | None = None,
                    tool_context: ToolContext | None = None) -> dict:
    """Why a teacher did not get a school (default: first choice): the rule that ruled it out, or the computed cost."""
    return call("GET", f"/plans/{plan_id}/why-not/{teacher_id}", _state(tool_context), params={"school_id": school_id})


def _rule_lookup(rule_id: str, rulebook_id: str | None = None, tool_context: ToolContext | None = None) -> dict:
    """The approved rule with its clause, page and verbatim quote."""
    rid = rulebook_id or agent_settings().default_rulebook
    rb = call("GET", f"/rulebooks/{rid}", _state(tool_context))
    for r in rb.get("rules", []):
        if r.get("rule_id") == rule_id:
            return r
    return {"error": True, "detail": f"rule {rule_id} not in {rid}"}


def _glossary(term: str, language: str, tool_context: ToolContext | None = None) -> dict:
    """The official term for a word in Sinhala or Tamil (Cloud Translation glossary). REQUESTED endpoint."""
    return call("GET", "/letters/glossary", _state(tool_context), params={"term": term, "lang": language})


# ----------------------------------------------------------------------------- Auditor


def _plan_lookup(plan_id: str, person_id: str, tool_context: ToolContext | None = None) -> dict:
    """The plan's own record for one person: from/to school, granted, rank, chain, ruled-out moves."""
    items = call("GET", f"/plans/{plan_id}/items", _state(tool_context), params={"person_id": person_id})
    return {"items": items}


def _quote_check(rule_id: str, rulebook_id: str | None = None, tool_context: ToolContext | None = None) -> dict:
    """Check a rule's quote word for word against the OCR text of its source page. REQUESTED endpoint."""
    rid = rulebook_id or agent_settings().default_rulebook
    return call("POST", "/compiler/quote-check", _state(tool_context), json={"rulebook_id": rid, "rule_id": rule_id})


def _back_translate(text: str, source_language: str, tool_context: ToolContext | None = None) -> dict:
    """Translate a letter back to English (Cloud Translation) for a second check. REQUESTED endpoint."""
    return call("POST", "/letters/back-translate", _state(tool_context), json={"text": text, "language": source_language})


# ----------------------------------------------------------------------------- Sandbox (policy lab)


def _edit_scenario(base_plan_id: str, label: str, overrides: dict | None = None, scenario: dict | None = None,
                   tool_context: ToolContext | None = None) -> dict:
    """Write a proposed rule change as a sandbox scenario (not applied anywhere until formally approved).

    Args:
      base_plan_id: The plan to compare against.
      label: Short name, e.g. "40 km in remote zones".
      overrides: Policy fields to change, e.g. {"distance_max_km": 40, "distance_zone_overrides": {"Hatton": 40}}.
      scenario: Scenario weights to change, e.g. {"coverage_floor": {"Hatton|ta": 0.9}}.
    """
    spec = {"base_plan_id": base_plan_id, "label": label, "overrides": overrides or {}, "scenario": scenario or {}}
    if tool_context is not None:
        tool_context.state["temp:scenario_spec"] = spec
    return {"sandbox_scenario": spec, "note": "sandbox only; nothing changes until formally approved"}


def _sandbox_solve(tool_context: ToolContext | None = None) -> dict:
    """Re-plan under the edited sandbox scenario."""
    st = _state(tool_context)
    spec = st.get("temp:scenario_spec")
    if not spec:
        return {"error": True, "detail": "call edit_scenario first"}
    res = call("POST", "/scenarios", st, json=spec)
    if tool_context is not None and isinstance(res, dict) and res.get("scenario_id"):
        tool_context.state["last_scenario_id"] = res["scenario_id"]
    return res


def _compare(scenario_id: str, tool_context: ToolContext | None = None) -> dict:
    """Side-by-side comparison of a sandbox scenario with its base plan."""
    return call("GET", f"/scenarios/{scenario_id}", _state(tool_context))


# ----------------------------------------------------------------------------- Appeals


def _appeals_intake(appeal_text: str, teacher_id: str, language: str = "en",
                    tool_context: ToolContext | None = None) -> dict:
    """Structure an appeal (which school the teacher asks for, and on what grounds)."""
    return call("POST", "/intake/text", _state(tool_context),
                json={"text": appeal_text, "language": language, "teacher_id": teacher_id, "kind": "appeal"})


def _force_assignment(plan_id: str, teacher_id: str, school_id: str, tool_context: ToolContext | None = None) -> dict:
    """Mark the move the appeal asks for, to be simulated by solve. Changes nothing in the plan."""
    spec = {"plan_id": plan_id, "teacher_id": teacher_id, "school_id": school_id}
    if tool_context is not None:
        tool_context.state["temp:appeal_spec"] = spec
    return {"forced": spec}


def _appeals_solve(tool_context: ToolContext | None = None) -> dict:
    """Re-solve with the appealed move forced and report the knock-on effects. Recommends only; the Board decides."""
    spec = _state(tool_context).get("temp:appeal_spec")
    if not spec:
        return {"error": True, "detail": "call force_assignment first"}
    return call("POST", f"/plans/{spec['plan_id']}/appeals/simulate", _state(tool_context),
                json={"teacher_id": spec["teacher_id"], "school_id": spec["school_id"]})


# ----------------------------------------------------------------------------- Fairness / Ask Thula


def _metrics(plan_id: str, tool_context: ToolContext | None = None) -> dict:
    """Equity report for a plan: fill and grant rates by medium, zone and gender, with disparity ratios."""
    return call("GET", f"/fairness/{plan_id}", _state(tool_context))


def _bq_query(question: str, plan_id: str | None = None, tool_context: ToolContext | None = None) -> dict:
    """Answer an officer's question from read-only, allowlisted views. Returns the table and the SQL that ran."""
    return call("POST", "/ask", _state(tool_context), json={"question": question, "plan_id": plan_id})


# ----------------------------------------------------------------------------- allowlists (§5.3)


def toolsets() -> dict[str, list[FunctionTool]]:
    return {
        "orchestrator": [],
        "sahaya": [_named("archive_search", _archive_search), _named("intake", _sahaya_intake),
                   _named("my_status", _my_status), _named("letter_tts", _letter_tts)],
        "policy_compiler": [_named("clause_search", _clause_search), _named("schema_validate", _schema_validate),
                            _named("run_rule_tests", _run_rule_tests)],
        "intake": [_named("docai_ocr", _docai_ocr), _named("stt", _stt), _named("gemma_guard", _gemma_guard),
                   _named("school_lookup", _school_lookup)],
        "planner": [_named("build_model", _build_model), _named("solve", _planner_solve),
                    _named("extract_chains", _extract_chains), _named("results", _results)],
        "explainer": [_named("counterfactual", _counterfactual), _named("rule_lookup", _rule_lookup),
                      _named("glossary", _glossary)],
        "auditor": [_named("plan_lookup", _plan_lookup), _named("quote_check", _quote_check),
                    _named("back_translate", _back_translate)],
        "sandbox": [_named("edit_scenario", _edit_scenario), _named("solve", _sandbox_solve), _named("compare", _compare)],
        "appeals": [_named("intake", _appeals_intake), _named("force_assignment", _force_assignment),
                    _named("solve", _appeals_solve)],
        "fairness": [_named("metrics", _metrics)],
        "ask_thula": [_named("bq_query", _bq_query)],
    }


SPEC_ALLOWLIST: dict[str, tuple[str, ...]] = {  # project doc §5.3, verbatim
    "orchestrator": (),
    "sahaya": ("archive_search", "intake", "my_status", "letter_tts"),
    "policy_compiler": ("clause_search", "schema_validate", "run_rule_tests"),
    "intake": ("docai_ocr", "stt", "gemma_guard", "school_lookup"),
    "planner": ("build_model", "solve", "extract_chains", "results"),
    "explainer": ("counterfactual", "rule_lookup", "glossary"),
    "auditor": ("plan_lookup", "quote_check", "back_translate"),
    "sandbox": ("edit_scenario", "solve", "compare"),
    "appeals": ("intake", "force_assignment", "solve"),
    "fairness": ("metrics",),
    "ask_thula": ("bq_query",),
}

__all__ = ["toolsets", "SPEC_ALLOWLIST", "identity", "LANGS"]
