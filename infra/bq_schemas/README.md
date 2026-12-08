# BigQuery tables (dataset `thula`)

Terraform creates one table per `*.json` here (`bigquery.tf`). All rows are synthetic demo data; `person_id` is a
generated id, never a real identifier. Tables are partitioned by `created_at` (day) and clustered by `plan_id`.

| Table | Written by | One row per |
|---|---|---|
| plan_items | API after each plan (`thula.analytics` export) | person (applicant, mover or recruit) in a plan |
| post_status | API after each plan | post (school x subject x medium x level) in a plan |
| plan_metrics | API after each plan / policy-lab scenario | metric x variant (before, baseline, thula) |
| fairness | Fairness agent / API | plan x dimension x group |
| eval_runs | `eval/` harness | metric of one evaluation run |

Ask Thula reads only the views in dataset `thula_views`. Views are the `*.sql` files in `../bq_views/`;
`${project}` and `${dataset}` are substituted by Terraform. Each view is authorised on `thula`, so the
agents' service account can query views without reading the base tables.
