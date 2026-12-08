resource "google_bigquery_dataset" "thula" {
  dataset_id                 = "thula"
  location                   = local.loc.bigquery
  description                = "Plan results, fairness metrics and evaluation runs (synthetic demo data)."
  delete_contents_on_destroy = false
  depends_on                 = [google_project_service.apis]
}

# Read-only, allowlisted views for the Ask Thula analyst. Views are created by the API's schema step.
resource "google_bigquery_dataset" "views" {
  dataset_id  = "thula_views"
  location    = local.loc.bigquery
  description = "Authorised read-only views for Ask Thula. No personal identifiers."
  depends_on  = [google_project_service.apis]
}

resource "google_bigquery_dataset_iam_member" "api_write" {
  dataset_id = google_bigquery_dataset.thula.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.sa["api"].email}"
}

resource "google_bigquery_dataset_iam_member" "api_views" {
  dataset_id = google_bigquery_dataset.views.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.sa["api"].email}"
}

resource "google_bigquery_dataset_iam_member" "agents_read_views" {
  dataset_id = google_bigquery_dataset.views.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.sa["agents"].email}"
}
