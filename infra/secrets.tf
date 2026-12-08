# Secret containers. Values come from Terraform-managed keys (maps) or are added out of band (gemini-dev-key,
# used only for local development against the Gemini API).
locals {
  secrets = ["maps-browser-key", "maps-server-key", "gemini-dev-key"]
}

resource "google_secret_manager_secret" "s" {
  for_each  = toset(local.secrets)
  secret_id = each.value
  replication {
    user_managed {
      replicas { location = local.loc.secrets }
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "api" {
  for_each  = toset(["maps-server-key"])
  secret_id = google_secret_manager_secret.s[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.sa["api"].email}"
}
