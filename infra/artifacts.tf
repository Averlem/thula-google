resource "google_artifact_registry_repository" "thula" {
  repository_id = "thula"
  location      = local.loc.artifacts
  format        = "DOCKER"
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions { keep_count = 5 }
  }
  cleanup_policies {
    id     = "delete-old"
    action = "DELETE"
    condition { older_than = "1209600s" }
  }
  depends_on = [google_project_service.apis]
}
