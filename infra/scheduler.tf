# Nightly demo reset (01:30 Colombo): re-seed synthetic data so the demo stays clean until 3 January.
resource "google_cloud_scheduler_job" "demo_reset" {
  name      = "thula-demo-reset"
  region    = local.loc.scheduler
  schedule  = "30 1 * * *"
  time_zone = "Asia/Colombo"
  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.api.uri}/admin/reset-demo"
    oidc_token {
      service_account_email = google_service_account.sa["pipeline"].email
      audience              = google_cloud_run_v2_service.api.uri
    }
  }
  # Longer than thula-api's 900 s request timeout, so a slow reset is never retried while it is still running.
  attempt_deadline = "920s"
  retry_config { retry_count = 1 }
  depends_on = [google_project_service.apis]
}
