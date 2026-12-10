"""Policy Compiler: clauses -> typed draft rules with verified, located citations.

Gemini proposes; code checks. A candidate rule survives only if it validates against rule.schema.json. Its quote is
checked against the clause text (exact after normalisation, else fuzzy >= 0.97); otherwise it is downgraded to
needs_interpretation with a note. The compiler never approves anything: approval is a human step in the Rulebook
studio (POST /rulebooks/{rid}/rules/{rule_id}/approve).
"""

from __future__ import annotations

import copy
import json
import logging
import re
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from thula.ai import get_ai, register_stub
from thula.compiler.ocr import normalise, normalise_for_match, ocr_circular
from thula.compiler.segment import segment
from thula.config import REPO, settings
from thula.rules.rulebook import schema as rule_schema
from thula.rules.rulebook import validate_rule
from thula.store import Store, get_store, now_iso

log = logging.getLogger("thula.compiler")

GOLD_PATH = REPO / "data" / "rulebooks" / "nttp-2007.gold.json"
QUOTE_THRESHOLD = 0.97
BATCH = 8
_DROP_KEYS = {"$schema", "$id", "examples", "format", "pattern", "uniqueItems", "propertyNames", "default"}

SYSTEM = """You are the Policy Compiler for Sri Lanka's teacher transfer rules.
You read numbered clauses from an official circular and turn every enforceable statement into typed rules.

Hard requirements:
- Output only rules that the clause text actually states. Never invent classes or conditions, and never present a
  number as the circular's when the text does not give it (see needs_interpretation below).
- source.quote MUST be copied verbatim from that clause's text (same words, same spelling, including the source's own
  typos). Quote the shortest span that fully supports the rule. Never paraphrase in the quote.
- source.clause and source.page must be the clause id and page given with the clause.
- One rule per distinct obligation. Several rules may come from one clause.
- If applying the rule needs any assumption (a value the text does not give, a mapping between terms, a principle
  that is not directly checkable), set status "needs_interpretation" and explain in interpretation_note.
  Otherwise status is "draft". Never output "approved".
- School classes: more_popular (= "more congenial"), popular (= "congenial"), non_popular (= "non-congenial"),
  difficult, very_difficult.
- Fill every value the quote states: an age limit ("above 50 years of age" -> age 50), a number of years, a distance. A
  params field left empty when the text gives the number is an error.
- Choose the kind by what the clause does to a transfer decision, not by how it is worded:
  eligibility_match: the receiving post must match the teacher (subject, medium, grade level).
  service_scope: which levels a transfer may cross (national/provincial schools, provinces, zones).
  distance_limit: a maximum distance for a transfer or posting.
  min_service_before_transfer / max_service_at_station: how long a teacher must or may serve in one school.
  hardship_credit: any benefit, credit or inducement earned per year of service in a class of school.
  reason_priority: precedence for some reasons for a transfer request, or evidence a reason must be proved with.
  excess_identification_order: the order in which excess teachers are identified.
  spouse_colocation: keeping spouses posted near each other.
  protected_post: a post or school that must not be left empty.
  first_appointment_school_class: which classes of school first appointments go to.
  no_involuntary_transfer: a group who must not be transferred without their request or consent.
  no_excess_creation: a placement must not create an excess of teachers.
  school_classification: the classes schools are sorted into.
  procedural: who does what and when (boards, committees, timetables, principles), with nothing a placement can be
  checked against. Strength "informational" and a one-line params.summary.
- One clause can hold several rules of different kinds; a clause that is mostly procedure can still contain an
  enforceable sentence. Write a rule for that sentence too.
- Do not fall back to "procedural" because the clause lacks a value that the kind requires (points per year, points
  per reason). Use the right kind, put a proposed value, set status "needs_interpretation", and say in
  interpretation_note which value is the compiler's proposal and not in the text, for the Board to set.
- rule_id: "<PREFIX>-<clause>-<short-slug>", letters, digits, dots and hyphens only, e.g. NTTP2007-3.2-min-service-difficult.
- applies_to.service is "Sri Lanka Teachers' Service" unless the clause says otherwise; school_scope "any" unless stated.
- Clauses with nothing rule-like produce no rules."""


# --------------------------------------------------------------------------- Gemini-compatible schema


