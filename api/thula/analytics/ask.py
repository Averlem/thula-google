"""Ask Thula: an officer's question -> one read-only SELECT over allowlisted views -> table + map layer + SQL.

Gemini writes the SQL (task "ask_sql", structured output); a strict validator decides whether it may run:
a single SELECT, no comments or semicolons, no DML/DDL or dangerous functions, every FROM/JOIN target an
allowlisted view, LIMIT <= 500 (added or lowered). On BigQuery the query also passes a dry-run byte cap and runs
with maximum_bytes_billed. Locally it runs on the SQLite mirror.
"""

from __future__ import annotations

import re
from typing import Any

from thula.ai import get_ai, register_stub
from thula.analytics.export import TABLES, VIEWS, get_mirror

MAX_ROWS = 500
MAX_BYTES = 200 * 1024 * 1024  # dry-run cap on BigQuery

VIEW_COLUMNS: dict[str, list[str]] = {
    "v_post_vacancies": ["plan_id", "school_id", "school_name", "zone", "school_class", "subject", "medium", "level",
                         "required", "staffed_before", "staffed_after", "vacancies_before", "vacancies_after", "critical"],
    "v_school_summary": ["plan_id", "school_id", "school_name", "zone", "school_class", "places", "vacancies_before",
                         "vacancies_after", "critical_vacancies_after"],
    "v_zone_summary": ["plan_id", "zone", "medium", "places", "vacancies_before", "vacancies_after", "fill_rate"],
    "v_moves_summary": ["plan_id", "person_kind", "subject", "medium", "level", "from_zone", "to_zone", "people",
                        "granted", "released_10plus"],
    "v_school_moves": ["plan_id", "school_id", "placed_in", "moved_out"],
    "v_chains": ["plan_id", "chain_id", "kind", "people_placed", "teachers_released", "start_zone"],
    "v_metrics": ["plan_id", "label", "metric", "value"],
    "v_fairness": ["plan_id", "dimension", "group_name", "places", "filled", "fill_rate", "applicants", "granted",
                   "grant_rate"],
}
assert set(VIEW_COLUMNS) == set(VIEWS)

VALUES_HELP = (
    "Values: medium in ('si','ta','en'); level in ('primary','secondary','al'); subject like 'maths', 'science', "
    "'english', 'ict', 'first_language', 'history', 'religion', 'primary', 'al_maths', 'al_physics', 'al_chemistry', "
    "'al_biology', 'al_commerce', 'al_arts' (A/L Science = al_maths, al_physics, al_chemistry, al_biology); "
    "school_class in ('more_popular','popular','non_popular','difficult','very_difficult'); "
    "v_metrics.label in ('before','baseline','thula'); v_fairness.dimension in ('medium','zone','gender')."
)

SQL_SCHEMA = {
    "type": "object",
    "properties": {
        "sql": {"type": "string", "description": "One SELECT statement, or empty if the question cannot be answered."},
        "explanation": {"type": "string"},
    },
    "required": ["sql", "explanation"],
}

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|drop|create|alter|truncate|grant|revoke|attach|detach|pragma|replace|"
    r"export|load|call|execute|exec|declare|set|begin|commit|rollback|vacuum|reindex|analyze|into|"
    r"load_extension|readfile|writefile|edit|fts3_tokenizer|randomblob|zeroblob|external_query|sqlite_master|sqlite_schema|"
    r"information_schema)\b", re.IGNORECASE)


class UnsafeSQL(ValueError):
    pass


