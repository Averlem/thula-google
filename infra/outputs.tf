output "live_url" {
  value       = local.fb ? "https://${local.hosting_site}.web.app" : google_cloud_run_v2_service.api.uri
  description = "The link for judges (Firebase Hosting in front of Cloud Run)."
}
output "api_url" { value = google_cloud_run_v2_service.api.uri }
output "web_url" { value = local.has.web ? google_cloud_run_v2_service.web[0].uri : null }
output "images" { value = { for k, v in terraform_data.image : k => v.output } }
output "service_accounts" { value = { for k, v in google_service_account.sa : k => v.email } }
output "buckets" {
  value = { circulars = google_storage_bucket.circulars.name, uploads = google_storage_bucket.uploads.name }
}
output "documentai_processor" { value = google_document_ai_processor.ocr.id }
output "search_engine" { value = var.components.search ? google_discovery_engine_search_engine.circulars[0].name : null }
output "model_armor_template" { value = google_model_armor_template.default.id }
output "agent_engine" { value = local.agents_on ? google_vertex_ai_reasoning_engine.agents[0].name : null }
output "demo_accounts_secret" {
  value       = local.fb ? google_secret_manager_secret.demo_accounts[0].secret_id : null
  description = "gcloud secrets versions access latest --secret=demo-accounts"
}
output "locations" { value = local.loc }
