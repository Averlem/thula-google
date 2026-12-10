# Runtime identities, least privilege. "build" only builds and pushes images.
locals {
  service_accounts = {
    api      = "Thula API (solver, letters, rulebook)"
    agents   = "Thula ADK agents on Agent Engine"
    pipeline = "Thula upload pipeline, ingest and scheduled jobs"
    guard    = "Thula Gemma privacy guard"
    build    = "Thula image builds (Cloud Build)"
  }

  project_roles = {
    api = [
      "roles/datastore.user", "roles/bigquery.jobUser", "roles/aiplatform.user", "roles/documentai.apiUser",
      "roles/cloudtranslate.user", "roles/discoveryengine.viewer", "roles/modelarmor.user", "roles/speech.client",
      "roles/logging.logWriter", "roles/cloudtrace.agent", "roles/monitoring.metricWriter",
      "roles/serviceusage.serviceUsageConsumer",
    ]
    agents = [
      # Gemini, Model Armor, Sessions and Memory Bank only: search, BigQuery and files go through the API.
      "roles/aiplatform.user", "roles/modelarmor.user",
      # Sessions and Memory Bank in the agents' own engine: since 7 Dec 2026 aiplatform.user no longer covers them.
      "roles/aiplatform.sessionUser", "roles/aiplatform.memoryUser",
      "roles/logging.logWriter", "roles/cloudtrace.agent", "roles/serviceusage.serviceUsageConsumer",
    ]
    pipeline = [
      "roles/datastore.user", "roles/documentai.apiUser", "roles/speech.client", "roles/aiplatform.user",
      "roles/modelarmor.user", "roles/eventarc.eventReceiver", "roles/logging.logWriter", "roles/cloudtrace.agent",
      "roles/serviceusage.serviceUsageConsumer",
    ]
    guard = ["roles/logging.logWriter", "roles/monitoring.metricWriter"]
    build = ["roles/logging.logWriter", "roles/storage.objectViewer"]
  }

  project_bindings = flatten([
    for sa, roles in local.project_roles : [for r in roles : { sa = sa, role = r }]
  ])
}

resource "google_service_account" "sa" {
  for_each     = local.service_accounts
  account_id   = "thula-${each.key}"
  display_name = each.value
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "sa" {
  for_each = { for b in local.project_bindings : "${b.sa}:${b.role}" => b }
  project  = var.project_id
  role     = each.value.role
  member   = "serviceAccount:${google_service_account.sa[each.value.sa].email}"
}

resource "google_artifact_registry_repository_iam_member" "build_push" {
  repository = google_artifact_registry_repository.thula.name
  location   = google_artifact_registry_repository.thula.location
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.sa["build"].email}"
}

# Eventarc (GCS source): the Cloud Storage service agent publishes to Pub/Sub.
data "google_storage_project_service_account" "gcs" {
  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "gcs_pubsub" {
  project = var.project_id
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${data.google_storage_project_service_account.gcs.email_address}"
}
