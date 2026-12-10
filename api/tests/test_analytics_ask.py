"""Analytics: export -> SQLite views, Ask Thula validator and stub end-to-end, fairness, and the routes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from thula.analytics import export as export_mod
from thula.analytics.ask import UnsafeSQL, ask, map_layer, scope_to_plan, validate_sql
from thula.analytics.bundle import PlanBundle, set_plan_loader
from thula.analytics.export import SqliteMirror, plan_rows
from thula.analytics.fairness import fairness_report
from thula.rules.rulebook import compile_policy
from thula.solver.baseline import seniority_baseline
from thula.solver.chains import extract_chains
from thula.solver.engine import solve
from thula.solver.metrics import critical_posts, plan_metrics
from thula.solver.model import Instance, Post, Recruit, Request, Scenario, School, Teacher

GOLD = json.loads((Path(__file__).resolve().parents[2] / "data/rulebooks/nttp-2007.gold.json").read_text("utf-8"))["rules"]
POLICY = compile_policy(GOLD, include_status=("draft", "needs_interpretation"))
SCN = Scenario(stage_time_s=10, workers=4)


def _post(sid, subj=("al_maths", "ta", "al"), req=1):
    return Post(sid, *subj, required=req, students_served=120)


def toy_bundle(plan_id: str = "p-toy") -> PlanBundle:
    schools = {s.id: s for s in [
        School("A", "School A", "Hatton", "very_difficult", 6.80, 80.55),
        School("B", "School B", "Nuwara Eliya", "popular", 6.97, 80.77),
        School("C", "School C", "Nuwara Eliya", "popular", 6.95, 80.79),
        School("D", "School D", "Walapane", "difficult", 7.08, 80.86),
    ]}
    posts = {p.id: p for p in [_post("A"), _post("B"), _post("C"), _post("D", ("al_physics", "ta", "al")),
                                _post("D", ("maths", "si", "secondary"), 2)]}
    teachers = [
        Teacher("kavitha", _post("A").id, 11, home=(6.975, 80.775), request=Request(("B",), "spouse", True, 6),
                audit={"gender": "f"}),
        Teacher("suresh", _post("B").id, 9, home=(6.951, 80.791), request=Request(("C",), "other", True, 9),
                audit={"gender": "m"}),
        Teacher("nimal", _post("D", ("maths", "si", "secondary"), 2).id, 2, home=(6.97, 80.77),
                request=Request(("B",), "other", True, 1), audit={"gender": "m"}),
    ]
    recruits = [Recruit("r1", "al_maths", "ta", "al", home=(6.9, 80.7), merit=70)]
    inst = Instance("toy", schools, posts, teachers, recruits)
    plan = solve(inst, POLICY, SCN)
    crit = critical_posts(inst, plan.policy, SCN)
    asg, gr = seniority_baseline(inst, POLICY, SCN)
    metrics = {
        "before": plan_metrics(inst, {t.id: t.post_id for t in inst.teachers}, set(), POLICY, SCN, crit),
        "baseline": plan_metrics(inst, asg, gr, POLICY, SCN, crit),
        "thula": plan_metrics(inst, plan.assignment, plan.granted, plan.policy, SCN, crit),
    }
    return PlanBundle(plan_id, inst, plan.assignment, plan.granted, chains=extract_chains(inst, plan.assignment, plan.priority),
                      metrics=metrics, critical_posts=crit)


@pytest.fixture
def mirror(monkeypatch):
    m = SqliteMirror()
    monkeypatch.setattr(export_mod, "_mirror", m)
    m.load(plan_rows(toy_bundle()))
    return m


# ----------------------------------------------------------------------------- export + views


def test_rows_have_no_person_ids():
    rows = plan_rows(toy_bundle())
    flat = json.dumps(rows)
    for pid in ("kavitha", "suresh", "nimal", "r1"):
        assert pid not in flat
    assert {r["person_kind"] for r in rows["plan_moves"]} == {"teacher", "recruit"}


def test_views_aggregate_plan(mirror):
    cols, rows = mirror.query("SELECT school_id, vacancies_before, vacancies_after FROM v_post_vacancies "
                              "WHERE subject = 'al_maths' ORDER BY school_id")
    assert rows == [["A", 0, 0], ["B", 0, 0], ["C", 1, 0]]
    _, chains = mirror.query("SELECT kind, teachers_released FROM v_chains")
    assert chains == [["recruit_chain", 2]]
    _, m = mirror.query("SELECT label, value FROM v_metrics WHERE metric = 'granted' ORDER BY label")
    assert m == [["baseline", 0.0], ["before", 0.0], ["thula", 2.0]]
    # views expose no person reference
    cols, _ = mirror.query("SELECT * FROM v_moves_summary")
    assert "person_ref" not in cols


# ----------------------------------------------------------------------------- validator


@pytest.mark.parametrize("sql", [
    "DELETE FROM v_metrics",
    "SELECT * FROM v_metrics; DROP TABLE plan_posts",
    "SELECT * FROM plan_moves",
    "SELECT person_ref FROM plan_moves",
    "SELECT * FROM v_metrics -- comment",
    "SELECT * FROM v_metrics /* x */",
    "SELECT * FROM sqlite_master",
    "SELECT * FROM `proj.thula.plan_moves`",
    'SELECT * FROM "v_metrics"',
    "SELECT * FROM thula.v_metrics",
    "SELECT * FROM v_metrics, plan_moves",
    "SELECT * FROM v_metrics m, v_fairness f",
    "WITH x AS (SELECT 1) SELECT * FROM x",
    "SELECT load_extension('x')",
    "SELECT * FROM v_metrics UNION SELECT * FROM plan_metrics",
    "SELECT * INTO new_t FROM v_metrics",
    "PRAGMA table_info(v_metrics)",
    "ATTACH DATABASE 'x' AS y",
    "SELECT * FROM v_metrics LIMIT (SELECT 1)",
])
def test_validator_rejects(sql):
    with pytest.raises(UnsafeSQL):
        validate_sql(sql)


def test_validator_caps_and_adds_limit():
    assert validate_sql("SELECT * FROM v_metrics").endswith("LIMIT 500")
    assert validate_sql("SELECT * FROM v_metrics LIMIT 10000").endswith("LIMIT 500")
    assert validate_sql("SELECT * FROM v_metrics LIMIT 20").endswith("LIMIT 20")
    ok = "SELECT a.zone FROM v_zone_summary a JOIN v_school_summary b ON a.zone = b.zone WHERE a.medium = 'drop'"
    assert validate_sql(ok).startswith(ok)  # keywords inside string literals are data
    inert = "SELECT * FROM v_metrics WHERE label = 'a'' OR 1=1 --'"
    assert validate_sql(inert).startswith(inert)  # one escaped literal, not an injection
    with pytest.raises(UnsafeSQL):
        validate_sql("SELECT * FROM v_metrics", require_plan_param=True)


# ----------------------------------------------------------------------------- Ask Thula (stub)


def test_ask_demo_question_end_to_end(mirror):
    out = ask("Which Tamil-medium A/L Science posts are still empty in this zone?", plan_id="p-toy", zone="Walapane")
    assert "v_post_vacancies" in out["sql"] and "@plan_id" in out["sql"] and out["sql"].endswith("LIMIT 500")
    assert out["columns"][:2] == ["school_id", "school_name"]
    assert out["rows"] == [["D", "School D", "Walapane", "al_physics", "ta", 1]]
    assert out["map_layer"] == {"D": 1.0}


def test_escaped_literal_runs_as_data(mirror):
    cols, rows = mirror.query(validate_sql("SELECT label FROM v_metrics WHERE label = 'a'' OR 1=1 --'"))
    assert rows == []


def test_ask_unanswerable_returns_explanation(mirror):
    out = ask("What is the weather in Hatton?", plan_id="p-toy")
    assert out["sql"] is None and out["rows"] == []


def test_map_layer_without_school_column():
    assert map_layer(["zone", "n"], [["Hatton", 1]]) is None


# ----------------------------------------------------------------------------- fairness


def test_fairness_report():
    b = toy_bundle()
    rep = fairness_report(b.inst, b.assignment, b.granted)
    med = {g["group"]: g for g in rep["dimensions"]["medium"]["groups"]}
    assert med["ta"]["places"] == 4 and med["ta"]["filled"] == 3
    assert med["si"]["applicants"] == 1 and med["si"]["granted"] == 0
    gender = {g["group"]: g for g in rep["dimensions"]["gender"]["groups"]}
    assert gender["f"] == {"group": "f", "places": None, "filled": None, "fill_rate": None,
                           "applicants": 1, "granted": 1, "grant_rate": 1.0}
    assert rep["dimensions"]["gender"]["grant_disparity"] is None  # groups below MIN_GROUP are not compared
    assert "never in the objective" in rep["note"]


# ----------------------------------------------------------------------------- routes


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("THULA_MODE", "local")
    m = SqliteMirror()
    monkeypatch.setattr(export_mod, "_mirror", m)
    from thula.api import routes_ask

    monkeypatch.setattr(routes_ask, "_exported", [])
    b = toy_bundle("p-route")
    set_plan_loader(lambda pid: b if pid == "p-route" else (_ for _ in ()).throw(KeyError(pid)))
    from thula.api.app import app

    yield TestClient(app)
    set_plan_loader(None)


def test_route_ask_roles_and_answer(client):
    q = {"question": "How many vacancies by zone?", "plan_id": "p-route"}
    assert client.post("/ask", json=q, headers={"X-Demo-Role": "teacher"}).status_code == 403
    r = client.post("/ask", json=q, headers={"X-Demo-Role": "ministry"})
    assert r.status_code == 200, r.text
    assert r.json()["columns"][0] == "zone" and r.json()["rows"]


def test_route_fairness(client):
    assert client.get("/fairness/p-route").status_code == 403
    r = client.get("/fairness/p-route", headers={"X-Demo-Role": "board"})
    assert r.status_code == 200 and r.json()["plan_id"] == "p-route"
    assert client.get("/fairness/missing", headers={"X-Demo-Role": "board"}).status_code == 404


def test_route_assistant_role_checks(client):
    assert client.post("/assistant/sahaya/query", json={"message": "hi"}).status_code == 401
    r = client.post("/assistant/ask_thula/query", json={"message": "hi"}, headers={"X-Demo-Role": "teacher"})
    assert r.status_code == 403
    assert client.post("/assistant/nope/query", json={"message": "hi"}, headers={"X-Demo-Role": "board"}).status_code == 404


def test_cloud_export_skips_bigquery_when_rows_are_unchanged(monkeypatch):
    """Ask Thula's first question per instance used to re-export the plan (ten BigQuery jobs, most of a 71 s
    reply). The fingerprint in the store makes the export once per change of the plan's rows."""
    from thula.config import settings
    from thula.store import get_store

    writes = []

    class FakeExporter:
        def __init__(self, *a, **k):
            pass

        def write(self, rows):
            writes.append(sorted(rows))

    monkeypatch.setattr(export_mod, "BigQueryExporter", FakeExporter)
    monkeypatch.setenv("THULA_MODE", "cloud")
    settings.cache_clear()
    monkeypatch.setattr("thula.store.get_store", lambda: _MemStore())
    try:
        b = toy_bundle("p-fp")
        export_mod.export_plan(b)
        export_mod.export_plan(b)
        assert len(writes) == 1  # unchanged rows: no second export
        b.granted = set()  # a board override changes the rows
        export_mod.export_plan(b)
        assert len(writes) == 2
    finally:
        monkeypatch.delenv("THULA_MODE")
        settings.cache_clear()


