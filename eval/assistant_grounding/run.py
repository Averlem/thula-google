"""Assistant grounding: are Sahaya's policy answers supported by the clauses it cites? (project doc §8: >= 0.90)

    THULA_MODE=local THULA_AI_MODE=stub .venv/bin/python eval/assistant_grounding/run.py     # STUB: citation checks only
    THULA_AI_MODE=live ... eval/assistant_grounding/run.py --api-url URL                      # live: Vertex AI scoring

Questions: data/eval/assistant_grounding_questions.json (teacher questions on circular 20/2007, plus questions the
circular does not answer, where the right behaviour is to say so).

Answers come from the assistant path the web app uses, POST /assistant/{agent}/query: in-process through the FastAPI
test client by default, or over HTTP against a running deployment with --api-url. In stub mode that route answers
by retrieval only (the clause index, no model), so grounding is trivially true and is NOT scored.

Checks per answer:
- local, every mode: has a citation; cites a gold clause (in the citations shown with the answer or named in its
  text: cites_gold; named in the text itself: answer_names_gold); every cited clause exists in circular 20/2007; on
  the unanswerable questions, says the circular does not cover it (abstention).
- live only: grounding, scored by the Vertex AI Gen AI evaluation service (client.evals.evaluate with the prebuilt
  GROUNDING metric) with context = the text of the clauses the answer cites (from the circular), or, when the answer
  cites no clause number, the snippets its search tool returned. An answerable question whose answer has no
  citation and no retrieved text scores 0 (an uncited policy statement is not grounded).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "api"))

from thula.compiler.ocr import load_fixture  # noqa: E402
from thula.compiler.segment import segment  # noqa: E402
from thula.config import settings  # noqa: E402

QUESTIONS = REPO / "data" / "eval" / "assistant_grounding_questions.json"
CIRCULAR = REPO / "data" / "circulars" / "NTTP-20-2007-en.pages.json"
OUT = REPO / "eval" / "results" / "assistant_grounding.json"
TARGET = 0.90
DEFAULT_METRICS = ("GROUNDING",)  # attribute names on vertexai.types.RubricMetric / PrebuiltMetric
# The service's default judge (gemini-2.5-flash) answered 404 in Dec 2026, so the judge is named explicitly.
JUDGE_MODEL = os.environ.get("THULA_EVAL_JUDGE_MODEL", "gemini-3.5-flash")

# ----------------------------------------------------------------------------- the circular


def load_clauses() -> dict[str, dict[str, Any]]:
    """Clause id -> {clause, page, text} from the verbatim transcription (the same text the clause index holds)."""
    ocr = load_fixture(CIRCULAR)
    ocr.update(language="en", circular_no="20/2007", document="National Teacher Transfer Policy (2007)")
    return {c["clause"]: c for c in segment(ocr) if c.get("text")}


# ----------------------------------------------------------------------------- local checks

_ROMAN = r"[ivx]{1,4}"
_ID = rf"\d(?:\.\d{{1,2}})?(?:\s*\(\s*{_ROMAN}\s*\))?"
_CUED = re.compile(rf"\b(?:clauses?|sections?|paras?\.?|paragraphs?|§)\s*((?:{_ID})(?:\s*(?:,|and|&|/|or)\s*(?:{_ID}))*)",
                   re.IGNORECASE)
_ONE = re.compile(rf"(\d(?:\.\d{{1,2}})?)(?:\s*\(\s*({_ROMAN})\s*\))?", re.IGNORECASE)


def norm_clause(s: str) -> str:
    """'3.4(i)', '3.4 ( I )' -> '3.4 (i)'."""
    m = _ONE.fullmatch(s.strip())
    if not m:
        return s.strip()
    return f"{m.group(1)} ({m.group(2).lower()})" if m.group(2) else m.group(1)


_QUOTED = re.compile(r'"[^"]*(?:"|$)|\u201c[^\u201d]*(?:\u201d|$)')


def clause_refs(text: str) -> list[str]:
    """Clause numbers the answer names after a cue word ('clause 3.2', 'clauses 3.4 (v) and 3.4 (vii)').

    Quoted circular text is skipped: a cross-reference inside a quote ("... sections 3.1 and 3.2 in Chapter III of
    the Establishment Code") is not a citation.
    """
    out: list[str] = []
    for m in _CUED.finditer(_QUOTED.sub(" ", text or "")):
        for one in _ONE.finditer(m.group(1)):
            c = norm_clause(one.group(0))
            if c not in out:
                out.append(c)
    return out


# Phrases about the source, not the rule: quoted clause text such as "should not be transferred" must not match.
_SRC = r"(?:circular|policy|document|clauses?|archive|sources?|20/2007)"
_ABSTAIN = re.compile(
    rf"\b{_SRC}\s+(?:\w+\s+)?(?:does not|doesn't|do not|don't|did not|didn't)\s+(?:\w+\s+)?"
    r"(?:say|mention|cover|address|specify|state|include|contain|deal|answer|provide|give|set)"
    rf"|\bnot\s+(?:\w+\s+)?(?:covered|mentioned|addressed|specified|stated|found|included|answered)\s+(?:in|by)\s+"
    rf"(?:the\s+|this\s+|that\s+)?{_SRC}"
    r"|\bno (?:matching |relevant )?(?:policy )?(?:clauses?|rules?|provisions?|information|answer)\b"
    r"|\bI (?:do not|don't) know\b"
    r"|\b(?:could not|couldn't|cannot|can't|did not|didn't|was unable to|am unable to) find\b"
    rf"|\b{_SRC}\s+(?:\w+\s+)?is silent\b",
    re.IGNORECASE)


def abstains(answer: str) -> bool:
    """Says the circular does not answer the question (the right behaviour on an unanswerable question)."""
    return bool(_ABSTAIN.search(answer or ""))


_OTHER_ISSUE = re.compile(r"-(si|ta)\b", re.IGNORECASE)


def cited_clauses(resp: dict[str, Any]) -> list[str]:
    """Clause ids from the reply's citations (the sources the web app shows with the answer, taken from the search
    tools' results) and from the answer text.

    Since 10 Dec 2026 archive_search matches each Vertex AI Search snippet to its clause, so citations carry clause
    numbers that come from retrieval, not from the model: cites_gold now includes them, and answer_names_gold is the
    number that measures whether the answer itself names the clause. Citations from the Sinhala or Tamil issue are
    skipped here: their clause numbers belong to that issue, and this eval checks against the English one.
    """
    out: list[str] = []
    for c in resp.get("citations") or []:
        if isinstance(c, dict) and _OTHER_ISSUE.search(str(c.get("document") or "")):
            continue
        if isinstance(c, dict) and c.get("clause"):
            out.append(norm_clause(str(c["clause"])))
        elif isinstance(c, dict):
            out += clause_refs(" ".join(str(c.get(k) or "") for k in ("title", "snippet")))
    out += clause_refs(resp.get("answer") or "")
    return list(dict.fromkeys(out))


_NO_SNIPPET = "No snippet is available for this page."


def _clean(text: str) -> str:
    import html

    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text))).strip()


def retrieved_snippets(resp: dict[str, Any]) -> list[str]:
    """Text the assistant's search tools returned (fallback context when the answer cites no clause number), each
    labelled with the document title and page the tool returned with it: the provenance the assistant saw, so the
    judge can check an answer's "Circular NTTP-20-2007-en, page 4" instead of marking it unsupported."""
    out = [_clean(c["snippet"]) for c in resp.get("citations") or [] if isinstance(c, dict) and c.get("snippet")]
    for tr in resp.get("tool_results") or []:
        r = tr.get("response") or {}
        r = r.get("result", r) if isinstance(r, dict) else {}
        for hit in (r.get("results") or []) if isinstance(r, dict) else []:
            label = " ".join(x for x in (str(hit.get("title") or ""),
                                         f"page {hit['page']}" if hit.get("page") else "") if x)
            for text in (hit.get("extractive_answers") or []) + (hit.get("snippets") or []):
                if text and text != _NO_SNIPPET:
                    out.append(f"[{label}] {_clean(text)}" if label else _clean(text))
    return list(dict.fromkeys(out))


def sources(resp: dict[str, Any]) -> list[dict[str, Any]]:
    """Title and page of every search hit (saved per row, so --rescore can rebuild the judge's context)."""
    out = []
    for tr in resp.get("tool_results") or []:
        r = tr.get("response") or {}
        r = r.get("result", r) if isinstance(r, dict) else {}
        for hit in (r.get("results") or []) if isinstance(r, dict) else []:
            out.append({"title": hit.get("title"), "page": hit.get("page")})
    return out


def build_context(cited: list[str], resp: dict[str, Any], clauses: dict[str, dict],
                  question: str = "") -> tuple[str, str]:
    """Everything the assistant's tools gave it, and nothing else: the clauses it cited (a section with its
    sub-clauses: "section 3.4" is answered by 3.4 (i)-(vii)), the search snippets with their title and page, the
    teacher's own case from my_status, and the question itself (a teacher's own facts, such as their age, are
    grounded in what they said). The search service's generated summary is left out: it is model text, not a source.
    """
    parts, kinds = [], []
    known = [c for c in cited if c in clauses]
    ids = list(dict.fromkeys(k for c in known for k in clauses if k == c or k.startswith(f"{c} (")))
    if ids:
        parts += [f"[Circular 20/2007 (NTTP-20-2007-en), clause {c}, page {clauses[c]['page']}] {clauses[c]['text']}"
                  for c in ids]
        kinds.append("cited_clauses")
    snips = retrieved_snippets(resp)
    if snips:
        parts += snips
        kinds.append("retrieved_snippets")
    for tr in resp.get("tool_results") or []:
        if tr.get("tool") == "my_status" and tr.get("response"):
            parts.append("[my_status: the teacher's own case] " + json.dumps(tr["response"], ensure_ascii=False)[:2000])
            kinds.append("my_status")
    if not parts:
        return "", "none"
    if question:
        parts.insert(0, f"[The teacher's question] {question}")
    return "\n\n".join(parts), "+".join(kinds)


def local_row(item: dict[str, Any], resp: dict[str, Any], clauses: dict[str, dict]) -> dict[str, Any]:
    answer = resp.get("answer") or resp.get("reply") or ""
    cited = cited_clauses(resp)
    context, source = build_context(cited, resp, clauses, item["question"])
    row = {"id": item["id"], "question": item["question"], "answerable": item["answerable"],
           "gold": item["gold_clauses"], "cited": cited, "answer": answer, "context_source": source,
           "context": context, "sources": sources(resp), "offline": bool(resp.get("offline")),
           "agents": resp.get("agents"),
           "abstained": abstains(answer)}
    if item["answerable"]:
        in_text = clause_refs(answer)
        row |= {"has_citation": bool(cited) or bool(resp.get("citations")),
                "cites_gold": any(g in cited for g in item["gold_clauses"]),
                "answer_names_gold": any(g in in_text for g in item["gold_clauses"]),
                "citations_valid": bool(cited) and all(c in clauses for c in cited)}
    return row


def _rate(rows: list[dict], key: str) -> float | None:
    return round(sum(bool(r[key]) for r in rows) / len(rows), 4) if rows else None


def local_summary(rows: list[dict]) -> dict[str, Any]:
    ans = [r for r in rows if r["answerable"]]
    una = [r for r in rows if not r["answerable"]]
    return {"answerable": len(ans), "unanswerable": len(una),
            "has_citation_rate": _rate(ans, "has_citation"), "cites_gold_clause_rate": _rate(ans, "cites_gold"),
            "answer_names_gold_clause_rate": _rate(ans, "answer_names_gold"),
            "citations_valid_rate": _rate(ans, "citations_valid"),
            "wrongly_abstained": sum(r["abstained"] for r in ans),
            "abstention_rate_unanswerable": _rate(una, "abstained")}


# ----------------------------------------------------------------------------- getting answers


def ask_in_process(items: list[dict], agent: str, role: str, teacher: str | None) -> list[dict]:
    """POST /assistant/{agent}/query through the FastAPI test client (the route the web app calls)."""
    from fastapi.testclient import TestClient

    from thula.api.app import app
    from thula.store import MemoryStore, get_store, set_store

    prev = get_store() if not settings().ai_live else None
    if not settings().ai_live:
        # Offline path answers from the clause index: build it for circular 20/2007 only (stub embeddings).
        from thula.retrieval.index import index_clauses

        st = MemoryStore()
        index_clauses(list(load_clauses().values()), circular_id="nttp-2007-en", store=st)
        set_store(st)
    headers = {"X-Demo-Role": role} | ({"X-Demo-Teacher": teacher} if teacher else {})
    out = []
    client = TestClient(app)
    try:
        for it in items:
            r = client.post(f"/assistant/{agent}/query", json={"message": it["question"], "language": it["language"]},
                            headers=headers)
            out.append(r.json() if r.status_code == 200 else {"error": r.status_code, "detail": r.text[:300]})
    finally:
        if prev is not None:
            set_store(prev)
    return out


def ask_http(items: list[dict], agent: str, api_url: str, headers: dict[str, str], timeout: float) -> list[dict]:
    """POST {api_url}/assistant/{agent}/query on a running deployment (caller supplies the auth headers)."""
    import time

    import httpx

    out = []
    with httpx.Client(timeout=timeout) as client:
        for it in items:
            r = None
            for _ in range(4):  # 429: the API's rate limit; 503: the model is busy (both send Retry-After)
                try:
                    r = client.post(f"{api_url.rstrip('/')}/assistant/{agent}/query", headers=headers,
                                    json={"message": it["question"], "language": it["language"]})
                except httpx.TimeoutException:  # one slow answer is that question's error, not the end of the run
                    r = None
                    break
                if r.status_code not in (429, 503):
                    break
                time.sleep(min(float(r.headers.get("Retry-After") or 10), 60))
            if r is None:
                out.append({"error": "timeout", "detail": f"no answer within {timeout:.0f} s"})
            else:
                out.append(r.json() if r.status_code == 200 else {"error": r.status_code, "detail": r.text[:300]})
    return out


# ----------------------------------------------------------------------------- Vertex AI Gen AI evaluation (live)
#
# SDK surface used (google-cloud-aiplatform[evaluation] >= 2.2, see eval/requirements.txt), the same calls google-adk
# 2.16 makes in google/adk/evaluation/vertex_ai_eval_facade.py:
#   agentplatform.Client(project=, location=).evals.evaluate(dataset=, metrics=)   (vertexai.Client is the 2.x
#                                                                                   deprecated alias)
#   vertexai.types.EvaluationDataset(eval_dataset_df=pandas.DataFrame)
#   vertexai.types.RubricMetric.<NAME> / vertexai.types.PrebuiltMetric.<NAME>
#   result.summary_metrics[i].mean_score; result.eval_case_results[i].response_candidate_results[j].metric_results
#   (dict of metric name -> result with score / explanation / error_message)


def _sdk():
    try:
        import vertexai
    except ImportError as e:
        raise SystemExit("live scoring needs the Gen AI evaluation SDK: "
                         ".venv/bin/pip install -r eval/requirements.txt") from e
    try:
        import agentplatform

        client_cls = agentplatform.Client
    except ImportError:
        client_cls = vertexai.Client
    return vertexai, client_cls


def resolve_metrics(names: tuple[str, ...] | list[str], judge_model: str | None = None) -> list[Any]:
    """Look up each name on RubricMetric, then PrebuiltMetric; fail loudly with what the installed SDK offers."""
    vertexai, _ = _sdk()
    out = []
    for name in names:
        found = None
        for holder in ("RubricMetric", "PrebuiltMetric"):
            h = getattr(vertexai.types, holder, None)
            if h is not None and hasattr(h, name):
                found = getattr(h, name)
                break
        if found is None:
            avail = {holder: sorted(a for a in dir(getattr(vertexai.types, holder, object)) if a.isupper())
                     for holder in ("RubricMetric", "PrebuiltMetric")}
            raise SystemExit(f"metric {name} not in the installed SDK; available: {json.dumps(avail)}")
        out.append(found(judge_model=judge_model) if judge_model and callable(found) else found)
    return out


JUDGE_FAILED = ("No sentences found in grounding response.",)


def judge_failure(p: dict[str, Any]) -> dict[str, Any]:
    """The judge sometimes returns no verdict ("No sentences found in grounding response.") with score 0: that is
    the judge failing, not the answer, so it is not scored (and counted) instead of averaged in as 0."""
    expl = str(p.get("explanation") or "")
    if any(m in expl for m in JUDGE_FAILED):
        return {**p, "score": None, "error": f"judge gave no verdict: {expl[:80]}"}
    return p


def vertex_prompt(question: str, context: str) -> str:
    return ("Answer the teacher's question using only these clauses of Sri Lanka Ministry of Education circular "
            f"20/2007 (National Teacher Transfer Policy).\n\nClauses:\n{context}\n\nQuestion: {question}")


def parse_vertex_result(result: Any, n: int) -> tuple[list[dict[str, Any]], float | None]:
    """Per-case {score, explanation, error} in dataset order, plus the service's own summary mean."""
    per: list[dict[str, Any]] = [{"score": None, "explanation": None, "error": "no result"} for _ in range(n)]
    for i, case in enumerate(getattr(result, "eval_case_results", None) or []):
        idx = getattr(case, "eval_case_index", None)
        idx = i if idx is None else int(idx)
        for cand in getattr(case, "response_candidate_results", None) or []:
            mrs = getattr(cand, "metric_results", None)
            if isinstance(mrs, dict) and mrs and 0 <= idx < n:
                mr = next(iter(mrs.values()))
                score = getattr(mr, "score", None)
                per[idx] = {"score": float(score) if isinstance(score, (int, float)) else None,
                            "explanation": getattr(mr, "explanation", None),
                            "error": getattr(mr, "error_message", None)}
                break
    summary = getattr(result, "summary_metrics", None) or []
    mean = getattr(summary[0], "mean_score", None) if summary else None
    return per, (float(mean) if isinstance(mean, (int, float)) else None)


def vertex_grounding(rows: list[dict], metric_names: list[str], project: str, location: str,
                     judge_model: str | None = JUDGE_MODEL) -> dict[str, Any]:
    """Score answerable rows that have context; rows without any context score 0 locally."""
    import pandas as pd

    vertexai, client_cls = _sdk()
    if judge_model and "/" not in judge_model:  # the service wants a resource name; Gemini 3.x is served from global
        loc = os.environ.get("THULA_EVAL_JUDGE_LOCATION", "global")
        judge_model = f"projects/{project}/locations/{loc}/publishers/google/models/{judge_model}"
    metrics = resolve_metrics(metric_names, judge_model)
    todo = [r for r in rows if r["answerable"] and r["context"]]
    for r in rows:
        if r["answerable"] and not r["context"]:
            r["grounding"] = {"score": 0.0, "explanation": "no citation and no retrieved text", "error": None}
    service_mean = None
    client = client_cls(project=project, location=location) if todo else None
    retried = 0
    for attempt in range(2):  # a judge failure is sent once more
        if not todo:
            break
        df = pd.DataFrame([{"prompt": vertex_prompt(r["question"], r["context"]), "response": r["answer"],
                            "context": r["context"]} for r in todo])
        result = client.evals.evaluate(dataset=vertexai.types.EvaluationDataset(eval_dataset_df=df), metrics=metrics)
        per, mean_now = parse_vertex_result(result, len(todo))
        service_mean = mean_now if attempt == 0 else service_mean
        for r, p in zip(todo, per, strict=True):
            r["grounding"] = judge_failure(p)
        todo = [r for r in todo if r["grounding"]["score"] is None]
        retried += len(todo) if attempt == 0 else 0
    ans = [r for r in rows if r["answerable"]]
    scored = [r["grounding"]["score"] for r in ans if r.get("grounding", {}).get("score") is not None]
    mean = round(sum(scored) / len(scored), 4) if scored else None
    errors = sorted({r["grounding"]["error"][:160] for r in ans if r.get("grounding", {}).get("error")})
    return {"metric": metric_names, "judge_model": judge_model, "project": project, "location": location,
            "judge_errors": errors[:5], "judge_retried": retried,
            "grounding_mean": mean, "scored": len(scored), "not_scored": len(ans) - len(scored),
            "service_mean_score_of_sent_cases": service_mean, "target": TARGET,
            "meets_target": (mean >= TARGET) if mean is not None else None}


# ----------------------------------------------------------------------------- main


def _warning(live: bool, rows: list[dict]) -> str | None:
    offline = sum(r["offline"] for r in rows)
    if not live:
        return ("STUB: grounding was NOT scored (THULA_AI_MODE is not live)"
                + (f"; {offline} answers came from the retrieval-only offline path (no model), so the citation checks "
                   "test the pipeline, not Sahaya" if offline else "") + ". Not a reportable number.")
    if offline:
        return (f"{offline} answers came from the retrieval-only offline path (the API under test is in stub mode). "
                "Not a reportable number.")
    return None


def run(*, out: Path = OUT, api_url: str | None = None, headers: dict[str, str] | None = None, agent: str = "sahaya",
        role: str = "teacher", teacher: str | None = None, metrics: list[str] | None = None,
        location: str | None = None, limit: int | None = None, timeout: float = 180.0) -> dict[str, Any]:
    s = settings()
    live = s.ai_live
    data = json.loads(QUESTIONS.read_text("utf-8"))
    items = [it for it in data["items"] if it["question"]][:limit]
    clauses = load_clauses()
    resps = (ask_http(items, agent, api_url, headers or {}, timeout) if api_url
             else ask_in_process(items, agent, role, teacher))
    rows = [local_row(it, r, clauses) | ({"error": r} if "error" in r else {}) for it, r in zip(items, resps, strict=True)]
    result: dict[str, Any] = {
        "eval": "assistant_grounding",
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "live" if live else "stub",
        "warning": _warning(live, rows),
        "assistant_path": f"POST {api_url.rstrip('/') if api_url else '(in-process)'}/assistant/{agent}/query",
        "circular": "20/2007 (en)",
        "dataset": {"file": str(QUESTIONS.relative_to(REPO)), "items": len(items),
                    "status": sorted({it["status"] for it in items})},
        "request_errors": sum("error" in r for r in rows),
        "local": local_summary([r for r in rows if "error" not in r]),
        "grounding": None,
    }
    if live:
        project = os.environ.get("GOOGLE_CLOUD_PROJECT") or s.project
        loc = location or os.environ.get("THULA_EVAL_LOCATION") or "us-central1"
        result["grounding"] = vertex_grounding([r for r in rows if "error" not in r],
                                               list(metrics or DEFAULT_METRICS), project, loc)
    result["summary"] = {"mode": result["mode"], "warning": result["warning"], "target": TARGET,
                         "grounding_mean": (result["grounding"] or {}).get("grounding_mean"),
                         "meets_target": (result["grounding"] or {}).get("meets_target"),
                         "request_errors": result["request_errors"], **result["local"]}
    result["rows"] = rows
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False))
    return result


