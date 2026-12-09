"""Plans: build, store, explain, simulate appeals, compare scenarios, and produce letter facts.

A plan records its rulebook snapshot (exact rule versions), scenario and data version, so the same plan can be
re-solved deterministically after a cold start (the CP-SAT result is cached in-process).
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import fields
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from thula.rules.rulebook import Policy
from thula.service import data as data_svc
from thula.service import rulebooks as rb_svc
from thula.solver.baseline import seniority_baseline
from thula.solver.chains import extract_chains
from thula.solver.counterfactual import force_and_compare, why_not as cf_why_not
from thula.solver.engine import PlanResult, SolveTimeout, solve_decomposed
from thula.solver.metrics import critical_posts, plan_metrics
from thula.solver.model import Instance, Scenario
from thula.store import Store, now_iso

APPEAL = {"deadline_days": 15, "route": "Appeal Board via the zonal office",
          "rule_ref": "NTTP 20/2007 2.5, 4.1 (appeals 1-15 October)"}
SCENARIO_FIELDS = {f.name for f in fields(Scenario)}

_cache: "OrderedDict[str, tuple[PlanResult, Instance, Scenario]]" = OrderedDict()
_lock = threading.Lock()


# --------------------------------------------------------------------------- helpers


def _scenario(d: dict[str, Any] | None, overrides: dict[str, Any] | None = None, sid: str | None = None) -> Scenario:
    d = dict(d or {})
    bad = set(d) - SCENARIO_FIELDS
    if bad:
        raise HTTPException(422, f"unknown scenario fields: {sorted(bad)}")
    if overrides:
        d["policy_overrides"] = {**d.get("policy_overrides", {}), **overrides}
    if sid:
        d["id"] = sid
    for k in ("pref_points",):
        if k in d:
            d[k] = tuple(d[k])
    try:
        return Scenario(**d)
    except TypeError as e:
        raise HTTPException(422, str(e)) from e


def _scenario_json(scn: Scenario) -> dict[str, Any]:
    return {f: (list(v) if isinstance(v, tuple) else v) for f, v in scn.__dict__.items()}


def _plan_id() -> str:
    return "P" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")[:-3]


def _remember(pid: str, val: tuple[PlanResult, Instance, Scenario]) -> None:
    with _lock:
        _cache[pid] = val
        _cache.move_to_end(pid)
        while len(_cache) > 6:
            _cache.popitem(last=False)


def _school_of(post_id: str | None) -> str | None:
    return post_id.split("|", 1)[0] if post_id else None


def _school_brief(inst: Instance, sid: str | None) -> dict[str, Any] | None:
    if not sid or sid not in inst.schools:
        return None
    s = inst.schools[sid]
    return {"id": s.id, "name": s.name, "zone": s.zone}


# --------------------------------------------------------------------------- build


def _solve_and_store(store: Store, inst: Instance, policy: Policy, snapshot: dict[str, Any], scn: Scenario,
                     actor: str, kind: str = "plan", label: str | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    res = solve_decomposed(inst, policy, scn)
    t_solve = time.perf_counter() - t0
    asg_b, granted_b = seniority_baseline(inst, policy, scn)
    crit = critical_posts(inst, res.policy, scn)
    before = {t.id: t.post_id for t in inst.teachers} | {r.id: None for r in inst.recruits}
    metrics = {
        "before": plan_metrics(inst, before, set(), res.policy, scn, crit),
        "baseline": plan_metrics(inst, asg_b, granted_b, res.policy, scn, crit),
        "thula": plan_metrics(inst, res.assignment, res.granted, res.policy, scn, crit),
    }
    chains = extract_chains(inst, res.assignment, res.priority)
    pid = _plan_id()
    chain_of = {link.person_id: c.id for c in chains for link in c.links}

    items: dict[str, dict[str, Any]] = {}
    ruled = {}
    for r in res.eligibility.ruled_out:
        ruled.setdefault(r.person_id, []).append({"school_id": r.school_id, "rank": r.rank, "rule_id": r.rule_id,
                                                  "reason": r.reason})
    for t in inst.teachers:
        dest = res.assignment.get(t.id)
        if t.request is None and dest == t.post_id:
            continue
        mv = res.chosen.get(t.id)
        items[f"{pid}:{t.id}"] = {
            "plan_id": pid, "person_id": t.id, "kind": "teacher", "from_post": t.post_id, "to_post": dest,
            "from_school": _school_of(t.post_id), "to_school": _school_of(dest), "moved": dest != t.post_id,
            "granted": t.id in res.granted, "rank": mv.rank if mv else None, "chain_id": chain_of.get(t.id),
            "priority": res.priority.get(t.id), "ruled_out": ruled.get(t.id, []),
            "preferred_schools": list(t.request.preferred_schools) if t.request else []}
    for r in inst.recruits:
        dest = res.assignment.get(r.id)
        items[f"{pid}:{r.id}"] = {
            "plan_id": pid, "person_id": r.id, "kind": "recruit", "from_post": None, "to_post": dest,
            "from_school": None, "to_school": _school_of(dest), "moved": dest is not None, "granted": False,
            "rank": None, "chain_id": chain_of.get(r.id), "priority": None, "ruled_out": [], "preferred_schools": []}

    chain_docs = {}
    for c in chains:
        chain_docs[f"{pid}:{c.id}"] = {
            "plan_id": pid, "chain_id": c.id, "kind": c.kind, "teachers_released": c.teachers_released,
            "people_placed": c.people_placed,
            "links": [{"person_id": l.person_id, "kind": l.kind, "from_post": l.from_post, "to_post": l.to_post,
                       "from_school": _school_of(l.from_post), "to_school": _school_of(l.to_post),
                       "replaces": l.replaces} for l in c.links]}

    per_school: dict[str, dict[str, int]] = {}
    init = inst.initial_count()
    after: dict[str, int] = {p: 0 for p in inst.posts}
    for person, post in res.assignment.items():
        if post:
            after[post] += 1
    for pid_, post in inst.posts.items():
        s = per_school.setdefault(post.school_id, {"vacancies_before": 0, "vacancies_after": 0, "placed_in": 0,
                                                   "moved_out": 0})
        s["vacancies_before"] += max(0, post.required - init[pid_])
        s["vacancies_after"] += max(0, post.required - after[pid_])
    for it in items.values():
        if it["moved"]:
            if it["to_school"]:
                per_school[it["to_school"]]["placed_in"] += 1
            if it["from_school"]:
                per_school[it["from_school"]]["moved_out"] += 1

    summary = {
        "plan_id": pid, "kind": kind, "label": label, "created_at": now_iso(), "created_by": actor,
        "status": "draft", "district": inst.district, **snapshot,
        "scenario_id": scn.id, "scenario": _scenario_json(scn), "data_version": data_svc.data_version(store),
        "stages": [{"name": s.name, "sense": s.sense, "value": s.value, "optimal": s.optimal,
                    "wall_s": round(s.wall_s, 2)} for s in res.stages],
        "solve_s": round(t_solve, 2), "metrics": metrics,
        "counts": {"applicants": len(res.eligibility.in_model), "granted": len(res.granted),
                   "recruits_placed": sum(1 for r in inst.recruits if res.assignment.get(r.id)),
                   "chains": len(chains),
                   "chains_releasing": sum(1 for c in chains if c.kind == "recruit_chain" and c.teachers_released)},
        "schools": per_school, "overrides": [],
    }
    store.put("plans", pid, summary)
    store.put_many("plan_items", items)
    store.put_many("plan_chains", chain_docs)
    store.audit(actor, f"create_{kind}", f"plan:{pid}", {"rulebook_version": snapshot.get("rulebook_version"),
                                                         "solve_s": summary["solve_s"]})
    _remember(pid, (res, inst, scn))
    return summary


def create_plan(store: Store, actor: str, rulebook_id: str = rb_svc.DEFAULT_RULEBOOK,
                scenario: dict[str, Any] | None = None, label: str | None = None) -> dict[str, Any]:
    inst = data_svc.load_instance(store)
    policy, snap = rb_svc.policy_for(store, rulebook_id)
    if not snap["rule_keys"]:
        raise HTTPException(409, "no approved rules in this rulebook: approve rules in the Rulebook studio first")
    return _solve_and_store(store, inst, policy, snap, _scenario(scenario), actor, label=label)


def summary_view(plan: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in plan.items() if k != "schools"}


def get_plan(store: Store, pid: str) -> dict[str, Any]:
    p = store.get("plans", pid)
    if not p:
        raise HTTPException(404, f"plan {pid} not found")
    return p


def result_for(store: Store, pid: str) -> tuple[PlanResult, Instance, Scenario]:
    with _lock:
        hit = _cache.get(pid)
    if hit:
        return hit
    plan = get_plan(store, pid)
    if plan.get("data_version") != data_svc.data_version(store):
        raise HTTPException(409, "the data changed after this plan was made (e.g. demo reset); run a new plan")
    inst = data_svc.load_instance(store)
    policy = rb_svc.policy_from_snapshot(store, plan)
    scn = _scenario(plan.get("scenario"))
    res = solve_decomposed(inst, policy, scn)  # deterministic: same inputs, same plan
    _remember(pid, (res, inst, scn))
    return res, inst, scn


# --------------------------------------------------------------------------- explain + simulate


def _clean_cf(d: dict[str, Any]) -> dict[str, Any]:
    d = {k: v for k, v in d.items() if k not in ("plan", "detail")}
    return d


def why_not(store: Store, pid: str, teacher_id: str, school_id: str | None = None) -> dict[str, Any]:
    res, inst, scn = result_for(store, pid)
    if teacher_id not in inst.teacher_by_id:
        raise HTTPException(404, f"teacher {teacher_id} not found")
    out = _clean_cf(cf_why_not(inst, res, scn, teacher_id, school_id))
    item = store.get("plan_items", f"{pid}:{teacher_id}") or {}
    if item.get("overridden"):  # the explanation is the solver's; the board then changed the outcome (logged)
        out["board_override"] = {k: item["overridden"].get(k) for k in ("from", "to", "reason", "at")}
    return out


def simulate_appeal(store: Store, pid: str, teacher_id: str, school_id: str) -> dict[str, Any]:
    res, inst, scn = result_for(store, pid)
    ans = cf_why_not(inst, res, scn, teacher_id, school_id)
    if ans["answer"] in ("ruled_out", "granted", "no_request"):
        return _clean_cf(ans)
    if ans["answer"] == "not_requested":
        t = inst.teacher_by_id[teacher_id]
        _, subj, med, lvl = t.post_id.split("|")
        target = f"{school_id}|{subj}|{med}|{lvl}"
        if target not in inst.posts:
            return {"answer": "ruled_out", "school_id": school_id, "rule_id": res.policy.rule_for("eligibility_match"),
                    "reason": "no post for this subject, medium and level at that school"}
        try:
            out = force_and_compare(inst, res, scn, {teacher_id: target})
        except SolveTimeout as e:
            return {"answer": "undetermined", "school_id": school_id, "detail": str(e),
                    "reason": "the re-solve did not finish in time, so no cost can be stated; an officer can rerun it"}
        out["note"] = "school was not among the teacher's requested preferences; eligibility rules not re-checked"
        return _clean_cf(out)
    return _clean_cf(ans)


# --------------------------------------------------------------------------- board actions


def approve(store: Store, pid: str, actor: str, note: str) -> dict[str, Any]:
    plan = get_plan(store, pid)
    if plan.get("kind") == "scenario":
        raise HTTPException(409, "sandbox scenarios cannot be approved; adopt the rule change in the rulebook first")
    store.put("plans", pid, {"status": "approved", "approved_by": actor, "approved_at": now_iso(),
                             "approval_note": note}, merge=True)
    store.audit(actor, "approve_plan", f"plan:{pid}", {"note": note})
    return get_plan(store, pid)


def override(store: Store, pid: str, person_id: str, post_id: str, reason: str, actor: str) -> dict[str, Any]:
    if not reason.strip():
        raise HTTPException(422, "an override needs a reason")
    plan = get_plan(store, pid)
    item = store.get("plan_items", f"{pid}:{person_id}")
    if not item:
        raise HTTPException(404, f"{person_id} has no item in plan {pid}")
    rec = {"person_id": person_id, "from": item.get("to_post"), "to": post_id, "reason": reason, "by": actor,
           "at": now_iso()}
    store.put("plan_items", f"{pid}:{person_id}", {"to_post": post_id, "to_school": _school_of(post_id),
                                                   "moved": post_id != item.get("from_post"), "overridden": rec},
              merge=True)
    store.put("plans", pid, {"overrides": plan.get("overrides", []) + [rec]}, merge=True)
    store.audit(actor, "override", f"plan:{pid}", rec)
    with _lock:
        _cache.pop(pid, None)  # explanations must be regenerated after an override
    return get_plan(store, pid)


def scenario(store: Store, base_plan_id: str, actor: str, label: str, overrides: dict[str, Any] | None,
             params: dict[str, Any] | None) -> dict[str, Any]:
    base = get_plan(store, base_plan_id)
    inst = data_svc.load_instance(store)
    policy = rb_svc.policy_from_snapshot(store, base)
    sid = f"S{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')[:-3]}"
    try:
        scn = _scenario({**{k: v for k, v in (base.get("scenario") or {}).items() if k != "id"}, **(params or {})},
                        overrides, sid)
        plan = _solve_and_store(store, inst, policy, {k: base[k] for k in ("rulebook_id", "rulebook_version",
                                                                         "rule_keys")},
                                scn, actor, kind="scenario", label=label)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    a, b = base["metrics"]["thula"], plan["metrics"]["thula"]
    keys = ["vacancies", "critical_vacancies", "critical_fill_rate", "granted", "released_10plus", "top3_rate",
            "first_choice", "mean_commute_km_movers", "recruits_placed", "medium_gap_si_ta", "surplus_teachers"]
    comparison = [{"metric": k, "base": a.get(k), "scenario": b.get(k),
                   "delta": (round(b[k] - a[k], 4) if isinstance(a.get(k), (int, float)) and isinstance(b.get(k), (int, float))
                             else None)} for k in keys]
    doc = {"scenario_id": sid, "label": label, "base_plan_id": base_plan_id, "plan_id": plan["plan_id"],
           "overrides": overrides or {}, "params": params or {}, "comparison": comparison, "created_at": now_iso(),
           "created_by": actor, "status": "sandbox"}
    store.put("scenarios", sid, doc)
    store.audit(actor, "scenario", f"scenario:{sid}", {"overrides": overrides or {}, "params": params or {}})
    return doc


# --------------------------------------------------------------------------- letters + public


def letter_facts(store: Store, pid: str, person_id: str) -> dict[str, Any]:
    """The only input the Explainer may use (docs/api.md). Every value here is checkable against the plan."""
    plan = get_plan(store, pid)
    res, inst, scn = result_for(store, pid)
    rules = {d["rule_id"]: d for d in (store.get("rules", k) for k in plan.get("rule_keys", [])) if d}

    def rule_ref(rid: str) -> dict[str, Any]:
        d = rules.get(rid)
        if d:
            s = d.get("source", {})
            return {"rule_id": rid, "title": d.get("title", rid), "clause": s.get("clause"), "quote": s.get("quote"),
                    "document": s.get("document")}
        return {"rule_id": rid, "title": "Policy lab scenario setting" if rid.startswith("scenario:") else rid,
                "clause": None, "quote": None, "document": "scenario" if rid.startswith("scenario:") else None}

    chain = None
    for c in (store.query("plan_chains", [("plan_id", "==", pid)])):
        for i, l in enumerate(c["links"]):
            if l["person_id"] == person_id:
                chain = {"chain_id": c["chain_id"], "position": i + 1, "length": len(c["links"]),
                         "teachers_released": c["teachers_released"]}
    item = store.get("plan_items", f"{pid}:{person_id}") or {}

    if person_id in inst.recruit_by_id:
        r = inst.recruit_by_id[person_id]
        dest = item.get("to_post", res.assignment.get(person_id))
        deciding = [rule_ref(res.policy.rule_for("first_appointment"))] if res.policy.first_appointment_classes else []
        return {"plan_id": pid, "plan_status": plan["status"], "person_id": person_id, "kind": "recruit",
                "language_pref": r.medium if r.medium in ("si", "ta") else "en",
                "outcome": "placed_recruit" if dest else "unplaced_recruit", "current_school": None,
                "new_school": _school_brief(inst, _school_of(dest)), "subject": r.subject, "medium": r.medium,
                "level": r.level, "granted_rank": None, "preferences": [], "deciding_rules": deciding,
                "why_not_first": None, "chain": chain, "appeal": APPEAL}

    t = inst.teacher_by_id.get(person_id)
    if t is None:
        raise HTTPException(404, f"{person_id} not found")
    _, subj, med, lvl = t.post_id.split("|")
    req = store.get("requests", person_id) or {}
    lang = req.get("language") or (med if med in ("si", "ta") else "en")
    prefs = [{"rank": i + 1, "school_id": s, "school_name": inst.schools[s].name if s in inst.schools else s}
             for i, s in enumerate(t.request.preferred_schools)] if t.request else []
    cur_school = _school_of(t.post_id)
    dest = item.get("to_post", res.assignment.get(person_id))
    if t.request is None:
        outcome = "stay_no_request"
    elif dest and dest != t.post_id:
        outcome = "granted"
    else:
        outcome = "not_granted"
    rank = item.get("rank") if outcome == "granted" else None

    deciding: list[dict[str, Any]] = []
    wn = None
    if outcome in ("not_granted",) or (outcome == "granted" and rank and rank > 1):
        wn = _clean_cf(cf_why_not(inst, res, scn, person_id, t.request.preferred_schools[0]))
        if wn.get("rule_id"):
            deciding.append(rule_ref(wn["rule_id"]))
        if wn.get("first_worse_stage") == "fill_classrooms" and "NTTP2007-1.1-students-first" in rules:
            deciding.append(rule_ref("NTTP2007-1.1-students-first"))
    if outcome == "granted":
        cls = inst.schools[cur_school].school_class
        ms_rule = res.policy.rule_ids.get(f"min_service:{cls}")
        if ms_rule:
            deciding.append(rule_ref(ms_rule))
        if t.request and res.policy.reason_points.get(t.request.reason) and t.request.evidence_ok:
            deciding.append(rule_ref(res.policy.rule_for("reason_priority")))
        if chain and chain["position"] > 1 and res.policy.first_appointment_classes:
            deciding.append(rule_ref(res.policy.rule_for("first_appointment")))
    seen, uniq = set(), []
    for d in deciding:
        if d["rule_id"] not in seen:
            seen.add(d["rule_id"])
            uniq.append(d)

    return {"plan_id": pid, "plan_status": plan["status"], "person_id": person_id, "kind": "teacher",
            "language_pref": lang, "outcome": outcome, "current_school": _school_brief(inst, cur_school),
            "new_school": _school_brief(inst, _school_of(dest)) if outcome == "granted" else None,
            "subject": subj, "medium": med, "level": lvl, "granted_rank": rank, "preferences": prefs,
            "deciding_rules": uniq, "why_not_first": wn, "chain": chain, "appeal": APPEAL}


def public_results(store: Store, zone: str | None = None) -> dict[str, Any]:
    # only what the Transfer Board approved is public; drafts and sandbox scenarios never are
    approved = [p for p in store.query("plans", [("kind", "==", "plan")]) if p.get("status") == "approved"]
    if not approved:
        return {"plan_id": None, "plan_status": None, "synthetic": True, "schools": []}
    plan = max(approved, key=lambda p: p["created_at"])
    schools = {d["id"]: d for d in store.query("schools")}
    rows = []
    for sid, agg in plan.get("schools", {}).items():
        s = schools.get(sid, {})
        if zone and s.get("zone") != zone:
            continue
        rows.append({"school_id": sid, "name": s.get("name"), "zone": s.get("zone"), "lat": s.get("lat"),
                     "lon": s.get("lon"), **agg})
    rows.sort(key=lambda r: (r["zone"] or "", r["name"] or ""))
    return {"plan_id": plan["plan_id"], "plan_status": plan["status"], "synthetic": True, "schools": rows}


def _with_overrides(plan: dict[str, Any], inst: Instance, assignment: dict[str, str],
                    granted: set[str]) -> tuple[dict[str, str], set[str]]:
    """The board's logged overrides replace the solver's choice, so analytics describe the decision actually made."""
    for rec in plan.get("overrides", []):
        pid_, to = rec["person_id"], rec["to"]
        assignment[pid_] = to
        t = inst.teacher_by_id.get(pid_)
        if t is not None:
            if to != t.post_id and t.request is not None:
                granted.add(pid_)
            else:
                granted.discard(pid_)
    return assignment, granted


def plan_bundle(pid: str):
    """What analytics (Ask Thula export, fairness audit) needs from a plan. Registered via get_plan_bundle."""
    from thula.analytics.bundle import PlanBundle
    from thula.solver.chains import extract_chains
    from thula.solver.metrics import critical_posts
    from thula.store import get_store

    store = get_store()
    plan = get_plan(store, pid)
    res, inst, scn = result_for(store, pid)
    assignment, granted = _with_overrides(plan, inst, dict(res.assignment), set(res.granted))
    return PlanBundle(plan_id=pid, inst=inst, assignment=assignment, granted=granted,
                      scenario_id=plan.get("scenario_id") or "default",
                      rulebook_id=plan.get("rulebook_id") or plan.get("snapshot", {}).get("rulebook_id", ""),
                      chains=extract_chains(inst, assignment, res.priority), metrics=plan.get("metrics", {}),
                      critical_posts=critical_posts(inst, res.policy, scn))
