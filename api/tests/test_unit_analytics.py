"""Offline contracts for Ask Thula, the equity audit, and analytics exports."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from google.cloud import bigquery

from thula import config, store
from thula.analytics import ask, export
from thula.analytics.bundle import PlanBundle
from thula.analytics.fairness import fairness_report
from thula.solver.chains import extract_chains
from thula.solver.model import Instance, Post, Recruit, Request, School, Teacher


@pytest.mark.parametrize("statement", [
    "INSERT INTO sample VALUES (1)",
    "uPdAtE\nsample SET n = 1",
    "DeLeTe\tFROM sample WHERE n = 1",
    "MERGE sample t USING sample s ON t.n = s.n WHEN MATCHED THEN DELETE",
    "CREATE TABLE sample (n INT64)",
    "DROP TABLE sample",
    "ALTER TABLE sample ADD COLUMN n INT64",
    "GRANT SELECT ON TABLE sample TO analyst",
    "CALL sample()",
    "EXPORT DATA OPTIONS(uri='gs://example.invalid/out-*', format='CSV') AS SELECT 1",
    "DECLARE n INT64 DEFAULT 1",
    "SET n = 1",
    "BEGIN SELECT 1; END",
    "EXECUTE IMMEDIATE 'SELECT 1'",
])
def test_validator_rejects_non_select_statements(statement):
    """Every mutation, administrative command, and script must fail before dispatch."""
    with pytest.raises(ask.UnsafeSQL):
        ask.validate_sql(statement)


@pytest.mark.parametrize("sql", [
    "SELECT 1;\nSELECT 2",
    "SELECT 1 -- SELECT 2\nFROM v_metrics",
    "SELECT /* DELETE FROM sample */ 1 FROM v_metrics",
    "sElEcT metric\nFrOm\tplan_metrics",
    "SELECT metric FROM v_metrics JOIN other.v_metrics AS b ON 1 = 1",
    "SELECT * FROM `example-project.other.v_metrics`",
    "SELECT * FROM INFORMATION_SCHEMA.TABLES",
    "SELECT * FROM UNNEST([1, 2])",
    "SELECT * FROM other.sample_rows(1)",
])
def test_validator_rejects_comments_extra_statements_and_sources(sql):
    """A read-only prefix cannot authorize extra statements, comments, or unlisted sources."""
    with pytest.raises(ask.UnsafeSQL):
        ask.validate_sql(sql)


@pytest.mark.parametrize("sql", [
    "SELECT value FROM `v_metrics` WHERE plan_id = @plan_id",
    "WITH chosen AS (SELECT * FROM v_metrics) SELECT value FROM chosen WHERE plan_id = @plan_id",
    "SELECT '@plan_id' AS label FROM v_metrics",
])
def test_ask_rejects_unsupported_plan_queries_before_execution(monkeypatch, sql):
    """Quoted sources, leading CTEs, and parameters present only in data fail at the Ask boundary."""
    monkeypatch.setattr(ask, "generate_sql", Mock(return_value={"sql": sql}))
    run = Mock()
    monkeypatch.setattr(ask, "run_sql", run)
    with pytest.raises(ask.UnsafeSQL):
        ask.ask("Show this plan's metrics", plan_id="blue")
    run.assert_not_called()


@pytest.fixture
def mirror(monkeypatch):
    """Use a separate in-memory mirror for each case."""
    db = export.SqliteMirror()
    monkeypatch.setattr(export, "_mirror", db)
    yield db
    db.conn.close()


@pytest.fixture
def plans(mirror):
    """Give both plans matching labels and chain IDs but distinct numeric results."""
    for plan, value in [("blue", 2), ("green", 13)]:
        mirror.load({
            "plan_metrics": [{"plan_id": plan, "metric": "count", "label": "thula", "value": value}],
            "plan_chains": [{"plan_id": plan, "chain_id": "c1", "people_placed": value}],
        })
    return mirror


@pytest.mark.parametrize(("sql", "expected"), [
    ("SELECT m.value, c.people_placed FROM v_metrics AS m JOIN v_chains c ON c.chain_id = 'c1' "
     "WHERE m.plan_id = @plan_id OR 1 = 1", [[2, 2]]),
    ("SELECT value, (SELECT SUM(people_placed) FROM v_chains) AS placements FROM v_metrics "
     "WHERE plan_id = @plan_id OR 1 = 1", [[2, 2]]),
    ("SeLeCt v_metrics.label, SUM(value) FrOm\tv_metrics\nGROUP BY v_metrics.label "
     "HAVING @plan_id IS NOT NULL ORDER BY v_metrics.label", [["thula", 2]]),
    ("SELECT 'officer''s FROM v_chains JOIN v_metrics', value FROM v_metrics "
     "WHERE plan_id = @plan_id OR 1 = 1", [["officer's FROM v_chains JOIN v_metrics", 2]]),
], ids=["join", "scalar-subquery", "group-by", "quoted-literal"])
def test_officer_can_replay_scoped_answer(monkeypatch, plans, sql, expected):
    """The displayed SQL reproduces exactly the selected plan's answer on the two-plan mirror."""
    monkeypatch.setattr(config, "settings", lambda: config.Settings(mode="local"))
    monkeypatch.setattr(ask, "generate_sql", Mock(return_value={"sql": sql}))
    run = Mock(wraps=ask.run_sql)
    monkeypatch.setattr(ask, "run_sql", run)
    answer = ask.ask("Show the selected plan", plan_id="blue")
    run.assert_called_once_with(answer["sql"], "blue")
    assert answer["rows"] == expected
    assert plans.query(answer["sql"], {"plan_id": "blue"}) == (answer["columns"], expected)


