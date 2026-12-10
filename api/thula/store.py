"""Document store: Firestore in the cloud, an in-memory store (optionally JSON-backed) locally.

Collections (project doc §4.5): rulebooks, rules, clauses, schools, posts, teachers, recruits, requests, appeals,
scenarios, plans, letters, audit_log, circulars, jobs.
Rules live in `rules` with a `rulebook_id` field (flat, simpler to query than a subcollection).
`audit_log` is append-only: use Store.audit(), never put().
"""

from __future__ import annotations

import json
import math
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Protocol

Where = tuple[str, str, Any]  # (field, op, value); ops: == != < <= > >= in array_contains


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store(Protocol):
    def get(self, coll: str, doc_id: str) -> dict[str, Any] | None: ...
    def put(self, coll: str, doc_id: str, doc: dict[str, Any], *, merge: bool = False) -> None: ...
    def add(self, coll: str, doc: dict[str, Any]) -> str: ...
    def put_many(self, coll: str, docs: dict[str, dict[str, Any]]) -> None: ...
    def delete(self, coll: str, doc_id: str) -> None: ...
    def query(self, coll: str, where: Iterable[Where] = (), order_by: str | None = None,
              descending: bool = False, limit: int | None = None) -> list[dict[str, Any]]: ...
    def nearest(self, coll: str, field: str, vector: list[float], k: int = 5,
                where: Iterable[Where] = ()) -> list[tuple[dict[str, Any], float]]: ...
    def audit(self, actor: str, action: str, target: str, detail: dict[str, Any] | None = None) -> str: ...
    def clear(self, colls: Iterable[str]) -> None: ...


def _match(doc: dict[str, Any], where: Iterable[Where]) -> bool:
    for f, op, v in where:
        x = doc.get(f)
        ok = {
            "==": lambda: x == v, "!=": lambda: x != v, "<": lambda: x is not None and x < v,
            "<=": lambda: x is not None and x <= v, ">": lambda: x is not None and x > v,
            ">=": lambda: x is not None and x >= v, "in": lambda: x in v,
            "array_contains": lambda: isinstance(x, list) and v in x,
        }[op]()
        if not ok:
            return False
    return True


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class MemoryStore:
    """Thread-safe in-memory store. With `path`, every write is flushed to one JSON file (local dev)."""

    def __init__(self, path: Path | None = None) -> None:
        self._d: dict[str, dict[str, dict[str, Any]]] = {}
        self._lock = threading.RLock()
        self._path = path
        if path and path.exists():
            self._d = json.loads(path.read_text("utf-8"))

    def _flush(self) -> None:
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._d, ensure_ascii=False), "utf-8")
            tmp.replace(self._path)

    def get(self, coll, doc_id):
        with self._lock:
            d = self._d.get(coll, {}).get(doc_id)
            return dict(d, id=doc_id) if d is not None else None

    def put(self, coll, doc_id, doc, *, merge=False):
        if coll == "audit_log":
            raise PermissionError("audit_log is append-only; use audit()")
        with self._lock:
            c = self._d.setdefault(coll, {})
            body = {k: v for k, v in doc.items() if k != "id"}
            c[doc_id] = (c.get(doc_id, {}) | body) if merge else body
            self._flush()

    def add(self, coll, doc):
        doc_id = uuid.uuid4().hex[:20]
        self.put(coll, doc_id, doc)
        return doc_id

    def put_many(self, coll, docs):
        if coll == "audit_log":
            raise PermissionError("audit_log is append-only; use audit()")
        with self._lock:
            c = self._d.setdefault(coll, {})
            for doc_id, doc in docs.items():
                c[doc_id] = {k: v for k, v in doc.items() if k != "id"}
            self._flush()

    def delete(self, coll, doc_id):
        with self._lock:
            self._d.get(coll, {}).pop(doc_id, None)
            self._flush()

    def query(self, coll, where=(), order_by=None, descending=False, limit=None):
        where = list(where)
        with self._lock:
            rows = [dict(v, id=k) for k, v in self._d.get(coll, {}).items() if _match(v, where)]
        if order_by:
            rows.sort(key=lambda r: (r.get(order_by) is None, r.get(order_by)), reverse=descending)
        return rows[:limit] if limit else rows

    def nearest(self, coll, field, vector, k=5, where=()):
        rows = self.query(coll, where)
        scored = [(r, cosine(vector, r[field])) for r in rows if r.get(field)]
        scored.sort(key=lambda t: -t[1])
        return scored[:k]

    def audit(self, actor, action, target, detail=None):
        with self._lock:
            doc_id = uuid.uuid4().hex[:20]
            self._d.setdefault("audit_log", {})[doc_id] = {
                "at": now_iso(), "actor": actor, "action": action, "target": target, "detail": detail or {}}
            self._flush()
            return doc_id

    def clear(self, colls):
        with self._lock:
            for c in colls:
                self._d.pop(c, None)
            self._flush()