def _strip_strings(sql: str) -> str:
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def validate_sql(sql: str, *, require_plan_param: bool = False) -> str:
    """Return a safe, LIMIT-capped version of `sql`, or raise UnsafeSQL."""
    s = (sql or "").strip()
    if not s:
        raise UnsafeSQL("empty query")
    if '"' in s or "`" in s or "\\" in s:
        raise UnsafeSQL("quoted identifiers and escapes are not allowed")
    if s.count("'") % 2:
        raise UnsafeSQL("unbalanced string literal")
    bare = _strip_strings(s)
    if ";" in bare or "--" in bare or "/*" in bare or "*/" in bare or "#" in bare:
        raise UnsafeSQL("comments and multiple statements are not allowed")
    if not re.match(r"(?is)^select\b", bare):
        raise UnsafeSQL("only a single SELECT is allowed")
    m = FORBIDDEN.search(bare)
    if m:
        raise UnsafeSQL(f"keyword not allowed: {m.group(0)}")
    for tbl in re.findall(r"(?i)\b(?:from|join)\s+([A-Za-z_][\w.]*|\()", bare):
        if tbl == "(":
            continue
        if tbl not in VIEW_COLUMNS:
            raise UnsafeSQL(f"table not allowed: {tbl}")
    if re.search(r"(?i)\b(?:from|join)\s+\w+(?:\s+(?:as\s+)?(?!where\b|group\b|order\b|limit\b|join\b|inner\b|left\b|on\b)\w+)?\s*,", bare):
        raise UnsafeSQL("comma joins are not allowed; use JOIN")
    for name in set(re.findall(r"\b[A-Za-z_]\w*\b", bare)):
        if name in TABLES:
            raise UnsafeSQL(f"base tables are not allowed: {name}")
    if require_plan_param and "@plan_id" not in bare:
        raise UnsafeSQL("query must filter on plan_id = @plan_id")
    lim = re.search(r"(?i)\blimit\s+(\d+)\s*$", bare)
    if lim:
        if int(lim.group(1)) > MAX_ROWS:
            s = re.sub(r"(?i)\blimit\s+\d+\s*$", f"LIMIT {MAX_ROWS}", s)
    elif re.search(r"(?i)\blimit\b", bare):
        raise UnsafeSQL("LIMIT must be a plain number at the end")
    else:
        s = f"{s} LIMIT {MAX_ROWS}"
    return s


_AFTER_TABLE = ("where", "group", "order", "limit", "join", "inner", "left", "right", "full", "cross", "on", "using",
                "union", "having", "except", "intersect")
_VIEW_REF = re.compile(rf"(?i)\b(from|join)\s+({'|'.join(VIEW_COLUMNS)})\b"
                       rf"(\s+(?:as\s+)?(?!(?:{'|'.join(_AFTER_TABLE)})\b)[A-Za-z_]\w*)?")


def scope_to_plan(sql: str) -> str:
    """Read every view through `(SELECT * FROM view WHERE plan_id = @plan_id)`.

    validate_sql only checks that @plan_id appears somewhere, so "plan_id = @plan_id OR 1 = 1" or a JOIN to an
    unfiltered view would mix plans into an answer about one plan. Scoping each view makes that impossible.
    String literals are left untouched.
    """
    def one(m: re.Match[str]) -> str:
        alias = m.group(3) or f" AS {m.group(2)}"
        return f"{m.group(1)} (SELECT * FROM {m.group(2)} WHERE plan_id = @plan_id){alias}"

    parts = re.split(r"('(?:[^']|'')*')", sql)
    return "".join(p if i % 2 else _VIEW_REF.sub(one, p) for i, p in enumerate(parts))


def _prompt(question: str, plan_id: str | None, zone: str | None) -> str:
    schema = "\n".join(f"- {v}({', '.join(cols)})" for v, cols in VIEW_COLUMNS.items())
    ctx = []
    if plan_id:
        ctx.append("Filter every view on plan_id = @plan_id.")
    if zone:
        ctx.append(f"'This zone' means zone = '{zone}'.")
    return (
        "Write one read-only SQL SELECT (BigQuery/SQLite common subset: SELECT, WHERE, GROUP BY, ORDER BY, JOIN, "
        "LIMIT; no CTEs, no comments, no semicolons, unquoted identifiers) that answers the officer's question using "
        f"only these views:\n{schema}\n{VALUES_HELP}\n{' '.join(ctx)}\n"
        "Return school_id when the answer is per school, so it can be drawn on the map. If the views cannot answer "
        f"the question, return an empty sql and say why.\nQuestion: {question}"
    )


def generate_sql(question: str, plan_id: str | None = None, zone: str | None = None) -> dict[str, Any]:
    return get_ai().generate_json("ask_sql", _prompt(question, plan_id, zone), SQL_SCHEMA)


def _bq_run(sql: str, plan_id: str | None) -> tuple[list[str], list[list[Any]]]:
    from google.cloud import bigquery

    from thula.config import settings

    s = settings()
    prefix = f"`{s.project}.{s.bq_views}`."
    for v in VIEW_COLUMNS:
        sql = re.sub(rf"(?i)\b(from|join)\s+{v}\b", rf"\1 {prefix}{v}", sql)
    params = [bigquery.ScalarQueryParameter("plan_id", "STRING", plan_id)] if plan_id else []
    client = bigquery.Client(project=s.project, location=s.region)
    dry = client.query(sql, job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False, query_parameters=params))
    if (dry.total_bytes_processed or 0) > MAX_BYTES:
        raise UnsafeSQL(f"query would scan {dry.total_bytes_processed} bytes (cap {MAX_BYTES})")
    job = client.query(sql, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES, query_parameters=params))
    res = job.result(max_results=MAX_ROWS)
    cols = [f.name for f in res.schema]
    return cols, [list(r.values()) for r in res]