def _resolve(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            return _resolve(copy.deepcopy(defs[node["$ref"].split("/")[-1]]), defs)
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k in _DROP_KEYS or k in ("if", "then", "allOf", "$defs"):
                continue
            out[k] = _resolve(v, defs)
        if "const" in out:
            out["enum"] = [out.pop("const")]
        if isinstance(out.get("type"), list):  # ["string","null"] -> "string"
            non_null = [t for t in out["type"] if t != "null"]
            out["type"] = non_null[0] if non_null else "string"
        if "exclusiveMinimum" in out:
            out["minimum"] = out.pop("exclusiveMinimum")
        if "enum" in out and "type" not in out:
            vals = out["enum"]
            out["type"] = "string" if all(isinstance(v, str) for v in vals) else "number"
        return out
    if isinstance(node, list):
        return [_resolve(v, defs) for v in node]
    return node


def _keyed_map(node: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    """{"propertyNames": {enum}, "additionalProperties": X} -> explicit properties per key (Gemini-friendly)."""
    keys = _resolve(node["propertyNames"], defs)["enum"]
    val = _resolve(node["additionalProperties"], defs)
    return {"type": "object", "properties": {k: copy.deepcopy(val) for k in keys}}


def _params_schema(kind: str, raw: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    for clause in raw["$defs"]["params_by_kind"]["allOf"]:
        if clause["if"]["properties"]["kind"]["const"] == kind:
            p = copy.deepcopy(clause["then"]["properties"]["params"])
            for name, prop in list(p.get("properties", {}).items()):
                if isinstance(prop, dict) and "propertyNames" in prop:
                    p["properties"][name] = _keyed_map(prop, defs)
            return _resolve(p, defs)
    return {"type": "object"}


@lru_cache(maxsize=1)
def gemini_rule_schema() -> dict[str, Any]:
    """Response schema for Gemini: {"rules": [one flat rule object]}. No if/then/const/$ref.

    One object with `kind` as an enum and the union of every kind's params (all optional), not an anyOf of one
    object per kind: Vertex AI rejects the 15-way anyOf as too complex (400 INVALID_ARGUMENT), although each
    variant alone is accepted. The strict per-kind schema is still enforced on our side (validate_rule in
    postprocess), so a rule with the wrong params for its kind is rejected, never stored.
    """
    raw = rule_schema()
    defs = raw["$defs"]
    props = raw["properties"]
    source = _resolve(defs["source"], defs)
    source["properties"].pop("bbox", None)
    source["properties"].pop("quote_verified", None)
    source["properties"].pop("document_uri", None)
    params: dict[str, Any] = {}
    for kind in defs["kind"]["enum"]:
        for name, prop in _params_schema(kind, raw, defs).get("properties", {}).items():
            # the same name with two shapes (max_km) keeps the looser one; validate_rule applies the strict one
            if name not in params or len(json.dumps(prop)) < len(json.dumps(params[name])):
                params[name] = prop
    rule = {
        "type": "object",
        "properties": {
            "rule_id": {"type": "string"},
            "kind": {"type": "string", "enum": list(defs["kind"]["enum"])},
            "title": {"type": "string"},
            "applies_to": _resolve(defs["applies_to"], defs),
            "params": {"type": "object", "properties": params,
                       "description": "only the parameters of this rule's kind (see the instructions)"},
            "strength": _resolve(props["strength"], defs),
            "weight": _resolve(props["weight"], defs),
            "source": source,
            "interpretation_note": {"type": "string"},
            "status": {"type": "string", "enum": ["draft", "needs_interpretation"]},
        },
        "required": ["rule_id", "kind", "title", "applies_to", "params", "strength", "source", "status"],
    }
    return {"type": "object", "properties": {"rules": {"type": "array", "items": rule}}, "required": ["rules"]}


# --------------------------------------------------------------------------- quote verification


def verify_quote(quote: str, clause_text: str) -> tuple[bool, float]:
    """Exact (normalised) substring, else fuzzy partial ratio. Returns (verified, score 0..1)."""
    q, t = normalise_for_match(quote), normalise_for_match(clause_text)
    if not q:
        return False, 0.0
    if q in t:
        return True, 1.0
    from rapidfuzz import fuzz

    score = fuzz.partial_ratio(q, t) / 100.0
    return score >= QUOTE_THRESHOLD, round(score, 4)


def locate_quote(quote: str, clause: dict[str, Any], ocr: dict[str, Any]) -> tuple[int, list[float] | None]:
    """Page and bbox (union of the clause lines that carry the quote's words) for highlighting."""
    pages = {pg["page"]: pg for pg in ocr["pages"]}
    qn = normalise_for_match(quote)
    hits: list[tuple[int, list[float]]] = []
    first_page = clause["page"]
    for p, i in clause.get("line_refs", []):
        ln = pages[p]["lines"][i]
        lt = normalise_for_match(ln["text"])
        if lt and _overlaps(lt, qn):
            if not hits:
                first_page = p
            if ln.get("bbox") and p == first_page:
                hits.append((p, ln["bbox"]))
    if not hits:
        return first_page, clause.get("bbox")
    bs = [b for _, b in hits]
    return first_page, [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]


def _overlaps(line: str, quote: str) -> bool:
    """Does this OCR line carry part of the quote? (longest common run >= 20 chars, or the whole shorter string)"""
    from difflib import SequenceMatcher

    m = SequenceMatcher(None, line, quote, autojunk=False).find_longest_match(0, len(line), 0, len(quote))
    return m.size >= min(20, len(line), len(quote))


# --------------------------------------------------------------------------- compile


@lru_cache(maxsize=1)
def _kind_param_names() -> dict[str, set[str]]:
    raw = rule_schema()
    defs = raw["$defs"]
    return {k: set(_params_schema(k, raw, defs).get("properties", {})) for k in defs["kind"]["enum"]}


@lru_cache(maxsize=1)
def kind_params_guide() -> str:
    """'kind: param (required), ...' lines from the strict schema: the flat Gemini schema cannot say which params
    belong to which kind, so the system prompt does."""
    raw = rule_schema()
    defs = raw["$defs"]
    lines = []
    for kind in defs["kind"]["enum"]:
        p = _params_schema(kind, raw, defs)
        req = set(p.get("required", []))
        names = [f"{n}{' (required)' if n in req else ''}" for n in p.get("properties", {})]
        lines.append(f"- {kind}: {', '.join(names) or 'no params'}")
    return "params allowed for each kind (use only these; anything else is rejected):\n" + "\n".join(lines)


def _system() -> str:
    return SYSTEM + "\n\n" + kind_params_guide()


def _prompt(prefix: str, meta: dict[str, Any], batch: list[dict[str, Any]]) -> str:
    items = [{"clause": c["clause"], "page": c["page"], "text": c["text"]} for c in batch]
    return (f"PREFIX: {prefix}\nDOCUMENT: {meta['document']}\nCIRCULAR: {meta['circular_no']}\n"
            f"LANGUAGE: {meta['language']}\n\nCLAUSES (JSON):\n{json.dumps(items, ensure_ascii=False, indent=1)}\n\n"
            "Return {\"rules\": [...]} for these clauses only.")


def _clean_id(rule_id: str, prefix: str, clause: str) -> str:
    rid = re.sub(r"[^A-Za-z0-9._-]+", "-", rule_id or "").strip("-.")
    if len(rid) < 3 or not rid[0].isalnum():
        rid = f"{prefix}-{re.sub(r'[^A-Za-z0-9.]+', '', clause)}-rule"
    return rid[:80]


def postprocess(cands: Iterable[dict[str, Any]], clauses: dict[str, dict[str, Any]], ocr: dict[str, Any],
                prefix: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Check, locate and label candidate rules. Returns (accepted drafts, rejected candidates with reasons)."""
    accepted, rejected, seen = [], [], set()
    for c in cands:
        r = copy.deepcopy(c)
        src = r.get("source") or {}
        clause = clauses.get(str(src.get("clause", "")).strip())
        if clause is None:
            rejected.append({"candidate": c, "errors": [f"cites unknown clause {src.get('clause')!r}"]})
            continue
        r["rule_id"] = _clean_id(r.get("rule_id", ""), prefix, clause["clause"])
        base, n = r["rule_id"], 2
        while r["rule_id"] in seen:
            r["rule_id"] = f"{base}-{n}"
            n += 1
        seen.add(r["rule_id"])
        quote = normalise(src.get("quote", ""))
        ok, score = verify_quote(quote, clause["text"])
        page, bbox = locate_quote(quote, clause, ocr)
        r["source"] = {"document": clause["document"], "circular_no": clause["circular_no"],
                       "language": clause["language"], "clause": clause["clause"], "page": page, "quote": quote,
                       "quote_verified": ok}
        if bbox:
            r["source"]["bbox"] = bbox
        for k in ("approved_by", "approved_at", "tests", "supersedes"):
            r.pop(k, None)
        r["version"] = 1
        if r.get("status") not in ("draft", "needs_interpretation"):
            r["status"] = "draft"
        if not ok:
            r["status"] = "needs_interpretation"
            note = f"Quote not found verbatim in clause {clause['clause']} (similarity {score:.2f}); check the citation."
            r["interpretation_note"] = (r.get("interpretation_note", "") + " " + note).strip()
        if r["status"] == "needs_interpretation" and not r.get("interpretation_note"):
            r["interpretation_note"] = "Flagged by the compiler; no reason given."
        if r.get("kind") == "procedural":
            r["strength"] = "informational"
        # The flat response schema offers every kind's params; keep only this kind's (the strict schema allows no
        # others) and say what was dropped, so the reviewer sees it.
        allowed = _kind_param_names().get(r.get("kind"))
        if allowed is not None and isinstance(r.get("params"), dict):
            extra = sorted(set(r["params"]) - allowed)
            if extra:
                r["params"] = {k: v for k, v in r["params"].items() if k in allowed}
                note = f"Compiler dropped params that {r['kind']} does not use: {', '.join(extra)}."
                r["interpretation_note"] = (r.get("interpretation_note", "") + " " + note).strip()
        if (r.get("kind") == "no_involuntary_transfer" and (r.get("params") or {}).get("condition") == "age_over"
                and "age" not in r["params"]):  # the schema cannot say "age is required for age_over"
            r["status"] = "needs_interpretation"
            note = "The age limit is missing: read it from the quoted clause."
            r["interpretation_note"] = (r.get("interpretation_note", "") + " " + note).strip()
        errs = validate_rule(r)
        if errs:
            rejected.append({"candidate": c, "errors": errs})
            continue
        accepted.append(r)
    return accepted, rejected


def compile_clauses(clauses: list[dict[str, Any]], ocr: dict[str, Any], *, prefix: str,
                    batch_size: int = BATCH) -> dict[str, Any]:
    ai = get_ai()
    meta = {"document": ocr.get("document"), "circular_no": ocr.get("circular_no"), "language": ocr.get("language")}
    by_id = {c["clause"]: c for c in clauses}
    body = [c for c in clauses if c["clause"] != "preamble"]
    cands: list[dict[str, Any]] = []
    for i in range(0, len(body), batch_size):
        batch = body[i:i + batch_size]
        out = ai.generate_json("compile_rules", _prompt(prefix, meta, batch), gemini_rule_schema(), system=_system())
        cands.extend((out or {}).get("rules", []))
    accepted, rejected = postprocess(cands, by_id, ocr, prefix)
    return {"rules": accepted, "rejected": rejected, "candidates": len(cands),
            "engine": "gemini" if ai.live else "stub (gold labels)", "model": ai.s.model_flash if ai.live else None}


# --------------------------------------------------------------------------- stub (stub mode only)


def _gold_stub(prompt: str, schema: dict[str, Any] | None) -> dict[str, Any]:
    """STUB: returns the team's gold-labelled rules for the clauses in the prompt. Not model output."""
    ids = set(re.findall(r'"clause":\s*"([^"]+)"', prompt))
    gold = json.loads(GOLD_PATH.read_text("utf-8"))["rules"]
    out = []
    for g in gold:
        if g["source"]["clause"] in ids:
            r = {k: v for k, v in copy.deepcopy(g).items() if k not in ("tests", "version", "approved_by", "approved_at")}
            out.append(r)
    return {"rules": out}


register_stub("compile_rules", _gold_stub)


# --------------------------------------------------------------------------- jobs + persistence


def _job(store: Store, job_id: str, **fields: Any) -> None:
    store.put("jobs", job_id, fields | {"updated_at": now_iso()}, merge=True)


def save_rules(store: Store, rulebook_id: str, rules: list[dict[str, Any]], *, circular_id: str, job_id: str) -> list[str]:
    """Write drafts to `rules` as {rulebook_id}:{rule_id}:v{version}. Existing rule ids get a new version."""
    keys = []
    for r in rules:
        prev = store.query("rules", [("rulebook_id", "==", rulebook_id), ("rule_id", "==", r["rule_id"])])
        if prev:
            top = max(prev, key=lambda d: d.get("version", 1))
            r = r | {"version": int(top.get("version", 1)) + 1, "supersedes": top["id"]}
        key = f"{rulebook_id}:{r['rule_id']}:v{r['version']}"
        store.put("rules", key, r | {"rulebook_id": rulebook_id, "circular_id": circular_id, "compiled_by": job_id,
                                     "created_at": now_iso()})
        keys.append(key)
    return keys


def new_job(store: Store, circular_id: str, rulebook_id: str, actor: str) -> str:
    job_id = "job-" + uuid.uuid4().hex[:12]
    _job(store, job_id, type="compile", circular_id=circular_id, rulebook_id=rulebook_id, status="queued",
         created_by=actor, created_at=now_iso())
    return job_id


def run_compile(job_id: str, *, store: Store | None = None, engine: str | None = None) -> dict[str, Any]:
    """OCR -> segment -> index clauses -> compile -> verify -> save drafts. Status is streamed to jobs/{job_id}."""
    from thula.retrieval.index import index_clauses

    store = store or get_store()
    job = store.get("jobs", job_id)
    if job is None:
        raise KeyError(job_id)
    circ = store.get("circulars", job["circular_id"])
    if circ is None:
        _job(store, job_id, status="error", error="unknown circular")
        raise KeyError(job["circular_id"])
    try:
        _job(store, job_id, status="ocr", started_at=now_iso())
        ocr = ocr_circular(Path(circ["local_path"]) if circ.get("local_path") else _download(circ),
                           language=circ["language"], circular_no=circ["circular_no"], document=circ["document"],
                           engine=engine)
        for pg in ocr["pages"]:
            store.put("circular_pages", f"{circ['id']}:{pg['page']}",
                      {"circular_id": circ["id"], **pg})
        store.put("circulars", circ["id"], {"pages": len(ocr["pages"]), "ocr_engine": ocr["engine"],
                                            "legacy_font": ocr["legacy_font"]}, merge=True)
        _job(store, job_id, status="segmenting")
        clauses = segment(ocr)
        _job(store, job_id, status="indexing", clauses=len(clauses))
        index_clauses(clauses, circular_id=circ["id"], store=store)
        _job(store, job_id, status="compiling")
        prefix = circ.get("rule_prefix") or re.sub(r"[^A-Za-z0-9]", "", f"C{circ['circular_no']}")
        res = compile_clauses(clauses, ocr, prefix=prefix)
        _job(store, job_id, status="saving")
        keys = save_rules(store, job["rulebook_id"], res["rules"], circular_id=circ["id"], job_id=job_id)
        counts = {"candidates": res["candidates"], "accepted": len(res["rules"]), "rejected": len(res["rejected"]),
                  "needs_interpretation": sum(1 for r in res["rules"] if r["status"] == "needs_interpretation"),
                  "quotes_verified": sum(1 for r in res["rules"] if r["source"].get("quote_verified"))}
        _job(store, job_id, status="done", finished_at=now_iso(), counts=counts, rule_keys=keys,
             rejected=res["rejected"][:50], engine=res["engine"], model=res["model"])
        store.audit(job.get("created_by", "system"), "compile_circular", circ["id"],
                    {"job_id": job_id, "rulebook_id": job["rulebook_id"], **counts})
        return store.get("jobs", job_id) or {}
    except Exception as e:  # noqa: BLE001 - surfaced on the job
        log.exception("compile job %s failed", job_id)
        _job(store, job_id, status="error", error=str(e), finished_at=now_iso())
        raise


def _download(circ: dict[str, Any]) -> Path:
    """Fetch a gs:// circular to a temp file for OCR."""
    import tempfile

    from google.cloud import storage

    uri = circ["gcs_uri"]
    bucket, _, name = uri[len("gs://"):].partition("/")
    tmp = Path(tempfile.mkdtemp(prefix="thula-circ-")) / "circular.pdf"
    storage.Client(project=settings().project).bucket(bucket).blob(name).download_to_filename(str(tmp))
    return tmp


def register_repo_circular(store: Store, *, language: str = "en", actor: str = "seed") -> str:
    """Register circular 20/2007 from the repo (demo seed / nightly reset), without an upload."""
    cid = f"nttp-2007-{language}"
    store.put("circulars", cid, {
        "document": "National Teacher Transfer Policy (2007)", "circular_no": "20/2007", "language": language,
        "local_path": str(REPO / "data" / "raw" / "circulars" / f"NTTP-20-2007-{language}.pdf"),
        "source_url": f"https://moe.gov.lk/wp-content/uploads/2024/08/20-2007-{language}.pdf",
        "rule_prefix": "NTTP2007", "uploaded_by": actor, "created_at": now_iso()})
    return cid