class FirestoreStore:
    """Firestore (Native) implementation. Vector search uses find_nearest with COSINE distance."""

    def __init__(self, project: str, database: str = "(default)") -> None:
        from google.cloud import firestore

        self._fs = firestore
        self.db = firestore.Client(project=project, database=database)

    def get(self, coll, doc_id):
        snap = self.db.collection(coll).document(doc_id).get()
        return dict(snap.to_dict(), id=snap.id) if snap.exists else None

    def put(self, coll, doc_id, doc, *, merge=False):
        if coll == "audit_log":
            raise PermissionError("audit_log is append-only; use audit()")
        body = {k: v for k, v in doc.items() if k != "id"}
        if "embedding" in body and isinstance(body["embedding"], list):
            from google.cloud.firestore_v1.vector import Vector
            body["embedding"] = Vector(body["embedding"])
        self.db.collection(coll).document(doc_id).set(body, merge=merge)

    def add(self, coll, doc):
        doc_id = uuid.uuid4().hex[:20]
        self.put(coll, doc_id, doc)
        return doc_id

    def put_many(self, coll, docs):
        if coll == "audit_log":
            raise PermissionError("audit_log is append-only; use audit()")
        bw = self.db.bulk_writer()
        for doc_id, doc in docs.items():
            bw.set(self.db.collection(coll).document(doc_id), {k: v for k, v in doc.items() if k != "id"})
        bw.close()

    def delete(self, coll, doc_id):
        self.db.collection(coll).document(doc_id).delete()

    def query(self, coll, where=(), order_by=None, descending=False, limit=None):
        from google.cloud.firestore_v1.base_query import FieldFilter

        q = self.db.collection(coll)
        for f, op, v in where:
            q = q.where(filter=FieldFilter(f, op, v))
        if order_by:
            q = q.order_by(order_by, direction=self._fs.Query.DESCENDING if descending else self._fs.Query.ASCENDING)
        if limit:
            q = q.limit(limit)
        return [dict(_plain(s.to_dict()), id=s.id) for s in q.stream()]

    def nearest(self, coll, field, vector, k=5, where=()):
        from google.cloud.firestore_v1.base_query import FieldFilter
        from google.cloud.firestore_v1.base_vector_query import DistanceMeasure
        from google.cloud.firestore_v1.vector import Vector

        q = self.db.collection(coll)
        for f, op, v in where:
            q = q.where(filter=FieldFilter(f, op, v))
        vq = q.find_nearest(vector_field=field, query_vector=Vector(vector), distance_measure=DistanceMeasure.COSINE,
                            limit=k, distance_result_field="_distance")
        out = []
        for s in vq.stream():
            d = _plain(s.to_dict())
            out.append((dict(d, id=s.id), 1.0 - float(d.pop("_distance", 1.0))))
        return out

    def audit(self, actor, action, target, detail=None):
        doc_id = uuid.uuid4().hex[:20]
        self.db.collection("audit_log").document(doc_id).set(
            {"at": now_iso(), "actor": actor, "action": action, "target": target, "detail": detail or {}})
        return doc_id

    def clear(self, colls):
        for c in colls:
            if c == "audit_log":
                continue
            # Bulk, parallel deletes: one request per document took minutes for large collections (plan_items) and
            # the nightly reset hit Cloud Run's request timeout halfway (10 Dec 2026).
            self.db.recursive_delete(self.db.collection(c))


def _plain(d: dict[str, Any]) -> dict[str, Any]:
    from google.cloud.firestore_v1.vector import Vector

    return {k: (list(v) if isinstance(v, Vector) else v) for k, v in d.items()}


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        from thula.config import settings

        s = settings()
        _store = FirestoreStore(s.project) if s.mode == "cloud" else MemoryStore(s.local_data_dir / "store.json"
                                                                                if s.local_data_dir else None)
    return _store


def set_store(store: Store) -> None:
    """Tests inject a fresh MemoryStore."""
    global _store
    _store = store
