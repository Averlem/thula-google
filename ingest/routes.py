"""Road distances with the Google Maps Routes API (computeRouteMatrix), cached. Cloud only: not run in the prototype.

Only pairs needed by the engine are requested: home area (education division centroid) x school, and only when
the straight-line distance is within the 60 km planning radius. A budget guard refuses any run above
MAX_ELEMENTS elements, because Route Matrix is billed per element.

Run (cloud):  python -m ingest.routes --district "Nuwara Eliya" --key-from-env MAPS_SERVER_KEY
Output:       data/derived/road_km.json  {"district": ..., "km": {"<home_area>|<school_id>": km}}  (Instance.road_km)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import time
import urllib.request
from pathlib import Path
from typing import Any, Iterable

REPO = Path(__file__).resolve().parents[1]
CACHE = REPO / "data" / "derived" / "road_km.json"
ENDPOINT = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
MAX_ELEMENTS = 10_000
RADIUS_KM = 60.0
BATCH = 25  # 25 x 25 = 625 elements, the per-request limit for traffic-unaware matrices

LatLon = tuple[float, float]


class BudgetExceeded(RuntimeError):
    pass


def haversine_km(a: LatLon, b: LatLon) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def needed_pairs(origins: dict[str, LatLon], dests: dict[str, LatLon], cached: dict[str, float],
                 radius_km: float = RADIUS_KM) -> list[tuple[str, str]]:
    return [(o, d) for o, oc in origins.items() for d, dc in dests.items()
            if f"{o}|{d}" not in cached and haversine_km(oc, dc) <= radius_km]


def guard(pairs: list[tuple[str, str]], max_elements: int = MAX_ELEMENTS) -> None:
    if len(pairs) > max_elements:
        raise BudgetExceeded(f"{len(pairs)} route-matrix elements requested; the budget guard allows {max_elements}")


def _waypoint(p: LatLon) -> dict[str, Any]:
    return {"waypoint": {"location": {"latLng": {"latitude": p[0], "longitude": p[1]}}}}


def _post(body: dict[str, Any], api_key: str) -> list[dict[str, Any]]:  # pragma: no cover - network
    req = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(), method="POST", headers={
        "Content-Type": "application/json", "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "originIndex,destinationIndex,distanceMeters,condition"})
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - fixed Google endpoint
        return json.loads(r.read())


def load_cache(district: str, cache_path: Path = CACHE) -> dict[str, float]:
    if not cache_path.exists():
        return {}
    d = json.loads(cache_path.read_text())
    return d.get("km", {}) if d.get("district") == district else {}


def compute(origins: dict[str, LatLon], dests: dict[str, LatLon], api_key: str, district: str, *,
            cache_path: Path = CACHE, max_elements: int = MAX_ELEMENTS) -> dict[str, float]:  # pragma: no cover
    cached = load_cache(district, cache_path)
    pairs = needed_pairs(origins, dests, cached)
    guard(pairs, max_elements)
    by_origin: dict[str, list[str]] = {}
    for o, d in pairs:
        by_origin.setdefault(o, []).append(d)
    o_ids = sorted(by_origin)
    for i in range(0, len(o_ids), BATCH):
        o_batch = o_ids[i:i + BATCH]
        d_batch = sorted({d for o in o_batch for d in by_origin[o]})
        for j in range(0, len(d_batch), BATCH):
            ds = d_batch[j:j + BATCH]
            body = {"origins": [_waypoint(origins[o]) for o in o_batch],
                    "destinations": [_waypoint(dests[d]) for d in ds], "travelMode": "DRIVE"}
            for el in _post(body, api_key):
                if el.get("condition") == "ROUTE_EXISTS" and "distanceMeters" in el:
                    cached[f"{o_batch[el['originIndex']]}|{ds[el['destinationIndex']]}"] = round(el["distanceMeters"] / 1000, 2)
            time.sleep(0.2)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({"district": district, "km": cached}, indent=0))
    return cached


def home_areas(schools: Iterable[dict[str, Any]]) -> dict[str, LatLon]:
    """Education-division centroids (the synthetic home areas)."""
    acc: dict[str, list[LatLon]] = {}
    for s in schools:
        acc.setdefault(s["division"], []).append((s["lat"], s["lon"]))
    return {f"HA:{k}": (sum(p[0] for p in v) / len(v), sum(p[1] for p in v) / len(v)) for k, v in acc.items()}


def main() -> None:  # pragma: no cover - cloud only
    ap = argparse.ArgumentParser()
    ap.add_argument("--district", default="Nuwara Eliya")
    ap.add_argument("--key-from-env", default="MAPS_SERVER_KEY")
    ap.add_argument("--dry-run", action="store_true", help="count elements only")
    a = ap.parse_args()
    from thula.synth import generate

    data = generate(a.district)
    origins = home_areas(data["schools"])
    dests = {s["id"]: (s["lat"], s["lon"]) for s in data["schools"]}
    pairs = needed_pairs(origins, dests, load_cache(a.district))
    print(f"{len(pairs)} elements needed (budget {MAX_ELEMENTS})")
    if a.dry_run:
        return
    compute(origins, dests, os.environ[a.key_from_env], a.district)


if __name__ == "__main__":
    main()
