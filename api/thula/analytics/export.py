"""Plan -> analytics rows -> BigQuery (cloud) or a SQLite mirror (local), plus the allowlisted views.

Rows carry no names and no person identifiers: movers are counted by group; `plan_moves.person_ref` is a salted
hash kept only in the base table (never exposed by a view) so a plan's rows can be de-duplicated.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from importlib import resources
from typing import Any

from thula.analytics.bundle import PlanBundle
from thula.analytics.fairness import fairness_report

# table -> [(column, BigQuery type)]
TABLES: dict[str, list[tuple[str, str]]] = {
    "plan_posts": [("plan_id", "STRING"), ("scenario_id", "STRING"), ("school_id", "STRING"), ("school_name", "STRING"),
                   ("zone", "STRING"), ("school_class", "STRING"), ("subject", "STRING"), ("medium", "STRING"),
                   ("level", "STRING"), ("required", "INT64"), ("staffed_before", "INT64"), ("staffed_after", "INT64"),
                   ("vacancies_before", "INT64"), ("vacancies_after", "INT64"), ("critical", "BOOL")],
    "plan_moves": [("plan_id", "STRING"), ("person_ref", "STRING"), ("person_kind", "STRING"), ("subject", "STRING"),
                   ("medium", "STRING"), ("level", "STRING"), ("from_school_id", "STRING"), ("to_school_id", "STRING"),
                   ("from_zone", "STRING"), ("to_zone", "STRING"), ("moved", "BOOL"), ("granted", "BOOL"),
                   ("pref_rank", "INT64"), ("years_band", "STRING"), ("chain_id", "STRING")],
    "plan_chains": [("plan_id", "STRING"), ("chain_id", "STRING"), ("kind", "STRING"), ("people_placed", "INT64"),
                    ("teachers_released", "INT64"), ("start_zone", "STRING")],
    "plan_metrics": [("plan_id", "STRING"), ("label", "STRING"), ("metric", "STRING"), ("value", "FLOAT64")],
    "plan_fairness": [("plan_id", "STRING"), ("dimension", "STRING"), ("group_name", "STRING"), ("places", "INT64"),
                      ("filled", "INT64"), ("fill_rate", "FLOAT64"), ("applicants", "INT64"), ("granted", "INT64"),
                      ("grant_rate", "FLOAT64")],
}

VIEWS = ("v_post_vacancies", "v_school_summary", "v_zone_summary", "v_moves_summary", "v_school_moves",
         "v_chains", "v_metrics", "v_fairness")


def _ref(person_id: str) -> str:
    salt = os.environ.get("THULA_ANALYTICS_SALT", "thula-demo")
    return hashlib.blake2b(f"{salt}:{person_id}".encode(), digest_size=8).hexdigest()


def _band(years: float | None) -> str | None:
    if years is None:
        return None
    return "0-4" if years < 5 else "5-9" if years < 10 else "10+"


def plan_rows(b: PlanBundle) -> dict[str, list[dict[str, Any]]]:
    inst = b.inst
    before = inst.initial_count()
    after = {pid: 0 for pid in inst.posts}
    for pid in b.assignment.values():
        if pid in after:
            after[pid] += 1
    posts = []
    for pid, p in inst.posts.items():
        s = inst.schools[p.school_id]
        posts.append({
            "plan_id": b.plan_id, "scenario_id": b.scenario_id, "school_id": s.id, "school_name": s.name, "zone": s.zone,
            "school_class": s.school_class, "subject": p.subject, "medium": p.medium, "level": p.level,
            "required": p.required, "staffed_before": before.get(pid, 0), "staffed_after": after[pid],
            "vacancies_before": max(0, p.required - before.get(pid, 0)),
            "vacancies_after": max(0, p.required - after[pid]), "critical": pid in b.critical_posts,
        })

    chain_of: dict[str, str] = {}
    chains = []
    for c in b.chains:
        for link in c.links:
            chain_of[link.person_id] = c.id
        first = c.links[0] if c.links else None
        start_post = (first.to_post if first and first.from_post is None else first.from_post) if first else None
        start_zone = inst.schools[inst.posts[start_post].school_id].zone if start_post in inst.posts else None
        chains.append({"plan_id": b.plan_id, "chain_id": c.id, "kind": c.kind, "people_placed": c.people_placed,
                       "teachers_released": c.teachers_released, "start_zone": start_zone})

    def zone_of(pid: str | None) -> str | None:
        return inst.schools[inst.posts[pid].school_id].zone if pid in inst.posts else None

    def school_of(pid: str | None) -> str | None:
        return inst.posts[pid].school_id if pid in inst.posts else None

    moves = []
    for t in inst.teachers:
        dest = b.assignment.get(t.id, t.post_id)
        applied = bool(t.request and t.request.preferred_schools)
        if not applied and dest == t.post_id:
            continue  # only applicants and movers
        p = inst.posts[t.post_id]
        rank = None
        if t.id in b.granted and dest in inst.posts and t.request:
            sid = inst.posts[dest].school_id
            rank = t.request.preferred_schools.index(sid) + 1 if sid in t.request.preferred_schools else None
        moves.append({
            "plan_id": b.plan_id, "person_ref": _ref(t.id), "person_kind": "teacher", "subject": p.subject,
            "medium": p.medium, "level": p.level, "from_school_id": p.school_id, "to_school_id": school_of(dest),
            "from_zone": zone_of(t.post_id), "to_zone": zone_of(dest), "moved": dest != t.post_id,
            "granted": t.id in b.granted, "pref_rank": rank, "years_band": _band(t.years_at_station),
            "chain_id": chain_of.get(t.id),
        })
    for r in inst.recruits:
        dest = b.assignment.get(r.id)
        moves.append({
            "plan_id": b.plan_id, "person_ref": _ref(r.id), "person_kind": "recruit", "subject": r.subject,
            "medium": r.medium, "level": r.level, "from_school_id": None, "to_school_id": school_of(dest),
            "from_zone": None, "to_zone": zone_of(dest), "moved": dest is not None, "granted": False,
            "pref_rank": None, "years_band": None, "chain_id": chain_of.get(r.id),
        })

    metrics = []
    for label, m in (b.metrics or {}).items():
        for k, v in m.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                continue
            metrics.append({"plan_id": b.plan_id, "label": label, "metric": k, "value": float(v)})

    fair = []
    for dim, d in fairness_report(inst, b.assignment, b.granted)["dimensions"].items():
        for g in d["groups"]:
            fair.append({"plan_id": b.plan_id, "dimension": dim, "group_name": g["group"], "places": g["places"],
                         "filled": g["filled"], "fill_rate": g["fill_rate"], "applicants": g["applicants"],
                         "granted": g["granted"], "grant_rate": g["grant_rate"]})
    return {"plan_posts": posts, "plan_moves": moves, "plan_chains": chains, "plan_metrics": metrics, "plan_fairness": fair}


def view_statements(create_view: str, views_prefix: str, base_prefix: str) -> list[str]:
    raw = resources.files("thula.analytics").joinpath("views.sql").read_text("utf-8")
    body = "\n".join(line for line in raw.splitlines() if not line.lstrip().startswith("--"))
    stmts = [s.strip() for s in body.split(";") if s.strip()]
    return [s.format(create_view=create_view, views=views_prefix, base=base_prefix) for s in stmts]


# ----------------------------------------------------------------------------- SQLite mirror (local)

_SQLITE_TYPES = {"STRING": "TEXT", "INT64": "INTEGER", "FLOAT64": "REAL", "BOOL": "INTEGER"}


class SqliteMirror:
    """In-memory SQLite copy of the analytics tables and views. Views are the only thing Ask Thula may read."""

    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            for t, cols in TABLES.items():
                self.conn.execute(f"CREATE TABLE {t} ({', '.join(f'{c} {_SQLITE_TYPES[ty]}' for c, ty in cols)})")
            for stmt in view_statements("CREATE VIEW IF NOT EXISTS", "", ""):
                self.conn.execute(stmt)
            self.conn.commit()
        self.plans: set[str] = set()

    def load(self, rows: dict[str, list[dict[str, Any]]]) -> None:
        plan_ids = {r["plan_id"] for rs in rows.values() for r in rs}
        with self.lock:
            for t, cols in TABLES.items():
                for pid in plan_ids:
                    self.conn.execute(f"DELETE FROM {t} WHERE plan_id = ?", (pid,))
                names = [c for c, _ in cols]
                self.conn.executemany(
                    f"INSERT INTO {t} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
                    [tuple(r.get(n) for n in names) for r in rows.get(t, [])])
            self.conn.commit()
        self.plans |= plan_ids

    def query(self, sql: str, params: dict[str, Any] | None = None) -> tuple[list[str], list[list[Any]]]:
        with self.lock:
            cur = self.conn.execute(sql, params or {})
            cols = [d[0] for d in cur.description or []]
            return cols, [list(r) for r in cur.fetchall()]


_mirror: SqliteMirror | None = None


def get_mirror() -> SqliteMirror:
    global _mirror
    if _mirror is None:
        _mirror = SqliteMirror()
    return _mirror


# ----------------------------------------------------------------------------- BigQuery (cloud)


class BigQueryExporter:
    def __init__(self, project: str, dataset: str, views_dataset: str, location: str) -> None:
        from google.cloud import bigquery

        self.bq = bigquery
        self.client = bigquery.Client(project=project, location=location)
        self.project, self.dataset, self.views_dataset = project, dataset, views_dataset

    def ensure_schema(self) -> None:
        for t, cols in TABLES.items():
            table = self.bq.Table(f"{self.project}.{self.dataset}.{t}",
                                  schema=[self.bq.SchemaField(c, ty) for c, ty in cols])
            self.client.create_table(table, exists_ok=True)
        for stmt in view_statements("CREATE OR REPLACE VIEW", f"`{self.project}.{self.views_dataset}`.",
                                    f"`{self.project}.{self.dataset}`."):
            self.client.query(stmt).result()

    def write(self, rows: dict[str, list[dict[str, Any]]]) -> None:
        plan_ids = sorted({r["plan_id"] for rs in rows.values() for r in rs})
        for t, cols in TABLES.items():
            ref = f"{self.project}.{self.dataset}.{t}"
            if plan_ids:
                self.client.query(f"DELETE FROM `{ref}` WHERE plan_id IN UNNEST(@ids)", job_config=self.bq.QueryJobConfig(
                    query_parameters=[self.bq.ArrayQueryParameter("ids", "STRING", plan_ids)])).result()
            if rows.get(t):
                cfg = self.bq.LoadJobConfig(schema=[self.bq.SchemaField(c, ty) for c, ty in cols],
                                            write_disposition="WRITE_APPEND")
                self.client.load_table_from_json(rows[t], ref, job_config=cfg).result()


def export_plan(b: PlanBundle) -> dict[str, int]:
    """Write a plan's analytics rows: always to the local mirror; to BigQuery too in cloud mode."""
    from thula.config import settings

    rows = plan_rows(b)
    get_mirror().load(rows)
    s = settings()
    if s.mode == "cloud":
        exp = BigQueryExporter(s.project, s.bq_dataset, s.bq_views, s.region)
        exp.ensure_schema()
        exp.write(rows)
    return {t: len(r) for t, r in rows.items()}