def test_scope_cte_body_and_outer_subquery(plans):
    """The standalone rewriter scopes physical views and preserves references to a CTE."""
    sql = ("WITH totals AS (SELECT SUM(value) AS n FROM v_metrics) "
           "SELECT n, (SELECT SUM(people_placed) FROM v_chains) FROM totals")
    scoped = ask.scope_to_plan(sql)
    assert plans.query(scoped, {"plan_id": "blue"})[1] == [[2, 2]]
    assert plans.query(scoped, {"plan_id": "green"})[1] == [[13, 13]]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG: SQLite rewrites @plan_id inside string literals")
def test_local_query_preserves_parameter_text_in_literal(monkeypatch, plans):
    """A string containing the parameter's spelling is returned verbatim."""
    monkeypatch.setattr(config, "settings", lambda: config.Settings(mode="local"))
    sql = "SELECT 'plan @plan_id' FROM v_metrics WHERE plan_id = @plan_id"
    _, rows = ask.run_sql(ask.scope_to_plan(ask.validate_sql(sql)), "blue")
    assert rows == [["plan @plan_id"]]


@pytest.fixture
def bq(monkeypatch):
    """Use real BigQuery job configurations with an in-process mock client."""
    settings = config.Settings(mode="cloud", project="synthetic", bq_dataset="base", bq_views="views")
    monkeypatch.setattr(config, "settings", lambda: settings)
    client = Mock(spec=bigquery.Client)
    monkeypatch.setattr(bigquery, "Client", Mock(return_value=client))
    return client


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="BUG: BigQuery qualifies view names inside string literals")
def test_bigquery_query_preserves_view_text_in_literal(bq):
    """Dataset qualification must preserve the text selected for the officer."""
    sql = "SELECT 'FROM v_chains' AS label FROM v_metrics WHERE plan_id = @plan_id"
    dry = SimpleNamespace(total_bytes_processed=0)
    query = Mock()
    query.result.return_value = MagicMock(schema=[])
    bq.query.side_effect = [dry, query]
    ask.run_sql(ask.scope_to_plan(ask.validate_sql(sql)), "blue")
    assert "'FROM v_chains'" in bq.query.call_args.args[0]


