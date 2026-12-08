"""Synthetic teachers, recruits and requests on top of the real MoE 2024 school list.

Real:      the school list (names, zones, divisions, type, grade span, medium), district totals used for
           calibration (data/derived/calibration.json, built by `python -m ingest.moe`), and school locations
           where OpenStreetMap matched (data/derived/schools_geo.json, built by `python -m ingest.osm`).
Synthetic: every person (teachers, recruits, requests), school classes, per-school enrolment and post counts.
           Seeded and deterministic. Every number is listed in data/ASSUMPTIONS.md.

Without the derived files the generator falls back to uncalibrated defaults (zone-centroid locations).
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

from thula.solver.model import Instance, Post, Recruit, Request, School, Teacher, haversine_km

REPO = Path(__file__).resolve().parents[2]
DERIVED = REPO / "data" / "derived"
MOE = {"Nuwara Eliya": ("data/raw/moe2024/Tbl20240103.xlsx", "23.Nuwara Eliya"),
       "Kandy": ("data/raw/moe2024/Tbl20240103.xlsx", "21.Kandy"),
       "Badulla": ("data/raw/moe2024/Tbl20240109.xlsx", "81.Badulla")}

# Approximate zone office locations: last-resort fallback only (labelled zone_centroid).
ZONE_CENTRE = {
    "Nuwara Eliya": (6.970, 80.770), "Hatton": (6.890, 80.595), "Walapane": (7.080, 80.870),
    "Kotmale": (7.040, 80.610), "Hanguranketha": (7.170, 80.780),
    "Bandarawela": (6.830, 80.990), "Badulla": (6.990, 81.055), "Welimada": (6.900, 80.910),
    "Passara": (6.935, 81.150), "Mahiyanganaya": (7.320, 81.000), "Viyaluwa": (7.150, 81.150),
}
TOWN_ZONES = ("Nuwara Eliya", "Hatton")  # where many teachers' families live (assumption)
TYPE_STUDENTS = {"1AB": 1100, "1C": 550, "Type2": 280, "Type3": 110}  # starting enrolment before raking
CLASS_P = {  # P(school class | MoE type): synthetic, the Board's real classification is not public
    "1AB": {"more_popular": .35, "popular": .45, "non_popular": .20},
    "1C": {"popular": .35, "non_popular": .40, "difficult": .25},
    "Type2": {"popular": .10, "non_popular": .35, "difficult": .40, "very_difficult": .15},
    "Type3": {"popular": .05, "non_popular": .25, "difficult": .45, "very_difficult": .25},
}
# Relative vacancy propensity; scaled so the district vacancy share hits the calibration target.
VACANCY = {"more_popular": .00, "popular": .03, "non_popular": .10, "difficult": .20, "very_difficult": .30}
SHORTAGE_SUBJECTS = {"maths", "science", "english", "ict", "al_maths", "al_physics", "al_chemistry", "al_biology", "al_tech"}
SECONDARY_W = {"maths": .17, "science": .15, "english": .13, "first_language": .15, "history": .10, "religion": .10, "ict": .08}
SECONDARY_CORE = ("maths", "science", "english", "first_language")
AL_SCIENCE = ["al_maths", "al_physics", "al_chemistry", "al_biology"]
AL_OTHER = ["al_commerce", "al_arts"]
AL_STUDENTS_PER_TEACHER = 12.0
REASONS = [("spouse", .35), ("children_schooling", .20), ("medical", .12), ("hardship_service", .18), ("other", .15)]
MIN_SERVICE = {"difficult": 3, "very_difficult": 3, "non_popular": 4}
FALLBACK = {"recruit_ratio": 0.6, "vacancy_rate": None, "required_places": None}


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


def _load_json(name: str, district: str) -> dict[str, Any] | None:
    p = DERIVED / name
    if not p.exists():
        return None
    d = json.loads(p.read_text("utf-8"))
    return d if d.get("district") == district else None


def _span(span: str) -> tuple[int, int]:
    nums = [int(x) for x in span.replace("Grd", "").replace(" ", "").split("-") if x.isdigit()]
    return (nums[0], nums[1]) if len(nums) == 2 else (1, 13)


def _largest_remainder(weights: list[float], total: int, minimum: int = 0) -> list[int]:
    if not weights:
        return []
    total = max(total, minimum * len(weights))
    s = sum(weights) or 1.0
    raw = [minimum + (total - minimum * len(weights)) * w / s for w in weights]
    base = [int(math.floor(x)) for x in raw]
    rem = total - sum(base)
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - base[i]), i))
    for i in order[:rem]:
        base[i] += 1
    return base


# --------------------------------------------------------------------------- generator


def generate(district: str = "Nuwara Eliya", seed: int = 2026, apply_rate: float = 1.0,
             recruit_ratio: float | None = None, calibrated: bool = True) -> dict[str, Any]:
    rng = random.Random(seed)
    raw = load_schools(district)
    cal = _load_json("calibration.json", district) if calibrated else None
    geo = (_load_json("schools_geo.json", district) or {}).get("schools", {}) if calibrated else {}
    est = {k: v["value"] for k, v in cal["estimate"].items()} if cal else {}
    real = cal["real"] if cal else {}
    if recruit_ratio is None:
        recruit_ratio = est.get("recruit_ratio", FALLBACK["recruit_ratio"])
    zones = sorted({r["zone"] for r in raw})

    # ---- schools: class, location, starting enrolment
    schools: list[School] = []
    meta: dict[str, dict[str, Any]] = {}
    loc_source: dict[str, int] = {}
    for r in raw:
        cls = _pick(rng, CLASS_P.get(r["type"], CLASS_P["Type3"]))
        g = geo.get(r["census_no"])
        if g and g["source"] == "osm":
            lat, lon, src = g["lat"], g["lon"], "osm"
        elif g:  # division centroid: spread schools ~1 km so they don't stack (synthetic offset)
            (lat, lon), src = _jitter(rng, (g["lat"], g["lon"]), 0.01), g["source"]
        else:
            (lat, lon), src = _jitter(rng, ZONE_CENTRE.get(r["zone"], (7.0, 80.8))), "zone_centroid"
        loc_source[src] = loc_source.get(src, 0) + 1
        students0 = max(30, int(rng.lognormvariate(math.log(TYPE_STUDENTS.get(r["type"], 150)), 0.35)))
        sid = f"S{r['census_no']}"
        meta[sid] = {"row": r, "class": cls, "lat": lat, "lon": lon, "students": float(students0), "loc_source": src}

    # ---- cells (school, medium) with starting enrolment split evenly across the school's mediums
    cells: dict[tuple[str, str], float] = {}
    for sid, m in meta.items():
        meds = [x for x in ("S", "T") if x in m["row"]["medium"]] or ["S"]
        for x in meds:
            cells[(sid, {"S": "si", "T": "ta"}[x])] = m["students"] / len(meds)

    # ---- rake enrolment to the real provincial totals by school type and by medium (IPF)
    if cal:
        t_type = est["provincial_students_by_type"]
        t_med = est["provincial_students_by_medium"]
        tot = sum(t_type.values())
        t_med = {k: v * tot / sum(t_med.values()) for k, v in t_med.items()}  # bilingual students folded in
        for _ in range(40):
            for typ, target in t_type.items():
                keys = [k for k in cells if meta[k[0]]["row"]["type"] == typ]
                cur = sum(cells[k] for k in keys)
                if cur:
                    for k in keys:
                        cells[k] *= target / cur
            for med, target in t_med.items():
                keys = [k for k in cells if k[1] == med]
                cur = sum(cells[k] for k in keys)
                if cur:
                    for k in keys:
                        cells[k] *= target / cur
    for sid in meta:
        meta[sid]["students"] = sum(v for k, v in cells.items() if k[0] == sid)

    # ---- A/L enrolment per cell (grade-13 schools), scaled to the real provincial A/L totals by medium
    al: dict[tuple[str, str], float] = {}
    for k, v in cells.items():
        lo, hi = _span(meta[k[0]]["row"]["span"])
        if hi >= 13:
            al[k] = v * 0.15
    if cal:
        for med, target in est["provincial_al_students_by_medium"].items():
            keys = [k for k in al if k[1] == med]
            cur = sum(al[k] for k in keys)
            if cur:
                for k in keys:
                    al[k] = min(cells[k] * 0.45, al[k] * target / cur)

    for sid, m in meta.items():
        schools.append(School(sid, m["row"]["name"], m["row"]["zone"], m["class"], m["lat"], m["lon"],
                              division=m["row"]["division"], students=int(round(m["students"]))))
    school_by = {s.id: s for s in schools}
    str_by_type = real.get("national_students_per_teacher_by_type", {"1AB": 19.4, "1C": 15.2, "Type2": 11.4, "Type3": 17.4})

    # ---- posts: float need per (cell, subject) from STR, then one global scale k fitted to required places
    specs: list[tuple[str, str, str, str, float, int]] = []  # school, subject, medium, level, need, students_served
    for (sid, med), stu in sorted(cells.items()):
        r = meta[sid]["row"]
        lo, hi = _span(r["span"])
        has_en = "E" in r["medium"]
        need_total = stu / str_by_type.get(r["type"], 15.0)
        al_stu = al.get((sid, med), 0.0)
        rest = max(0.0, stu - al_stu)
        prim_g = max(0, min(5, hi) - lo + 1) if lo <= 5 else 0
        sec_g = max(0, min(11, hi) - max(6, lo) + 1) if hi >= 6 else 0
        g = (prim_g + sec_g) or 1
        prim_stu, sec_stu = rest * prim_g / g, rest * sec_g / g
        al_need = al_stu / AL_STUDENTS_PER_TEACHER
        base_need = max(0.0, need_total - al_need)
        if prim_stu:
            specs.append((sid, "primary", med, "primary", base_need * prim_stu / (rest or 1), int(prim_stu)))
        if sec_stu:
            sec_need = base_need * sec_stu / (rest or 1)
            for subj, w in SECONDARY_W.items():
                if subj == "ict" and hi < 11:
                    continue
                m2 = "en" if has_en and subj in ("maths", "science") and med == "si" else med
                specs.append((sid, subj, m2, "secondary", sec_need * w, int(sec_stu)))
        if al_stu:
            streams = AL_OTHER + (AL_SCIENCE if r["type"] == "1AB" else [])
            for subj in streams:
                specs.append((sid, subj, med, "al", al_need / len(streams), int(al_stu)))

    def build(k: float) -> list[Post]:
        out: dict[str, Post] = {}
        for sid, subj, med, lvl, need, served in specs:
            n = need * k
            core = subj == "primary" or subj in SECONDARY_CORE or lvl == "al"
            if n < 0.5 and not core:
                continue
            req = max(1, int(math.floor(n + 0.5)))
            p = Post(sid, subj, med, lvl, req, served)
            if p.id in out:  # same post id from two cells (english-medium split): merge
                q = out[p.id]
                p = Post(sid, subj, med, lvl, q.required + req, q.students_served + served)
            out[p.id] = p
        return list(out.values())

    target_req = est.get("required_places_provincial")
    if target_req:
        lo_k, hi_k = 0.2, 5.0
        for _ in range(40):
            mid = (lo_k + hi_k) / 2
            if sum(p.required for p in build(mid)) < target_req:
                lo_k = mid
            else:
                hi_k = mid
        k_fit = (lo_k + hi_k) / 2
    else:
        k_fit = 1.0
    posts = build(k_fit)

    # ---- vacancies: relative propensities scaled to the calibrated district vacancy share
    def prop(p: Post) -> float:
        return VACANCY[school_by[p.school_id].school_class] + (0.08 if p.subject in SHORTAGE_SUBJECTS else 0) + \
            (0.05 if p.medium == "ta" else 0)

    target_vac = est.get("vacancy_rate")
    scale = 1.0
    if target_vac:
        tot_req = sum(p.required for p in posts)
        lo_s, hi_s = 0.0, 10.0
        for _ in range(50):
            mid = (lo_s + hi_s) / 2
            if sum(p.required * min(0.9, prop(p) * mid) for p in posts) / tot_req < target_vac:
                lo_s = mid
            else:
                hi_s = mid
        scale = (lo_s + hi_s) / 2

    # ---- home areas: education divisions, centroid of their schools
    div_pts: dict[str, list[tuple[float, float]]] = {}
    for s in schools:
        div_pts.setdefault(s.division, []).append((s.lat, s.lon))
    home_area = {d: (sum(p[0] for p in v) / len(v), sum(p[1] for p in v) / len(v)) for d, v in sorted(div_pts.items())}
    town_divs = sorted({s.division for s in schools if s.zone in TOWN_ZONES}) or sorted(home_area)
    all_divs = sorted(home_area)

    teachers: list[Teacher] = []
    for p in posts:
        s = school_by[p.school_id]
        vac = min(0.9, prop(p) * scale)
        n = sum(1 for _ in range(p.required) if rng.random() > vac)
        if s.school_class in ("more_popular", "popular") and rng.random() < 0.08:
            n += 1  # mild overstaffing in popular schools (News 1st, Jul 2025)
        for _ in range(n):
            teachers.append(_teacher(rng, len(teachers), p, s, home_area, town_divs, all_divs))

    # ---- requests
    by_key: dict[tuple[str, str, str], list[Post]] = {}
    for p in posts:
        by_key.setdefault((p.subject, p.medium, p.level), []).append(p)
    post_by = {p.id: p for p in posts}
    for t in teachers:
        cur = post_by[t.post_id]
        s = school_by[cur.school_id]
        d_home = haversine_km(t.home, (s.lat, s.lon))
        eligible = t.years_at_station >= MIN_SERVICE.get(s.school_class, 0)
        p_apply = (0.65 if d_home > 15 else 0.12) * (1.0 if eligible else 0.35) * apply_rate
        if rng.random() > p_apply:
            continue
        cands = [q for q in by_key[(cur.subject, cur.medium, cur.level)] if q.school_id != cur.school_id]
        cands.sort(key=lambda q: haversine_km(t.home, (school_by[q.school_id].lat, school_by[q.school_id].lon)) + rng.uniform(0, 6))
        prefs = tuple(dict.fromkeys(q.school_id for q in cands[: rng.randint(2, 5)]))
        if not prefs:
            continue
        reason = _pick(rng, REASONS)
        t.request = Request(prefs, reason, evidence_ok=(reason != "medical" or rng.random() < 0.8),
                            years_waited=round(max(0.0, t.years_at_station - MIN_SERVICE.get(s.school_class, 0)) * rng.uniform(0.3, 1.0), 1))

    # ---- recruits: recruit_ratio of vacancies in posts open to first appointments (NTTP 3.4 iii)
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
                d = rng.choice(all_divs)
                recruits.append(Recruit(f"R{len(recruits) + 1:04d}", p.subject, p.medium, p.level,
                                        _jitter(rng, home_area[d], 0.02), merit=round(rng.uniform(40, 95), 1),
                                        home_area=f"HA:{d}", audit=_audit(rng, p.medium)))

    road = _load_json("road_km.json", district) if calibrated else None
    return {
        "district": district, "seed": seed, "synthetic": True,
        "meta": {
            "calibrated": bool(cal), "required_places": sum(p.required for p in posts),
            "required_places_target": target_req, "vacancy_rate_target": target_vac,
            "vacancy_scale": round(scale, 4), "post_scale_k": round(k_fit, 4), "recruit_ratio": recruit_ratio,
            "location_sources": loc_source, "home_areas": {f"HA:{d}": list(c) for d, c in home_area.items()},
            "provincial_teachers_target": est.get("provincial_teachers"),
        },
        "schools": [asdict(s) for s in schools],
        "posts": [asdict(p) for p in posts],
        "teachers": [_t_json(t) for t in teachers],
        "recruits": [asdict(r) for r in recruits],
        "road_km": (road or {}).get("km", {}),
    }


def _audit(rng: random.Random, medium: str) -> dict[str, str]:
    return {"gender": "f" if rng.random() < 0.77 else "m",
            "ethnicity": ("tamil" if medium == "ta" else "sinhala") if rng.random() < 0.95 else "other"}


def _teacher(rng: random.Random, i: int, p: Post, s: School, home_area: dict[str, tuple[float, float]],
             town_divs: list[str], all_divs: list[str]) -> Teacher:
    hard = s.school_class in ("difficult", "very_difficult")
    u = rng.random()
    if hard and u < 0.45:
        d = rng.choice(town_divs)  # families in town, posted to a hardship school
    elif u < 0.75:
        d = s.division
    else:
        d = rng.choice(all_divs)
    home = _jitter(rng, home_area[d], 0.02)
    yrs = round(min(18.0, rng.expovariate(1 / (7.0 if hard else 5.0))) + 0.5, 1)
    service = round(yrs + rng.uniform(0, 15), 1)
    age = min(59, int(23 + service + rng.uniform(0, 6)))
    hy: dict[str, float] = {}
    if hard:
        hy[s.school_class] = yrs
    return Teacher(f"T{i + 1:05d}", p.id, yrs, home, age=age, pregnant=(age < 40 and rng.random() < 0.03),
                   hardship_years=hy, service_years=service, home_area=f"HA:{d}", audit=_audit(rng, p.medium))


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
    road = {tuple(k.split("|", 1)): float(v) for k, v in (data.get("road_km") or {}).items()}
    return Instance(data["district"], schools, posts, teachers, recruits, road)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--district", default="Nuwara Eliya", choices=sorted(MOE))
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--uncalibrated", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    data = generate(a.district, a.seed, calibrated=not a.uncalibrated)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(data, ensure_ascii=False))
    n_req = sum(1 for t in data["teachers"] if t["request"])
    m = data["meta"]
    print(f"{a.district}: {len(data['schools'])} schools, {len(data['posts'])} posts, {m['required_places']} places "
          f"(target {m['required_places_target']}), {len(data['teachers'])} teachers (target {m['provincial_teachers_target']}), "
          f"{n_req} applicants, {len(data['recruits'])} recruits; locations {m['location_sources']} -> {a.out}")


if __name__ == "__main__":
    main()