class _MemStore:
    docs: dict = {}

    def get(self, coll, key):
        return self.docs.get((coll, key))

    def put(self, coll, key, doc, merge=False):
        self.docs[(coll, key)] = doc


@pytest.mark.parametrize("sql", [
    "SELECT plan_id, school_id FROM v_post_vacancies WHERE plan_id = @plan_id OR 1 = 1",
    "SELECT a.plan_id, a.school_id FROM v_post_vacancies a JOIN v_school_summary AS b ON a.school_id = b.school_id "
    "WHERE b.plan_id = @plan_id",
    "SELECT plan_id, school_id FROM v_post_vacancies WHERE @plan_id IS NOT NULL",
])
def test_answer_about_one_plan_never_reads_another(mirror, monkeypatch, sql):
    """validate_sql only checks that @plan_id appears; scoping every view keeps other plans out of the answer."""
    from thula.analytics import ask as ask_mod

    mirror.load(plan_rows(toy_bundle("p-other")))
    _, leak = mirror.query(validate_sql(sql).replace("@plan_id", ":plan_id"), {"plan_id": "p-toy"})
    assert {r[0] for r in leak} == {"p-toy", "p-other"}  # the problem, without scoping
    monkeypatch.setattr(ask_mod, "generate_sql", lambda q, p=None, z=None: {"sql": sql, "explanation": ""})
    out = ask("q", plan_id="p-toy")
    assert out["rows"] and {r[0] for r in out["rows"]} == {"p-toy"}
    assert "(SELECT * FROM v_post_vacancies WHERE plan_id = @plan_id)" in out["sql"]


def test_scoping_keeps_aliases_and_literals():
    s = scope_to_plan("SELECT x.zone FROM v_zone_summary x JOIN v_fairness ON 1 = 1 WHERE x.zone = 'from v_metrics'")
    assert s == ("SELECT x.zone FROM (SELECT * FROM v_zone_summary WHERE plan_id = @plan_id) x "
                 "JOIN (SELECT * FROM v_fairness WHERE plan_id = @plan_id) AS v_fairness ON 1 = 1 "
                 "WHERE x.zone = 'from v_metrics'")
    assert scope_to_plan("SELECT * FROM v_metrics WHERE label = 'a'") == (
        "SELECT * FROM (SELECT * FROM v_metrics WHERE plan_id = @plan_id) AS v_metrics WHERE label = 'a'")
