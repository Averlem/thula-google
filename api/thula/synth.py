"""Synthetic teachers, recruits and requests on top of the real MoE 2024 school list.

Everything about people is synthetic and seeded. See data/ASSUMPTIONS.md for every number used here.
Run:  python -m thula.synth --district "Nuwara Eliya" --out data/synthetic/out/nuwara-eliya.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import asdict
from pathlib import Path
from typing import Any

from thula.solver.model import Instance, Post, Recruit, Request, School, Teacher, haversine_km, post_id

REPO = Path(__file__).resolve().parents[2]
MOE = {"Nuwara Eliya": ("data/raw/moe2024/Tbl20240103.xlsx", "23.Nuwara Eliya"),
       "Kandy": ("data/raw/moe2024/Tbl20240103.xlsx", "21.Kandy"),
       "Badulla": ("data/raw/moe2024/Tbl20240109.xlsx", "81.Badulla")}

# Approximate zone office locations (synthetic placement until OSM / Geocoding matching lands).
ZONE_CENTRE = {
    "Nuwara Eliya": (6.970, 80.770), "Hatton": (6.890, 80.595), "Walapane": (7.080, 80.870),
    "Kotmale": (7.040, 80.610), "Hanguranketha": (7.170, 80.780),
    "Bandarawela": (6.830, 80.990), "Badulla": (6.990, 81.055), "Welimada": (6.900, 80.910),
    "Passara": (6.935, 81.150), "Mahiyanganaya": (7.320, 81.000), "Viyaluwa": (7.150, 81.150),
}
TYPE_STUDENTS = {"1AB": 1100, "1C": 550, "Type2": 280, "Type3": 110}
CLASS_P = {  # P(school class | MoE type), see ASSUMPTIONS.md
    "1AB": {"more_popular": .35, "popular": .45, "non_popular": .20},
    "1C": {"popular": .35, "non_popular": .40, "difficult": .25},
    "Type2": {"popular": .10, "non_popular": .35, "difficult": .40, "very_difficult": .15},
    "Type3": {"popular": .05, "non_popular": .25, "difficult": .45, "very_difficult": .25},
}
VACANCY = {"more_popular": .00, "popular": .03, "non_popular": .10, "difficult": .20, "very_difficult": .30}
SHORTAGE_SUBJECTS = {"maths", "science", "english", "ict", "al_maths", "al_physics", "al_chemistry", "al_biology", "al_tech"}
SECONDARY = ["maths", "science", "english", "first_language", "history", "religion", "ict"]
AL_SCIENCE = ["al_maths", "al_physics", "al_chemistry", "al_biology"]
AL_OTHER = ["al_commerce", "al_arts"]
REASONS = [("spouse", .35), ("children_schooling", .20), ("medical", .12), ("hardship_service", .18), ("other", .15)]


def _pick(rng: random.Random, dist: dict[str, float] | list[tuple[str, float]]) -> str:
    items = list(dist.items()) if isinstance(dist, dict) else dist
    r, acc = rng.random(), 0.0
    for k, p in items:
        acc += p
        if r <= acc:
            return k
    return items[-1][0]


def _jitter(rng: random.Random, c: tuple[float, float], sd: float = 0.035) -> tuple[float, float]:
    return (round(c[0] + rng.gauss(0, sd), 5), round(c[1] + rng.gauss(0, sd), 5))


def load_schools(district: str) -> list[dict[str, Any]]:
    import pandas as pd

    path, label = MOE[district]
    df = pd.read_excel(REPO / path, header=1).dropna(subset=["Census No"])
    df.columns = [str(c).strip() for c in df.columns]
    df = df[df["District"].astype(str).str.strip() == label]
    rows = []
    for _, r in df.iterrows():
        rows.append({
            "census_no": str(int(r["Census No"])), "name": str(r["School Name"]).strip(),
            "zone": str(r["Zone"]).strip(), "division": str(r["Education Division"]).strip(),
            "type": str(r["Type"]).split(".", 1)[-1].strip(), "span": str(r["Year Span"]).split(".", 1)[-1].strip(),
            "medium": str(r["Medium"]).split(".", 1)[-1].strip(),
        })
    return rows


def generate(district: str = "Nuwara Eliya", seed: int = 2026, apply_rate: float = 1.0,
             recruit_ratio: float = 0.6) -> dict[str, Any]:
    rng = random.Random(seed)
    raw = load_schools(district)
    zones = sorted({r["zone"] for r in raw})
    schools: list[School] = []
    posts: list[Post] = []
    for r in raw:
        cls = _pick(rng, CLASS_P.get(r["type"], CLASS_P["Type3"]))
        base = TYPE_STUDENTS.get(r["type"], 150)
        students = max(30, int(rng.lognormvariate(math.log(base), 0.35)))
        sch = School(f"S{r['census_no']}", r["name"], r["zone"], cls, *_jitter(rng, ZONE_CENTRE.get(r["zone"], (7.0, 80.8))),
                     division=r["division"], students=students)
        schools.append(sch)
        mediums = [m for m in ("S", "T") if m in r["medium"]] or ["S"]
        has_en = "E" in r["medium"]
        lo, hi = _span(r["span"])
        for m in mediums:
            med = {"S": "si", "T": "ta"}[m]
            share = 1.0 / len(mediums)
            if lo <= 5:
                n = max(1, round(students * share * min(5, hi) / max(1, hi - lo + 1) / 35))
                posts.append(Post(sch.id, "primary", med, "primary", n, int(students * share * 0.45)))
            if hi >= 9:
                sec = students * share * 0.4
                for subj in SECONDARY:
                    if subj == "ict" and hi < 11:
                        continue
                    n = max(1, round(sec / (450 if subj in ("history", "religion", "ict") else 300)))
                    posts.append(Post(sch.id, subj, "en" if has_en and subj in ("maths", "science") and med == "si" else med,
                                      "secondary", n, int(sec)))
            if hi >= 13:
                al = int(students * share * 0.15)
                streams = AL_OTHER + (AL_SCIENCE if r["type"] == "1AB" else [])
                for subj in streams:
                    posts.append(Post(sch.id, subj, med, "al", 1 if al < 250 else 2, al))
    posts = list({p.id: p for p in posts}.values())
    school_by = {s.id: s for s in schools}

    # teachers: fill posts with a class/subject/medium-dependent vacancy rate
    teachers: list[Teacher] = []
    for p in posts:
        s = school_by[p.school_id]
        vac = VACANCY[s.school_class] + (0.08 if p.subject in SHORTAGE_SUBJECTS else 0) + (0.05 if p.medium == "ta" else 0)
        n = sum(1 for _ in range(p.required) if rng.random() > vac)
        if s.school_class in ("more_popular", "popular") and rng.random() < 0.08:
            n += 1  # mild overstaffing in popular schools (News 1st, Jul 2025)
        for _ in range(n):
            teachers.append(_teacher(rng, len(teachers), p, s, zones))

    # requests: teachers far from home and past minimum service apply more often
    min_service = {"difficult": 3, "very_difficult": 3, "non_popular": 4}
    by_key: dict[tuple[str, str, str], list[Post]] = {}
    for p in posts:
        by_key.setdefault((p.subject, p.medium, p.level), []).append(p)
    for t in teachers:
        cur = next(p for p in by_key[_key(t.post_id)] if p.id == t.post_id)
        s = school_by[cur.school_id]
        d_home = haversine_km(t.home, (s.lat, s.lon))
        eligible = t.years_at_station >= min_service.get(s.school_class, 0)
        p_apply = (0.65 if d_home > 15 else 0.12) * (1.0 if eligible else 0.35) * apply_rate
        if rng.random() > p_apply:
            continue
        cands = [q for q in by_key[_key(t.post_id)] if q.school_id != cur.school_id]
        cands.sort(key=lambda q: haversine_km(t.home, (school_by[q.school_id].lat, school_by[q.school_id].lon)) + rng.uniform(0, 6))
        prefs = tuple(dict.fromkeys(q.school_id for q in cands[: rng.randint(2, 5)]))
        if not prefs:
            continue
        reason = _pick(rng, REASONS)
        t.request = Request(prefs, reason, evidence_ok=(reason != "medical" or rng.random() < 0.8),
                            years_waited=round(max(0.0, t.years_at_station - min_service.get(s.school_class, 0)) * rng.uniform(0.3, 1.0), 1))

    # recruits: roughly recruit_ratio of vacancies in posts open to first appointments
    first = {"very_difficult", "difficult", "non_popular"}
    count = {p.id: 0 for p in posts}
    for t in teachers:
        count[t.post_id] += 1
    recruits: list[Recruit] = []
    for p in posts:
        if school_by[p.school_id].school_class not in first:
            continue
        for _ in range(max(0, p.required - count[p.id])):
            if rng.random() < recruit_ratio:
                z = rng.choice(zones)
                recruits.append(Recruit(f"R{len(recruits) + 1:04d}", p.subject, p.medium, p.level,
                                        _jitter(rng, ZONE_CENTRE.get(z, (7.0, 80.8)), 0.05), merit=round(rng.uniform(40, 95), 1),
                                        audit=_audit(rng, p.medium)))
    return {
        "district": district, "seed": seed, "synthetic": True,
        "schools": [asdict(s) for s in schools],
        "posts": [asdict(p) for p in posts],
        "teachers": [_t_json(t) for t in teachers],
        "recruits": [asdict(r) for r in recruits],
    }


def _key(pid: str) -> tuple[str, str, str]:
    _, subj, med, lvl = pid.split("|")
    return subj, med, lvl


def _span(span: str) -> tuple[int, int]:
    nums = [int(x) for x in span.replace("Grd", "").replace(" ", "").split("-") if x.isdigit()]
    return (nums[0], nums[1]) if len(nums) == 2 else (1, 13)


def _audit(rng: random.Random, medium: str) -> dict[str, str]:
    return {"gender": "f" if rng.random() < 0.72 else "m",
            "ethnicity": ("tamil" if medium == "ta" else "sinhala") if rng.random() < 0.95 else "other"}


def _teacher(rng: random.Random, i: int, p: Post, s: School, zones: list[str]) -> Teacher:
    hard = s.school_class in ("difficult", "very_difficult")
    home_zone = rng.choice(["Nuwara Eliya", "Hatton"] if hard and rng.random() < 0.6 and "Hatton" in zones else zones)
    home = _jitter(rng, ZONE_CENTRE.get(home_zone, (s.lat, s.lon)), 0.05) if rng.random() < 0.55 else _jitter(rng, (s.lat, s.lon), 0.03)
    yrs = round(min(18.0, rng.expovariate(1 / (7.0 if hard else 5.0))) + 0.5, 1)
    service = round(yrs + rng.uniform(0, 15), 1)
    age = min(59, int(23 + service + rng.uniform(0, 6)))
    hy: dict[str, float] = {}
    if hard:
        hy[s.school_class] = yrs
    return Teacher(f"T{i + 1:05d}", p.id, yrs, home, age=age, pregnant=(age < 40 and rng.random() < 0.03),
                   hardship_years=hy, service_years=service, audit=_audit(rng, p.medium))


def _t_json(t: Teacher) -> dict[str, Any]:
    d = asdict(t)
    d["request"] = asdict(t.request) if t.request else None
    return d


def to_instance(data: dict[str, Any]) -> Instance:
    schools = {s["id"]: School(**s) for s in data["schools"]}
    posts = {}
    for p in data["posts"]:
        post = Post(**p)
        posts[post.id] = post
    teachers = []
    for t in data["teachers"]:
        t = dict(t)
        req = t.pop("request")
        t["home"] = tuple(t["home"])
        teachers.append(Teacher(**t, request=Request(**(req | {"preferred_schools": tuple(req["preferred_schools"])})) if req else None))
    recruits = [Recruit(**(r | {"home": tuple(r["home"])})) for r in data["recruits"]]
    return Instance(data["district"], schools, posts, teachers, recruits)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--district", default="Nuwara Eliya", choices=sorted(MOE))
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    data = generate(a.district, a.seed)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(data, ensure_ascii=False))
    n_req = sum(1 for t in data["teachers"] if t["request"])
    print(f"{a.district}: {len(data['schools'])} schools, {len(data['posts'])} posts, {sum(p['required'] for p in data['posts'])} places, "
          f"{len(data['teachers'])} teachers, {n_req} applicants, {len(data['recruits'])} recruits -> {a.out}")


if __name__ == "__main__":
    main()
