"""Synthetic data for the Sri Lanka Administrative Service (SLAS) scale demo. Deterministic: same seed, same file.

Everything here is invented: 20 stations in 4 invented districts, about 60 officers identified by id only, no
names, no real personal data, no real postings. The output has exactly the shape `thula.synth.generate` returns,
so `thula.service.data.seed_demo(store, data=...)` loads it with no code changes. Field mapping (teacher shape ->
SLAS meaning) is in docs/scale-demo.md.

    python data/demo/slas/generate.py            # rewrite data/demo/slas/slas-demo.data.json
    python data/demo/slas/generate.py --check    # exit 1 if the checked-in file is not what the generator makes
    python data/demo/slas/generate.py --plan     # load rules + data into an in-memory store, solve, print summary
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
OUT = HERE / "slas-demo.data.json"
RULEBOOK = REPO / "data" / "rulebooks" / "slas-demo.json"
RULEBOOK_ID = "slas-demo"
SEED = 20261209

# Invented districts. Coordinates are synthetic points inside Sri Lanka's extent, used only for distances.
DISTRICTS = {
    "A": {"centre": (7.05, 80.35), "medium": "si"},
    "B": {"centre": (7.45, 80.75), "medium": "si"},
    "C": {"centre": (6.55, 80.95), "medium": "si"},
    "D": {"centre": (8.65, 80.45), "medium": "ta"},
}
CLASSES = ["more_popular", "popular", "non_popular", "difficult", "very_difficult"]
FIRST_APPOINTMENT = {"non_popular", "difficult", "very_difficult"}  # must agree with the rulebook's rule
ROLES = {"divisional_secretary": 1, "assistant_divisional_secretary": 2}  # role -> places per station
ENTRY_ROLE = "assistant_divisional_secretary"  # recruits enter here
LEVEL = "na"  # SLAS posts have no school level; one constant value so `level` never splits or blocks anything
REASONS = ["medical", "spouse", "children_schooling", "hardship_service", "other"]
REASON_P = [0.12, 0.25, 0.18, 0.15, 0.30]
MAX_RECRUITS = 6


def _jitter(rng: random.Random, c: tuple[float, float], s: float) -> tuple[float, float]:
    return round(c[0] + rng.uniform(-s, s), 5), round(c[1] + rng.uniform(-s, s), 5)


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    import math

    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def generate(seed: int = SEED) -> dict:
    rng = random.Random(seed)

    # ---- stations (the engine's "schools"): 5 per district, one of each hardship class
    schools = []
    for d, info in DISTRICTS.items():
        classes = CLASSES[:]
        rng.shuffle(classes)
        for i, cls in enumerate(classes, start=1):
            lat, lon = _jitter(rng, info["centre"], 0.18)
            schools.append({"id": f"ST-{d}{i}", "name": f"Station {d}{i} (synthetic divisional secretariat)",
                            "zone": f"District {d} (synthetic)", "school_class": cls, "lat": lat, "lon": lon,
                            "scope": "provincial", "division": "", "students": 0})
    by_id = {s["id"]: s for s in schools}
    medium_of = {s["id"]: DISTRICTS[s["id"][3]]["medium"] for s in schools}

    # ---- posts: one line per (station, role); 20 stations x 2 roles = 40 posts, 60 places
    posts = [{"school_id": s["id"], "subject": role, "medium": medium_of[s["id"]], "level": LEVEL,
              "required": n, "students_served": 0} for s in schools for role, n in ROLES.items()]

    def pid(p: dict) -> str:
        return f"{p['school_id']}|{p['subject']}|{p['medium']}|{p['level']}"

    # ---- officers (the engine's "teachers"): most places filled, some vacant, a few over-staffed
    teachers = []
    for p in posts:
        u = rng.random()
        n = p["required"] - 1 if u < 0.15 else p["required"] + 1 if u > 0.8 else p["required"]
        for _ in range(max(0, n)):
            st = by_id[p["school_id"]]
            yrs = round(rng.uniform(0.5, 7.0) * 2) / 2
            hardship = {}
            if st["school_class"] in ("difficult", "very_difficult"):
                hardship[st["school_class"]] = yrs
            if rng.random() < 0.3:  # earlier hardship posting
                c = rng.choice(["difficult", "very_difficult"])
                hardship[c] = hardship.get(c, 0.0) + round(rng.uniform(1, 4) * 2) / 2
            home_st = rng.choice([s for s in schools if medium_of[s["id"]] == p["medium"]])
            teachers.append({
                "id": f"O{len(teachers) + 1:03d}", "post_id": pid(p), "years_at_station": yrs,
                "home": list(_jitter(rng, (home_st["lat"], home_st["lon"]), 0.05)),
                "age": rng.randint(30, 58), "pregnant": False, "hardship_years": hardship,
                "service_years": round(yrs + rng.uniform(1, 15), 1), "request": None, "home_area": None, "audit": {},
            })

    # ---- requests: about half the officers apply, 1-4 stations of the same role and language
    for t in teachers:
        if rng.random() > 0.5:
            continue
        cur_school, role, med, _ = t["post_id"].split("|")
        cands = [p["school_id"] for p in posts
                 if p["subject"] == role and p["medium"] == med and p["school_id"] != cur_school]
        cands.sort(key=lambda sid: _km(tuple(t["home"]), (by_id[sid]["lat"], by_id[sid]["lon"])) + rng.uniform(0, 25))
        prefs = cands[: rng.randint(1, 4)]
        reason = rng.choices(REASONS, REASON_P)[0]
        t["request"] = {"preferred_schools": prefs, "reason": reason,
                        "evidence_ok": reason != "medical" or rng.random() < 0.7,
                        "years_waited": round(rng.uniform(0, 3), 1)}

    # ---- recruits (new entrants): vacancies in entry-role posts at stations open to first appointments
    count = {pid(p): 0 for p in posts}
    for t in teachers:
        count[t["post_id"]] += 1
    recruits = []
    for p in posts:
        if p["subject"] != ENTRY_ROLE or by_id[p["school_id"]]["school_class"] not in FIRST_APPOINTMENT:
            continue
        for _ in range(max(0, p["required"] - count[pid(p)])):
            if len(recruits) < MAX_RECRUITS:
                home_st = rng.choice([s for s in schools if medium_of[s["id"]] == p["medium"]])
                recruits.append({"id": f"N{len(recruits) + 1:03d}", "subject": ENTRY_ROLE, "medium": p["medium"],
                                 "level": LEVEL, "home": list(_jitter(rng, (home_st["lat"], home_st["lon"]), 0.05)),
                                 "merit": round(rng.uniform(40, 95), 1), "home_area": None, "audit": {}})

    return {
        "district": "SLAS scale demo (synthetic)", "seed": seed, "synthetic": True,
        "meta": {"service": "Sri Lanka Administrative Service (illustrative)",
                 "note": "Synthetic stations and officers; ids only; no real personal data. See docs/scale-demo.md.",
                 "mapping": {"school": "station (divisional secretariat)", "zone": "district",
                             "school_class": "station hardship class", "subject": "post role",
                             "medium": "working language", "level": f"unused (constant '{LEVEL}')",
                             "teacher": "officer", "recruit": "new entrant"}},
        "schools": schools, "posts": posts, "teachers": teachers, "recruits": recruits,
    }


def dump(data: dict) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def plan_summary() -> str:
    """Seed an in-memory store with this data, approve the illustrative rulebook, build a plan, summarise it."""
    from thula.service import data as data_svc
    from thula.service import plans as plan_svc
    from thula.service import rulebooks as rb_svc
    from thula.store import MemoryStore

    st = MemoryStore()
    data_svc.seed_demo(st, data=json.loads(OUT.read_text("utf-8")))
    rules = json.loads(RULEBOOK.read_text("utf-8"))["rules"]
    rb_svc.add_rules(st, RULEBOOK_ID, rules, actor="scale-demo")
    for r in rules:
        rb_svc.approve(st, RULEBOOK_ID, r["rule_id"], actor="demo-officer (scale demo)",
                       note="illustrative rule, approved for the scale demo only")
    plan = plan_svc.create_plan(st, "scale-demo", rulebook_id=RULEBOOK_ID)  # default scenario
    c, m = plan["counts"], plan["metrics"]["thula"]
    lines = [f"SLAS scale demo (ILLUSTRATIVE rules, SYNTHETIC officers) plan {plan['plan_id']}",
             f"rulebook {plan['rulebook_id']} v{plan['rulebook_version']}: {len(plan['rule_keys'])} approved rules",
             f"applicants {c['applicants']}, granted {c['granted']}, recruits placed {c['recruits_placed']}, "
             f"chains {c['chains']}",
             f"solve {plan['solve_s']} s (solver wall time inside create_plan; scenario {plan['scenario_id']})"]
    lines += [f"  stage {s['name']:<17} {s['sense']} {s['value']:>7}  optimal={s['optimal']}" for s in plan["stages"]]
    lines.append("metrics: " + ", ".join(f"{k}={v}" for k, v in m.items() if isinstance(v, (int, float))))
    return "\n".join(lines)


if __name__ == "__main__":
    text = dump(generate())
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text("utf-8") == text
        print("fixture up to date" if ok else "fixture differs from generator output")
        sys.exit(0 if ok else 1)
    if "--plan" in sys.argv:
        print(plan_summary())
        sys.exit(0)
    OUT.write_text(text, "utf-8")
    print(f"wrote {OUT.relative_to(REPO)}")