@pytest.mark.parametrize("extra_bytes", [0, 1], ids=["at-cap", "over-cap"])
def test_bigquery_scan_budget_and_bound_plan(bq, extra_bytes):
    """A dry run above the budget stops execution and an in-budget query retains the billing cap."""
    sql = ask.scope_to_plan(ask.validate_sql("SELECT value FROM v_metrics"))
    query = Mock()
    query.result.return_value = MagicMock(schema=[])
    bq.query.side_effect = [SimpleNamespace(total_bytes_processed=ask.MAX_BYTES + extra_bytes), query]
    if extra_bytes:
        with pytest.raises(ask.UnsafeSQL):
            ask.run_sql(sql, "blue")
        assert bq.query.call_count == 1
    else:
        ask.run_sql(sql, "blue")
        assert bq.query.call_count == 2
        assert bq.query.call_args.kwargs["job_config"].maximum_bytes_billed == ask.MAX_BYTES
        query.result.assert_called_once_with(max_results=ask.MAX_ROWS)
    dry = bq.query.call_args_list[0].kwargs["job_config"]
    assert dry.dry_run and dry.use_query_cache is False
    for call in bq.query.call_args_list:
        assert "FROM `synthetic.views`.v_metrics WHERE plan_id = @plan_id" in call.args[0]
        param, = call.kwargs["job_config"].query_parameters
        assert (param.name, param.type_, param.value) == ("plan_id", "STRING", "blue")


@pytest.mark.parametrize(("filled", "grants", "fill_ratio", "grant_ratio", "fill_flag", "grant_flag"), [
    (2, 3, 0.8, 0.6, False, True),
    (1, 4, 0.4, 0.8, True, False),
    (3, 5, 0.8333, 1.0, False, False),
    (0, 0, 0.0, 0.0, True, True),
])
def test_disparities_use_eligible_group_rates(filled, grants, fill_ratio, grant_ratio, fill_flag, grant_flag):
    """Both ratios compare rates and flag values strictly below four fifths."""
    school = School("A", "Example School", "North", "popular", 7, 80)
    posts, teachers, assignment, granted = {}, [], {}, set()
    # The four-person group has no grants or placements and must be excluded from each ratio.
    for medium, size, placed, approved in [("ta", 5, filled, grants), ("si", 10, 5, 10), ("en", 4, 0, 0)]:
        post = Post("A", "maths", medium, "secondary", size)
        posts[post.id] = post
        for i in range(size):
            person = f"{medium}-{i}"
            teachers.append(Teacher(person, post.id, 6, (7, 80), request=Request(("B",))))
            assignment[person] = post.id if i < placed else None
            if i < approved:
                granted.add(person)
    inst = Instance("demo", {"A": school}, posts, teachers, [])
    dim = fairness_report(inst, assignment, granted)["dimensions"]["medium"]
    assert {row["group"] for row in dim["groups"]} == {"ta", "si", "en"}
    assert (dim["fill_disparity"], dim["grant_disparity"]) == (fill_ratio, grant_ratio)
    assert (dim["fill_disparity_flag"], dim["grant_disparity_flag"]) == (fill_flag, grant_flag)


def test_undefined_rates_and_all_zero_comparison():
    """Empty denominators and an all-zero comparison produce undefined rates and no flags."""
    school = School("A", "Example School", "North", "popular", 7, 80)
    posts = [Post("A", "maths", m, "secondary", n) for m, n in [("ta", 5), ("si", 5), ("en", 0)]]
    inst = Instance("demo", {"A": school}, {p.id: p for p in posts}, [], [])
    dim = fairness_report(inst, {}, set())["dimensions"]["medium"]
    groups = {row["group"]: row for row in dim["groups"]}
    assert groups["en"]["fill_rate"] is None
    assert groups["si"]["fill_rate"] == groups["ta"]["fill_rate"] == 0
    assert all(row["grant_rate"] is None for row in groups.values())
    for rate in ["fill_disparity", "grant_disparity"]:
        assert dim[rate] is None and dim[rate + "_flag"] is False


@pytest.fixture
def bundle():
    """Place a synthetic teacher and a replacement recruit in one chain."""
    schools = {k: School(k, f"Example {k}", k, "popular", 7, 80) for k in ("A", "B")}
    a, b = [Post(k, "maths", "ta", "secondary", 1) for k in schools]
    teacher = Teacher("teacher-example", a.id, 11, (7, 80), request=Request(("B",)), audit={"gender": "f"})
    recruit = Recruit("recruit-example", "maths", "ta", "secondary", (7, 80))
    inst = Instance("demo", schools, {a.id: a, b.id: b}, [teacher], [recruit])
    assignment = {teacher.id: b.id, recruit.id: a.id}
    return PlanBundle("blue", inst, assignment, {teacher.id}, chains=extract_chains(inst, assignment),
                      metrics={"thula": {"granted": 1}}, critical_posts={a.id})


