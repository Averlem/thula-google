"""Demo data: seed synthetic people on the real school list, and load a solver Instance from the store.

`requests` is the source of truth for transfer requests, so requests made through Sahaya / intake change the
next plan. Teachers without a request (or with an unconfirmed one) stay where they are.
"""

from __future__ import annotations

import uuid

import json
import threading
from dataclasses import asdict
from typing import Any

from thula.config import REPO, settings
from thula.solver.model import Instance, Post, Recruit, Request, School, Teacher
from thula.store import Store, now_iso

# "meta" first: a reset that stops halfway leaves no meta, so the next request reseeds (ensure_seeded) instead of
# serving half-deleted data as if it were seeded.
DEMO_COLLECTIONS = ("meta", "schools", "posts", "teachers", "recruits", "requests", "appeals", "plans", "plan_items",
                    "plan_chains", "scenarios", "letters", "jobs", "rules", "rulebooks", "circulars",
                    "circular_pages", "clauses", "staffing_confirmations", "assistant_sessions")
CORE_COLLECTIONS = ("schools", "posts", "teachers", "recruits")
ACTIVE_REQUEST = ("submitted", "confirmed")
GOLD_RULEBOOK = REPO / "data" / "rulebooks" / "nttp-2007.gold.json"

_cache: dict[str, Any] = {}
_lock = threading.Lock()


def seed_demo(store: Store, *, district: str | None = None, seed: int | None = None,
              data: dict[str, Any] | None = None) -> dict[str, Any]:
    from thula.service import rulebooks

    s = settings()
    district, seed = district or s.district, seed if seed is not None else s.seed
    generated = data is None
    if data is None:
        from thula import synth

        data = synth.generate(district, seed)
    district = data.get("district", district)
    prev = store.get("meta", "demo") or {}
    # The synthetic district is deterministic per (district, seed): when it is unchanged its documents are
    # overwritten below instead of deleted first, so a reset never leaves the district empty.
    same = generated and prev.get("district") == district and prev.get("seed") == seed
    store.clear([c for c in DEMO_COLLECTIONS if not (same and c in CORE_COLLECTIONS)])
    store.put_many("schools", {x["id"]: x for x in data["schools"]})
    store.put_many("posts", {Post(**x).id: x for x in data["posts"]})
    teachers, reqs = {}, {}
    for t in data["teachers"]:
        t = dict(t)
        r = t.pop("request")
        teachers[t["id"]] = t
        if r:
            reqs[t["id"]] = r | {"teacher_id": t["id"], "status": "confirmed", "source": "synthetic",
                                 "language": "ta" if t["post_id"].split("|")[2] == "ta" else "si",
                                 "created_at": now_iso()}
    store.put_many("teachers", teachers)
    store.put_many("requests", reqs)
    store.put_many("recruits", {r["id"]: r for r in data["recruits"]})
    rulebooks.seed_gold(store)
    clauses = index_repo_circular(store)
    store.put("meta", "demo", {"district": district, "seed": seed, "seeded_at": now_iso(), "synthetic": True,
                               "seed_id": uuid.uuid4().hex,
                               "data_version": now_iso()})
    store.audit("system", "seed_demo", f"district:{district}", {"seed": seed, "clauses_indexed": clauses})
    invalidate()
    return {"district": district, "seed": seed, "schools": len(data["schools"]), "posts": len(data["posts"]),
            "teachers": len(teachers), "requests": len(reqs), "recruits": len(data["recruits"])}


def ensure_seeded(store: Store) -> None:
    if store.get("meta", "demo") is None:
        seed_demo(store)


def invalidate() -> None:
    with _lock:
        _cache.clear()


def data_version(store: Store) -> str:
    m = store.get("meta", "demo") or {}
    return m.get("data_version", "none")


def bump_version(store: Store) -> None:
    # Unique per change: a timestamp alone repeats within a second, and other instances would keep a stale cache.
    import uuid

    store.put("meta", "demo", {"data_version": f"{now_iso()}~{uuid.uuid4().hex[:8]}"}, merge=True)
    invalidate()


def load_instance(store: Store) -> Instance:
    ensure_seeded(store)
    ver = data_version(store)
    with _lock:
        hit = _cache.get("instance")
        if hit and hit[0] == ver:
            return hit[1]
    schools = {d["id"]: School(**{k: v for k, v in d.items() if k in School.__dataclass_fields__})
               for d in store.query("schools")}
    posts = {}
    for d in store.query("posts"):
        p = Post(**{k: v for k, v in d.items() if k in Post.__dataclass_fields__})
        posts[p.id] = p
    reqs = {d["teacher_id"]: d for d in store.query("requests") if d.get("status") in ACTIVE_REQUEST}
    teachers = []
    for d in sorted(store.query("teachers"), key=lambda x: x["id"]):
        f = {k: v for k, v in d.items() if k in Teacher.__dataclass_fields__ and k != "request"}
        f["home"] = tuple(f["home"])
        r = reqs.get(d["id"])
        req = Request(tuple(r["preferred_schools"][:5]), r.get("reason", "other"), bool(r.get("evidence_ok", True)),
                      float(r.get("years_waited", 0.0))) if r else None
        teachers.append(Teacher(**f, request=req))
    recruits = []
    for d in sorted(store.query("recruits"), key=lambda x: x["id"]):
        f = {k: v for k, v in d.items() if k in Recruit.__dataclass_fields__}
        f["home"] = tuple(f["home"])
        recruits.append(Recruit(**f))
    meta = store.get("meta", "demo") or {}
    inst = Instance(meta.get("district", settings().district), schools, posts, teachers, recruits)
    with _lock:
        _cache["instance"] = (ver, inst)
    return inst


def teacher_json(t: Teacher) -> dict[str, Any]:
    d = asdict(t)
    d.pop("audit", None)  # protected attributes never leave the server
    return d


def gold_rules() -> list[dict[str, Any]]:
    return json.loads(GOLD_RULEBOOK.read_text("utf-8"))["rules"]


def index_repo_circular(store: Store, language: str = "en") -> int:
    """Register circular 20/2007 from the repo and index its clauses for search and Sahaya citations.

    Uses the checked-in page transcription (no OCR call). Rules are not recompiled: the gold rulebook is seeded.
    """
    from pathlib import Path as _P

    from thula.compiler.compile import register_repo_circular
    from thula.compiler.ocr import ocr_circular
    from thula.compiler.segment import segment
    from thula.retrieval.index import index_clauses

    cid = register_repo_circular(store, language=language, actor="seed")
    circ = store.get("circulars", cid) or {}
    ocr = ocr_circular(_P(circ["local_path"]), language=language, circular_no=circ["circular_no"],
                       document=circ["document"], engine="fixture")
    store.put_many("circular_pages", {f"{cid}:{pg['page']}": {"circular_id": cid, **pg} for pg in ocr["pages"]})
    store.put("circulars", cid, {"pages": len(ocr["pages"]), "ocr_engine": ocr["engine"]}, merge=True)
    return index_clauses(segment(ocr), circular_id=cid, store=store)
