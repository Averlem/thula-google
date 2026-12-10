"""Plan quality: Thula vs the seniority baseline vs no action, on calibrated synthetic Nuwara Eliya data.

For each seed: generate the district (real MoE school list, synthetic people), compile the NTTP 20/2007 gold rules,
then measure
  before    nobody moves, recruits not yet placed
  baseline  thula.solver.baseline.seniority_baseline (a model of current practice, same rules)
  thula     the staged LP-first plan with CP-SAT fallback
with thula.solver.metrics.plan_metrics, plus solve time per stage and per "why not?" answer.

The plan is solved per (subject, medium, level) group. Every move keeps the group, and with no coverage floors
the groups share no constraint, so solving each group lexicographically is exactly the global lexicographic
optimum. `--full` additionally times one solve of the whole district as a single model (what the API does today).

Run:  python eval/plan/run.py [--seeds 5] [--full] [--why-not 20]
Out:  eval/results/plan.json, eval/results/plan.md
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "api"))

from thula.rules.rulebook import compile_policy  # noqa: E402
from thula.solver.baseline import seniority_baseline  # noqa: E402
from thula.solver.chains import extract_chains  # noqa: E402
from thula.solver.counterfactual import why_not  # noqa: E402
from thula.solver.engine import solve  # noqa: E402
from thula.solver.metrics import critical_posts, plan_metrics  # noqa: E402
from thula.solver.model import Instance, Scenario, subinstance  # noqa: E402
from thula.synth import generate, to_instance  # noqa: E402

RESULTS = REPO / "eval" / "results"
GOLD = REPO / "data" / "rulebooks" / "nttp-2007.gold.json"
KEY_METRICS = ["vacancies", "critical_vacancies", "critical_fill_rate", "weighted_shortfall", "granted",
               "released_10plus", "top3_rate", "first_choice", "mean_commute_km_movers", "recruits_placed",
               "surplus_teachers", "medium_gap_si_ta"]


def policy():
    rules = json.loads(GOLD.read_text("utf-8"))["rules"]
    # Gold labels are drafts awaiting officer approval; the evaluation treats them as approved.
    return compile_policy(rules, include_status=("draft", "needs_interpretation", "approved"))


def solve_by_group(inst: Instance, pol, scn: Scenario) -> dict[str, Any]:
    keys = sorted({(p.subject, p.medium, p.level) for p in inst.posts.values()})
    assignment = {t.id: t.post_id for t in inst.teachers}
    assignment.update({r.id: None for r in inst.recruits})
    granted: set[str] = set()
    priority: dict[str, int] = {}
    stage_wall: dict[str, float] = {}
    stage_value: dict[str, int] = {}
    optimal = True
    plans = {}
    t0 = time.perf_counter()
    for key in keys:
        sub = subinstance(inst, key)
        if not any(t.request for t in sub.teachers) and not sub.recruits:
            continue
        plan = solve(sub, pol, scn)
        plans[key] = (sub, plan)
        assignment.update(plan.assignment)
        granted |= plan.granted
        priority.update(plan.priority)
        for s in plan.stages:
            stage_wall[s.name] = stage_wall.get(s.name, 0.0) + s.wall_s
            stage_value[s.name] = stage_value.get(s.name, 0) + s.value
            optimal &= s.optimal
    return {"assignment": assignment, "granted": granted, "priority": priority, "stage_wall_s": stage_wall,
            "stage_value": stage_value, "all_optimal": optimal, "wall_s": time.perf_counter() - t0, "plans": plans,
            "groups": len(plans)}


def time_why_not(res: dict[str, Any], scn: Scenario, n: int, seed: int) -> dict[str, Any]:
    denied = [(key, tid) for key, (sub, plan) in res["plans"].items()
              for tid in sorted(plan.eligibility.in_model) if tid not in plan.granted]
    random.Random(seed).shuffle(denied)
    times, answers, errors = [], {}, []
    for key, tid in denied[:n]:
        sub, plan = res["plans"][key]
        t0 = time.perf_counter()
        try:
            a = why_not(sub, plan, scn, tid)
            answers[a["answer"]] = answers.get(a["answer"], 0) + 1
        except Exception as e:  # noqa: BLE001 - a failed answer is a measured outcome, not a crash
            answers["error"] = answers.get("error", 0) + 1
            errors.append({"teacher": tid, "group": "|".join(key), "error": f"{type(e).__name__}: {e}"})
        times.append(time.perf_counter() - t0)
    return {"n": len(times), "mean_s": round(statistics.mean(times), 3) if times else None,
            "median_s": round(statistics.median(times), 3) if times else None,
            "max_s": round(max(times), 3) if times else None, "answers": answers, "errors": errors}


def run_seed(seed: int, scn: Scenario, n_why: int, full: bool) -> dict[str, Any]:
    data = generate("Nuwara Eliya", seed)
    inst = to_instance(data)
    pol = policy()
    crit = critical_posts(inst, pol, scn)
    before = plan_metrics(inst, {t.id: t.post_id for t in inst.teachers} | {r.id: None for r in inst.recruits},
                          set(), pol, scn, crit)
    t0 = time.perf_counter()
    b_asg, b_granted = seniority_baseline(inst, pol, scn)
    b_wall = time.perf_counter() - t0
    baseline = plan_metrics(inst, b_asg, b_granted, pol, scn, crit)
    res = solve_by_group(inst, pol, scn)
    thula = plan_metrics(inst, res["assignment"], res["granted"], pol, scn, crit)
    chains = extract_chains(inst, res["assignment"], res["priority"])
    out: dict[str, Any] = {
        "seed": seed,
        "size": {"schools": len(inst.schools), "posts": len(inst.posts), "places": sum(p.required for p in inst.posts.values()),
                 "teachers": len(inst.teachers), "applicants": thula["applicants"], "recruits": len(inst.recruits),
                 "groups_solved": res["groups"]},
        "metrics": {"before": before, "baseline": baseline, "thula": thula},
        "chains": {"total": len(chains), "recruit_chains_releasing": sum(1 for c in chains if c.kind == "recruit_chain" and c.teachers_released),
                   "longest": max((len(c.links) for c in chains), default=0),
                   "teachers_released_via_chains": sum(c.teachers_released for c in chains if c.kind == "recruit_chain")},
        "timing": {"thula_by_group_wall_s": round(res["wall_s"], 2),
                   "stage_wall_s": {k: round(v, 2) for k, v in res["stage_wall_s"].items()},
                   "all_stages_optimal": res["all_optimal"], "baseline_wall_s": round(b_wall, 3),
                   "why_not": time_why_not(res, scn, n_why, seed)},
    }
    if full:
        t0 = time.perf_counter()
        fp = solve(inst, pol, scn)
        out["timing"]["full_model"] = {"wall_s": round(time.perf_counter() - t0, 1), "variables": fp.meta["variables"],
                                       "stages": [{"name": s.name, "wall_s": round(s.wall_s, 1), "optimal": s.optimal,
                                                   "value": s.value} for s in fp.stages],
                                       "same_stage_values_as_by_group": all(res["stage_value"].get(s.name) == s.value for s in fp.stages)}
    return out


def _agg(vals: list[float | None]) -> dict[str, float | None]:
    v = [x for x in vals if x is not None]
    if not v:
        return {"mean": None, "sd": None}
    return {"mean": round(statistics.mean(v), 4), "sd": round(statistics.stdev(v), 4) if len(v) > 1 else 0.0}


def summarise(runs: list[dict[str, Any]]) -> dict[str, Any]:
    table = {}
    for m in KEY_METRICS:
        table[m] = {arm: _agg([r["metrics"][arm][m] for r in runs]) for arm in ("before", "baseline", "thula")}
    return table


def markdown(summary: dict[str, Any], runs: list[dict[str, Any]]) -> str:
    def f(a):
        if a["mean"] is None:
            return "n/a"
        return f"{a['mean']:.3g} ± {a['sd']:.2g}"

    lines = [f"# Plan quality (synthetic people, real MoE schools) — {len(runs)} seeds, mean ± sd", "",
             "| metric | before | baseline | Thula |", "|---|---|---|---|"]
    for m, arms in summary.items():
        lines.append(f"| {m} | {f(arms['before'])} | {f(arms['baseline'])} | {f(arms['thula'])} |")
    t = [r["timing"] for r in runs]
    timed = [x["why_not"] for x in t if x["why_not"]["n"]]
    why_timing = (f"why-not mean {statistics.mean(x['mean_s'] for x in timed):.2f} s, "
                  f"median {statistics.mean(x['median_s'] for x in timed):.2f} s" if timed else "why-not timing unavailable")
    lines += ["", f"Solve (per group, all stages): mean {statistics.mean(x['thula_by_group_wall_s'] for x in t):.1f} s; "
                  f"all stages optimal in {sum(x['all_stages_optimal'] for x in t)}/{len(t)} seeds; "
                  f"{why_timing}, "
                  f"failed {sum(x['why_not']['answers'].get('error', 0) for x in t)}/{sum(x['why_not']['n'] for x in t)}."]
    full = [x["full_model"] for x in t if "full_model" in x]
    if full:
        lines.append(f"Full single model: {full[0]['wall_s']} s, {full[0]['variables']} variables, "
                     f"stage values equal to per-group: {full[0]['same_stage_values_as_by_group']}.")
    lines.append("")
    lines.append("All people are synthetic (seeded generator calibrated to MoE 2024 district totals); these are not "
                 "measurements of real outcomes.")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--first-seed", type=int, default=2026)
    ap.add_argument("--why-not", type=int, default=20)
    ap.add_argument("--full", action="store_true", help="also time the whole district as one model (first seed)")
    ap.add_argument("--stage-time", type=float, default=60.0)
    ap.add_argument("--resume", action="store_true", help="reuse eval/results/plan_seed_<seed>.json checkpoints")
    a = ap.parse_args()
    scn = Scenario(stage_time_s=a.stage_time, deterministic_time=2 * a.stage_time, workers=8)
    runs = []
    RESULTS.mkdir(parents=True, exist_ok=True)
    for i in range(a.seeds):
        seed = a.first_seed + i
        cache = RESULTS / f"plan_seed_{seed}.json"  # per-seed checkpoint (--resume reuses it)
        if a.resume and cache.exists():
            r = json.loads(cache.read_text())
        else:
            r = run_seed(seed, scn, a.why_not, full=a.full and i == 0)
            cache.write_text(json.dumps(r, indent=1))
        runs.append(r)
        print(f"seed {seed}: granted thula {r['metrics']['thula']['granted']} vs baseline {r['metrics']['baseline']['granted']}; "
              f"critical vacancies {r['metrics']['thula']['critical_vacancies']} vs {r['metrics']['baseline']['critical_vacancies']}; "
              f"{r['timing']['thula_by_group_wall_s']} s", flush=True)
    summary = summarise(runs)
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = {"eval": "plan", "synthetic": True, "district": "Nuwara Eliya", "rulebook": "NTTP 20/2007 gold (treated as approved)",
           "seeds": [r["seed"] for r in runs], "summary": summary, "runs": runs}
    (RESULTS / "plan.json").write_text(json.dumps(out, indent=1))
    md = markdown(summary, runs)
    (RESULTS / "plan.md").write_text(md + "\n")
    print(md)


if __name__ == "__main__":
    main()
