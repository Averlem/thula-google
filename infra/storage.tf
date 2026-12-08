resource "google_storage_bucket" "circulars" {
  name                        = "${var.project_id}-circulars"
  location                    = local.loc.storage
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning { enabled = true }
  depends_on = [google_project_service.apis]
}

# Teacher uploads (photos, voice notes, PDFs): deleted after 30 days (storage limitation, PDPA).
resource "google_storage_bucket" "uploads" {
  name                        = "${var.project_id}-uploads"
  location                    = local.loc.storage
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  lifecycle_rule {
    condition { age = 30 }
    action { type = "Delete" }
  }
  cors {
    origin          = ["*"] # tightened to the Hosting domain once it exists
    method          = ["PUT", "GET"]
    response_header = ["Content-Type"]
    max_age_seconds = 3600
  }
  depends_on = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "circulars_read" {
  for_each = toset(["api", "agents", "pipeline"])
  bucket   = google_storage_bucket.circulars.name
  role     = "roles/storage.objectViewer"
  member   = "serviceAccount:${google_service_account.sa[each.value].email}"
}

resource "google_storage_bucket_iam_member" "uploads_pipeline" {
  bucket = google_storage_bucket.uploads.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.sa["pipeline"].email}"
}

resource "google_storage_bucket_iam_member" "uploads_api_create" {
  bucket = google_storage_bucket.uploads.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.sa["api"].email}"
}
