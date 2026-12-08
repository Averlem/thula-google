output "api_url" { value = google_cloud_run_v2_service.api.uri }
output "service_accounts" { value = { for k, v in google_service_account.sa : k => v.email } }
output "buckets" {
  value = { circulars = google_storage_bucket.circulars.name, uploads = google_storage_bucket.uploads.name }
}
output "artifact_repo" {
  value = "${local.loc.artifacts}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.thula.repository_id}"
}
output "locations" { value = local.loc }
