"""Locate MoE schools using OpenStreetMap, with honest fallbacks.

1. Fetch amenity=school features in the district from the Overpass API (cached in data/raw/osm/).
2. Normalise names on both sides (MoE abbreviations such as M.V., M.M.V., T.V., T.M.V.; "Vidyalayam"/"Vithiyalayam";
   provincial prefixes like "CP/N/"; spelling slips like "collage").
3. Score candidates with rapidfuzz on the core name, a medium-word check (Tamil vs Sinhala), and distance from
   the zone office. Greedy one-to-one assignment by score.
4. Schools without an accepted match get the centroid of matched schools in the same education division
   (source "division_centroid"), else the zone office location (source "zone_centroid"). These are labelled
   and listed for review; they are not real locations.
Cloud-mode hooks (not run in the prototype): Google Geocoding fallback and Gemini Embedding name similarity.

Run:  python -m ingest.osm --district "Nuwara Eliya" [--fetch]
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw" / "osm"
DERIVED = REPO / "data" / "derived"
OVERPASS = "https://overpass-api.de/api/interpreter"
UA = "thula-research/0.1 (hackathon prototype)"

ZONE_CENTRE = {
    "Nuwara Eliya": (6.970, 80.770), "Hatton": (6.890, 80.595), "Walapane": (7.080, 80.870),
    "Kotmale": (7.040, 80.610), "Hanguranketha": (7.170, 80.780),
    "Bandarawela": (6.830, 80.990), "Badulla": (6.990, 81.055), "Welimada": (6.900, 80.910),
    "Passara": (6.935, 81.150), "Mahiyanganaya": (7.320, 81.000), "Viyaluwa": (7.150, 81.150),
}
ACCEPT = 85.0  # score at or above: accepted
REVIEW = 70.0  # between REVIEW and ACCEPT: kept as a candidate for human review, not used
MAX_ZONE_KM = 35.0

log = logging.getLogger("ingest.osm")


# --------------------------------------------------------------------------- names

_ABBREV = [
    (r"\bs\.?\s*m\.?\s*v\.?(?=\s|$)", " sinhala maha vidyalaya "),
    (r"\bb\.?\s*m\.?\s*v\.?(?=\s|$)", " balika maha vidyalaya "),
    (r"\bm\.?\s*m\.?\s*v\.?(?=\s|$)", " madya maha vidyalaya "),
    (r"\bt\.?\s*m\.?\s*v\.?(?=\s|$)", " tamil maha vidyalaya "),
    (r"\bm\.?\s*v\.?(?=\s|$)", " maha vidyalaya "),
    (r"\bk\.?\s*v\.?(?=\s|$)", " kanishta vidyalaya "),
    (r"\bp\.?\s*t\.?\s*v\.?(?=\s|$)", " primary tamil vidyalaya "),
    (r"\bp\.?\s*v\.?(?=\s|$)", " primary vidyalaya "),
    (r"\bp\.?\s*s\.?(?=\s|$)", " primary school "),
    (r"\bs\.?\s*v\.?(?=\s|$)", " sinhala vidyalaya "),
    (r"\bt\.?\s*v\.?(?=\s|$)", " tamil vidyalaya "),
    (r"\bc\.?\s*c\.?(?=\s|$)", " central college "),
    (r"\bv\.?(?=\s|$)", " vidyalaya "),
]
_SPELL = {
    "vidyalayam": "vidyalaya", "vithiyalayam": "vidyalaya", "vithyalayam": "vidyalaya", "vidyalayaya": "vidyalaya",
    "vithiyalaya": "vidyalaya", "vidhyalaya": "vidyalaya", "viddyalaya": "vidyalaya", "collage": "college",
    "collge": "college", "colledge": "college", "madhya": "madya", "maha": "maha", "navodya": "navodaya",
    "st": "saint", "sri": "sri", "no": "no",
}
GENERIC = {"maha", "madya", "vidyalaya", "kanishta", "primary", "school", "college", "central", "tamil", "sinhala",
           "the", "and", "of", "navodaya", "national", "vidyalayaya", "high", "secondary", "no"}
MEDIUM_WORDS = {"tamil": "ta", "sinhala": "si", "muslim": "ta"}


def normalise(name: str) -> str:
    s = name.lower()
    s = re.sub(r"^\s*(cp|n|np|up)\s*/\s*([a-z]+\s*/\s*)*", " ", s)  # provincial prefixes: CP/N/, CP/Kot/ ...
    s = s.replace("&", " and ")
    for pat, rep in _ABBREV:
        s = re.sub(pat, rep, s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\b0+(\d)", r"\1", s)  # "No-01" -> "no 1"
    toks = [_SPELL.get(t, t) for t in s.split()]
    return " ".join(toks)


def core(name_norm: str) -> str:
    """Distinctive part of a normalised name (place / saint / number), without generic school words."""
    return " ".join(t for t in name_norm.split() if t not in GENERIC) or name_norm


def medium_word(name_norm: str) -> str | None:
    for w, m in MEDIUM_WORDS.items():
        if w in name_norm.split():
            return m
    return None


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def score(moe: dict[str, Any], osm: dict[str, Any]) -> float:
    a, b = normalise(moe["name"]), normalise(osm["name"])
    ca, cb = core(a), core(b)
    # Blend: token_set alone scores 100 whenever one name is a subset of the other ("Gamini" vs "Gamini Model").
    core_sim = 0.5 * fuzz.token_set_ratio(ca, cb) + 0.5 * fuzz.token_sort_ratio(ca, cb)
    s = max(core_sim, 0.9 * fuzz.token_sort_ratio(a, b))
    if not set(ca.split()) & set(cb.split()) and fuzz.ratio(ca, cb) < 80:
        s = min(s, 60.0)  # no shared distinctive token: never accept on generic words alone
    ma, mb = medium_word(a), medium_word(b)
    medium = moe.get("medium", "")
    if mb and ((mb == "ta" and "T" not in medium) or (mb == "si" and "S" not in medium)):
        s -= 25
    elif ma and mb and ma == mb:
        s += 3
    if "national" in b.split() and moe.get("scope", "provincial") == "provincial":
        s -= 20  # the MoE list here is provincial schools only; national schools are a different list
    zc = ZONE_CENTRE.get(moe.get("zone", ""))
    if zc and haversine_km(zc, (osm["lat"], osm["lon"])) > MAX_ZONE_KM:
        s -= 15
    return max(0.0, min(100.0, s))


# --------------------------------------------------------------------------- overpass


def fetch(district: str, force: bool = False) -> list[dict[str, Any]]:
    RAW.mkdir(parents=True, exist_ok=True)
    cache = RAW / f"{district.lower().replace(' ', '-')}.overpass.json"
    if not cache.exists() or force:
        q = (f'[out:json][timeout:150];area["boundary"="administrative"]["name:en"~"{district} District"]->.a;'
             '(node["amenity"="school"](area.a);way["amenity"="school"](area.a);relation["amenity"="school"](area.a););'
             "out center tags;")
        req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(),
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=180) as r:  # noqa: S310 - fixed public endpoint
            cache.write_bytes(r.read())
    data = json.loads(cache.read_text("utf-8"))
    out = []
    for e in data.get("elements", []):
        tags = e.get("tags", {})
        name = tags.get("name:en") or tags.get("name")
        lat = e.get("lat", e.get("center", {}).get("lat"))
        lon = e.get("lon", e.get("center", {}).get("lon"))
        if name and lat is not None:
            out.append({"osm_id": f"{e['type']}/{e['id']}", "name": name, "name_si": tags.get("name:si"),
                        "name_ta": tags.get("name:ta"), "lat": float(lat), "lon": float(lon)})
    return out


# --------------------------------------------------------------------------- matching


def match(moe_rows: list[dict[str, Any]], osm_rows: list[dict[str, Any]]) -> dict[str, Any]:
    cands = []
    for m in moe_rows:
        for o in osm_rows:
            sc = score(m, o)
            if sc >= REVIEW:
                cands.append((sc, m["census_no"], o["osm_id"]))
    cands.sort(key=lambda t: (-t[0], t[1], t[2]))
    osm_by = {o["osm_id"]: o for o in osm_rows}
    taken_m, taken_o = set(), set()
    accepted: dict[str, dict[str, Any]] = {}
    review: list[dict[str, Any]] = []
    moe_by = {m["census_no"]: m for m in moe_rows}
    for sc, cn, oid in cands:
        if cn in taken_m or oid in taken_o:
            continue
        o = osm_by[oid]
        if sc >= ACCEPT:
            taken_m.add(cn)
            taken_o.add(oid)
            accepted[cn] = {"lat": o["lat"], "lon": o["lon"], "source": "osm", "match_score": round(sc, 1),
                            "osm_name": o["name"], "osm_id": oid}
        else:
            review.append({"census_no": cn, "moe_name": moe_by[cn]["name"], "osm_name": o["name"], "osm_id": oid,
                           "score": round(sc, 1)})
    return {"accepted": accepted, "review": review}


def locate(moe_rows: list[dict[str, Any]], accepted: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Accepted OSM matches, else division centroid of matched schools, else zone centroid."""
    div_pts: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for m in moe_rows:
        a = accepted.get(m["census_no"])
        if a:
            div_pts[m["division"]].append((a["lat"], a["lon"]))
    out = {}
    for m in moe_rows:
        cn = m["census_no"]
        if cn in accepted:
            out[cn] = accepted[cn]
        elif div_pts.get(m["division"]):
            pts = div_pts[m["division"]]
            out[cn] = {"lat": round(sum(p[0] for p in pts) / len(pts), 5), "lon": round(sum(p[1] for p in pts) / len(pts), 5),
                       "source": "division_centroid", "match_score": None, "osm_name": None, "n_division_matches": len(pts)}
        else:
            zc = ZONE_CENTRE.get(m["zone"], (7.0, 80.8))
            out[cn] = {"lat": zc[0], "lon": zc[1], "source": "zone_centroid", "match_score": None, "osm_name": None}
    return out