def test_bigquery_loads_match_deployed_row_schemas(bq, bundle):
    """Every delete names the plan and every load uses rows and fields compatible with Terraform."""
    rows = export.plan_rows(bundle)
    export.BigQueryExporter("synthetic", "base", "test").write(rows)
    schema_dir = Path(__file__).resolve().parents[2] / "infra" / "bq_schemas"
    schemas = {p.stem: json.loads(p.read_text()) for p in schema_dir.glob("plan_*.json")}
    assert set(rows) == set(schemas)
    assert bq.query.call_count == bq.load_table_from_json.call_count == len(schemas)
    assert {c.args[0] for c in bq.query.call_args_list} == {
        f"DELETE FROM `synthetic.base.{table}` WHERE plan_id IN UNNEST(@ids)" for table in schemas
    }
    for call in bq.query.call_args_list:
        param, = call.kwargs["job_config"].query_parameters
        assert (param.name, param.array_type, param.values) == ("ids", "STRING", ["blue"])

    python_types = {"STRING": str, "INT64": int, "FLOAT64": float, "BOOL": bool}
    assert {c.args[1] for c in bq.load_table_from_json.call_args_list} == {f"synthetic.base.{t}" for t in schemas}
    for call in bq.load_table_from_json.call_args_list:
        payload, ref = call.args
        table = ref.rsplit(".", 1)[1]
        fields = schemas[table]
        cfg = call.kwargs["job_config"]
        assert cfg.write_disposition == "WRITE_APPEND"
        assert [(f.name, f.field_type, f.mode) for f in cfg.schema] == [
            (f["name"], f["type"], f["mode"]) for f in fields
        ]
        assert payload and payload == rows[table]
        for row in payload:
            assert row.keys() == {f["name"] for f in fields}
            for field in fields:
                value = row[field["name"]]
                if value is None:
                    assert field["mode"] == "NULLABLE"
                else:
                    assert type(value) is python_types[field["type"]]


def test_export_retries_failed_load_and_skips_confirmed_fingerprint(bq, bundle, mirror, monkeypatch):
    """A failed load permits a retry, then a confirmed fingerprint skips only the BigQuery jobs."""
    mem = store.MemoryStore()
    monkeypatch.setattr(store, "get_store", lambda: mem)
    bq.load_table_from_json.return_value.result.side_effect = RuntimeError("synthetic load failure")
    with pytest.raises(RuntimeError, match="synthetic load failure"):
        export.export_plan(bundle)
    assert mem.get("meta", "bq_export:blue") is None

    bq.load_table_from_json.return_value.result.side_effect = None
    bq.reset_mock()
    counts = export.export_plan(bundle)
    assert bq.load_table_from_json.call_count == len(counts)
    assert mem.get("meta", "bq_export:blue")["fingerprint"] == export.rows_fingerprint(export.plan_rows(bundle))

    # A fresh instance has the shared fingerprint but still needs its own local mirror.
    fresh = export.SqliteMirror()
    try:
        monkeypatch.setattr(export, "_mirror", fresh)
        bq.reset_mock()
        assert export.export_plan(bundle) == counts
        bq.query.assert_not_called()
        bq.load_table_from_json.assert_not_called()
        assert fresh.query("SELECT plan_id, value FROM v_metrics")[1] == [["blue", 1]]
    finally:
        fresh.conn.close()


def test_views_expose_documented_columns_and_count_movement(mirror, bundle):
    """The deployed view definitions expose only the prompt columns and count both ends of moves."""
    mirror.load(export.plan_rows(bundle))
    for view, columns in ask.VIEW_COLUMNS.items():
        assert mirror.query(f"SELECT * FROM {view} LIMIT 0")[0] == columns
        assert "person_ref" not in columns
    assert mirror.query("SELECT school_id, SUM(placed_in), SUM(moved_out) FROM v_school_moves "
                        "GROUP BY school_id ORDER BY school_id")[1] == [["A", 1, 1], ["B", 1, 0]]
    assert mirror.query("SELECT person_kind, people, granted, released_10plus FROM v_moves_summary "
                        "ORDER BY person_kind")[1] == [["recruit", 1, 0, 0], ["teacher", 1, 1, 1]]
