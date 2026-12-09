# BigQuery tables (dataset `thula`)

Generated: do not edit. `scripts/gen_bq_schema.py` writes these files from the code that uses them, and
`api/tests/test_bq_schema_sync.py` fails if they drift. Terraform creates one table per `*.json` here and one view
per `../bq_views/*.sql` (`../bigquery.tf`). All rows are synthetic demo data; `plan_moves.person_ref` is a salted
hash of a synthetic id, never a real identifier.

| Table | Source of the schema | Written by | One row per |
|---|---|---|---|
| plan_posts | `api/thula/analytics/export.py` (`TABLES`) | API, after each plan and policy-lab scenario | post in a plan |
| plan_moves | same | same | person (applicant, mover or recruit) in a plan |
| plan_chains | same | same | swap chain in a plan |
| plan_metrics | same | same | metric x label in a plan |
| plan_fairness | same | same | plan x dimension x group |
| eval_runs | `eval/run_all.py` (`EVAL_RUNS`) | `eval/run_all.py --bigquery` | eval x run (`result` is the eval's JSON) |

Ask Thula reads only the views in dataset `thula_views` (`api/thula/analytics/views.sql`: aggregates, no
person-level rows). Each view is authorised on `thula`, so the API and agents service accounts query the views
without any read access to the base tables.