def quality(moe_rows: list[dict[str, Any]], osm_rows: list[dict[str, Any]], geo: dict[str, dict[str, Any]],
            review: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(moe_rows)
    by_src: dict[str, int] = defaultdict(int)
    for g in geo.values():
        by_src[g["source"]] += 1
    nulls = {f: sum(1 for m in moe_rows if not m.get(f)) / n if n else 0.0 for f in ("name", "zone", "division", "medium", "type")}
    return {
        "moe_rows": n, "osm_features_named": len(osm_rows), "located": len(geo),
        "by_source": dict(by_src), "osm_match_coverage": round(by_src.get("osm", 0) / n, 4) if n else 0.0,
        "review_candidates": len(review), "null_rates": {k: round(v, 4) for k, v in nulls.items()},
        "accept_threshold": ACCEPT, "review_threshold": REVIEW,
    }


# --------------------------------------------------------------------------- cloud hooks (not run in the prototype)


def geocode_fallback(name: str, address: str, district: str, api_key: str) -> tuple[float, float] | None:  # pragma: no cover
    """Google Geocoding API fallback for unmatched schools (cloud mode, key from Secret Manager)."""
    q = urllib.parse.urlencode({"address": f"{name}, {address}, {district}, Sri Lanka", "region": "lk", "key": api_key})
    with urllib.request.urlopen(f"https://maps.googleapis.com/maps/api/geocode/json?{q}", timeout=20) as r:  # noqa: S310
        res = json.loads(r.read()).get("results", [])
    if not res:
        return None
    loc = res[0]["geometry"]["location"]
    return loc["lat"], loc["lng"]


def embedding_similarity(a: list[str], b: list[str]) -> list[list[float]]:  # pragma: no cover
    """Gemini Embedding similarity between name lists (handles Sinhala/English spellings) via thula.ai."""
    from thula.ai import get_ai
    from thula.store import cosine

    ai = get_ai()
    ea, eb = ai.embed(a, task_type="SEMANTIC_SIMILARITY"), ai.embed(b, task_type="SEMANTIC_SIMILARITY")
    return [[cosine(x, y) for y in eb] for x in ea]


# --------------------------------------------------------------------------- main


def run(district: str = "Nuwara Eliya", fetch_remote: bool = False) -> dict[str, Any]:
    from thula.synth import load_schools

    moe_rows = load_schools(district)
    osm_rows = fetch(district, force=fetch_remote)
    m = match(moe_rows, osm_rows)
    geo = locate(moe_rows, m["accepted"])
    q = quality(moe_rows, osm_rows, geo, m["review"])
    DERIVED.mkdir(parents=True, exist_ok=True)
    slug = district.lower().replace(" ", "-")
    (DERIVED / "schools_geo.json").write_text(json.dumps({"district": district, "schools": geo}, indent=1, ensure_ascii=False))
    (DERIVED / "osm_review.json").write_text(json.dumps(m["review"], indent=1, ensure_ascii=False))
    qpath = DERIVED / "quality.json"
    allq = json.loads(qpath.read_text()) if qpath.exists() else {}
    allq[f"osm:{slug}"] = q
    qpath.write_text(json.dumps(allq, indent=1))
    return q


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--district", default="Nuwara Eliya")
    ap.add_argument("--fetch", action="store_true", help="re-query Overpass instead of using the cache")
    a = ap.parse_args()
    q = run(a.district, a.fetch)
    print(json.dumps(q, indent=1))


if __name__ == "__main__":
    main()
