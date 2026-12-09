resource "google_bigquery_dataset" "thula" {
  dataset_id                 = "thula"
  location                   = local.loc.bigquery
  description                = "Plan results, fairness metrics and evaluation runs (synthetic demo data)."
  delete_contents_on_destroy = false
  depends_on                 = [google_project_service.apis]
}

# Read-only, allowlisted views for the Ask Thula analyst.
resource "google_bigquery_dataset" "views" {
  dataset_id  = "thula_views"
  location    = local.loc.bigquery
  description = "Authorised read-only views for Ask Thula. No personal identifiers."
  depends_on  = [google_project_service.apis]
}

# Schemas and view queries are generated from the code that uses them (scripts/gen_bq_schema.py; drift test:
# api/tests/test_bq_schema_sync.py). Terraform owns all DDL: in the cloud the API only loads rows.
locals {
  bq_tables = { for f in fileset("${path.module}/bq_schemas", "*.json") : trimsuffix(f, ".json") => "${path.module}/bq_schemas/${f}" }
  bq_views  = { for f in fileset("${path.module}/bq_views", "*.sql") : trimsuffix(f, ".sql") => "${path.module}/bq_views/${f}" }
}

resource "google_bigquery_table" "t" {
  for_each            = local.bq_tables
  dataset_id          = google_bigquery_dataset.thula.dataset_id
  table_id            = each.key
  schema              = file(each.value)
  deletion_protection = false
  # Plan tables are small and always read or replaced per plan_id; eval runs accumulate, so they are partitioned.
  dynamic "time_partitioning" {
    for_each = each.key == "eval_runs" ? [1] : []
    content {
      type  = "DAY"
      field = "created_at"
    }
  }
  clustering = each.key == "eval_runs" ? ["component"] : ["plan_id"]
}

resource "google_bigquery_table" "v" {
  for_each            = local.bq_views
  dataset_id          = google_bigquery_dataset.views.dataset_id
  table_id            = each.key
  deletion_protection = false
  view {
    query          = templatefile(each.value, { project = var.project_id, dataset = google_bigquery_dataset.thula.dataset_id })
    use_legacy_sql = false
  }
  depends_on = [google_bigquery_table.t]
}

resource "google_bigquery_dataset_access" "authorised_views" {
  for_each   = local.bq_views
  dataset_id = google_bigquery_dataset.thula.dataset_id
  view {
    project_id = var.project_id
    dataset_id = google_bigquery_dataset.views.dataset_id
    table_id   = google_bigquery_table.v[each.key].table_id
  }
}

# Grants on `thula` use dataset_access (not dataset_iam_*): the two must not be mixed on one dataset,
# and authorised views require dataset_access.
resource "google_bigquery_dataset_access" "api_write" {
  dataset_id    = google_bigquery_dataset.thula.dataset_id
  role          = "roles/bigquery.dataEditor"
  user_by_email = google_service_account.sa["api"].email
}

resource "google_bigquery_dataset_iam_member" "agents_read_views" {
  dataset_id = google_bigquery_dataset.views.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.sa["agents"].email}"
}

resource "google_bigquery_dataset_iam_member" "api_read_views" {
  dataset_id = google_bigquery_dataset.views.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.sa["api"].email}"
}