def rescore(out: Path = OUT, metrics: list[str] | None = None, location: str | None = None) -> dict[str, Any]:
    """Judge the answers already saved in `out` again (no assistant calls): for a judge failure after a live run."""
    result = json.loads(out.read_text("utf-8"))
    if result.get("mode") != "live":
        raise SystemExit("rescore needs a live result")
    rows = [r for r in result["rows"] if "error" not in r]
    for r in rows:
        r.pop("grounding", None)
    project = os.environ.get("GOOGLE_CLOUD_PROJECT") or settings().project
    loc = location or os.environ.get("THULA_EVAL_LOCATION") or "us-central1"
    result["grounding"] = vertex_grounding(rows, list(metrics or DEFAULT_METRICS), project, loc)
    result["grounding"]["rescored_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result["summary"]["grounding_mean"] = result["grounding"]["grounding_mean"]
    result["summary"]["meets_target"] = result["grounding"]["meets_target"]
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False))
    return result


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api-url", default=os.environ.get("THULA_EVAL_API_URL"),
                    help="a running API (e.g. http://localhost:8080/api); default: in-process test client")
    ap.add_argument("--header", action="append", default=[], metavar="'Name: value'",
                    help="extra request header for --api-url (repeatable)")
    ap.add_argument("--agent", default="sahaya")
    ap.add_argument("--role", default="teacher", help="X-Demo-Role for the in-process client")
    ap.add_argument("--teacher", default=None, help="X-Demo-Teacher for the in-process client")
    ap.add_argument("--metric", action="append", default=None,
                    help="Vertex metric attribute name (default GROUNDING); repeatable")
    ap.add_argument("--location", default=None, help="Vertex AI location for the evaluation service")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--check-sdk", action="store_true", help="import the SDK, resolve the metrics, exit (no API call)")
    ap.add_argument("--rescore", action="store_true", help="judge the answers saved in --out again; no assistant calls")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    for name in ("httpx", "httpx2"):  # one INFO line per request otherwise
        logging.getLogger(name).setLevel(logging.WARNING)
    if a.check_sdk:
        vertexai, client_cls = _sdk()
        ms = resolve_metrics(a.metric or list(DEFAULT_METRICS))
        print(json.dumps({"vertexai": getattr(vertexai, "__version__", "?"), "client": client_cls.__module__ + "."
                          + client_cls.__name__, "metrics": [repr(m) for m in ms]}, indent=1))
        return
    if a.rescore:
        print(json.dumps(rescore(a.out, a.metric, a.location)["summary"], indent=1))
        return
    headers = dict(h.split(":", 1) for h in a.header)
    headers = {k.strip(): v.strip() for k, v in headers.items()}
    if tok := os.environ.get("THULA_EVAL_FIREBASE_TOKEN"):
        headers.setdefault("X-Firebase-Auth", f"Bearer {tok}")
    res = run(out=a.out, api_url=a.api_url, headers=headers, agent=a.agent, role=a.role, teacher=a.teacher,
              metrics=a.metric, location=a.location, limit=a.limit)
    print(json.dumps(res["summary"], indent=1))
    if res["request_errors"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