def run_sql(sql: str, plan_id: str | None = None) -> tuple[list[str], list[list[Any]]]:
    from thula.config import settings

    if settings().mode == "cloud":
        return _bq_run(sql, plan_id)
    return get_mirror().query(sql.replace("@plan_id", ":plan_id"), {"plan_id": plan_id} if plan_id else {})


def map_layer(cols: list[str], rows: list[list[Any]]) -> dict[str, float] | None:
    if "school_id" not in cols:
        return None
    i = cols.index("school_id")
    num = next((j for j, c in enumerate(cols) if j != i and rows and all(
        isinstance(r[j], (int, float)) and not isinstance(r[j], bool) for r in rows if r[j] is not None)), None)
    out: dict[str, float] = {}
    for r in rows:
        if r[i] is None:
            continue
        out[str(r[i])] = out.get(str(r[i]), 0.0) + (float(r[num]) if num is not None and r[num] is not None else 1.0)
    return out


def ask(question: str, plan_id: str | None = None, zone: str | None = None) -> dict[str, Any]:
    gen = generate_sql(question, plan_id, zone)
    raw = (gen or {}).get("sql") or ""
    if not raw.strip():
        return {"question": question, "sql": None, "columns": [], "rows": [], "map_layer": None,
                "explanation": (gen or {}).get("explanation") or "This question cannot be answered from the plan views."}
    sql = validate_sql(raw, require_plan_param=bool(plan_id))
    if plan_id:
        sql = scope_to_plan(sql)  # the officer sees the SQL that actually ran
    cols, rows = run_sql(sql, plan_id)
    return {"question": question, "sql": sql, "columns": cols, "rows": rows, "map_layer": map_layer(cols, rows),
            "explanation": gen.get("explanation", "")}


# ----------------------------------------------------------------------------- stub (no network)

ZONES = ("Nuwara Eliya", "Hatton", "Walapane", "Kotmale", "Hanguranketha", "Bandarawela", "Badulla", "Welimada",
         "Passara", "Mahiyanganaya", "Viyaluwa")


def _stub_ask_sql(prompt: str, schema: dict[str, Any] | None) -> dict[str, Any]:
    q = prompt.rsplit("Question:", 1)[-1].lower()
    plan = "plan_id = @plan_id" if "@plan_id" in prompt.rsplit("Question:", 1)[0] else "1 = 1"
    zone = next((z for z in ZONES if z.lower() in q), None)
    if zone is None:
        m = re.search(r"'This zone' means zone = '([^']+)'", prompt)
        zone = m.group(1) if m and "this zone" in q else None
    zf = f" AND zone = '{zone}'" if zone else ""
    medium = "ta" if "tamil" in q else "si" if "sinhala" in q else None
    mf = f" AND medium = '{medium}'" if medium else ""
    if ("a/l" in q or "advanced level" in q) and "science" in q and ("empty" in q or "vacan" in q):
        return {"sql": ("SELECT school_id, school_name, zone, subject, medium, vacancies_after FROM v_post_vacancies "
                        f"WHERE {plan} AND level = 'al' AND subject IN ('al_maths','al_physics','al_chemistry','al_biology')"
                        f" AND vacancies_after > 0{mf}{zf} ORDER BY vacancies_after DESC, school_name"),
                "explanation": "A/L Science posts with places still empty after the plan."}
    if "zone" in q and ("vacan" in q or "fill" in q):
        return {"sql": ("SELECT zone, medium, places, vacancies_before, vacancies_after, fill_rate FROM v_zone_summary "
                        f"WHERE {plan}{mf} ORDER BY zone, medium"),
                "explanation": "Vacancies before and after the plan, by zone and medium."}
    if "released" in q or "baseline" in q or "compare" in q:
        return {"sql": ("SELECT label, metric, value FROM v_metrics WHERE "
                        f"{plan} AND metric IN ('granted','released_10plus','vacancies','critical_vacancies') "
                        "ORDER BY metric, label"),
                "explanation": "Thula vs the seniority baseline and the starting position."}
    if "chain" in q:
        return {"sql": (f"SELECT kind, COUNT(*) AS chains, SUM(teachers_released) AS teachers_released FROM v_chains "
                        f"WHERE {plan} GROUP BY kind ORDER BY chains DESC"),
                "explanation": "Replacement chains by kind."}
    return {"sql": "", "explanation": "Stub mode answers only the demo questions; set THULA_AI_MODE=live for Gemini."}


register_stub("ask_sql", _stub_ask_sql)
