# Four least-privilege runtime identities.
locals {
  service_accounts = {
    api      = "Thula API (solver, letters, rulebook)"
    agents   = "Thula ADK agents on Agent Engine"
    pipeline = "Thula upload pipeline, ingest and scheduled jobs"
    guard    = "Thula Gemma privacy guard"
  }

  project_roles = {
    api = [
      "roles/datastore.user", "roles/bigquery.jobUser", "roles/aiplatform.user", "roles/documentai.apiUser",
      "roles/cloudtranslate.user", "roles/logging.logWriter", "roles/cloudtrace.agent", "roles/monitoring.metricWriter",
      "roles/serviceusage.serviceUsageConsumer",
    ]
    agents = [
      "roles/aiplatform.user", "roles/discoveryengine.viewer", "roles/bigquery.jobUser", "roles/modelarmor.user",
      "roles/logging.logWriter", "roles/cloudtrace.agent", "roles/serviceusage.serviceUsageConsumer",
    ]
    pipeline = [
      "roles/datastore.user", "roles/documentai.apiUser", "roles/speech.client", "roles/aiplatform.user",
      "roles/modelarmor.user", "roles/eventarc.eventReceiver", "roles/logging.logWriter", "roles/cloudtrace.agent",
      "roles/serviceusage.serviceUsageConsumer",
    ]
    guard = ["roles/logging.logWriter", "roles/monitoring.metricWriter"]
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
