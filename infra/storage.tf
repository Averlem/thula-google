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
  # No CORS: browsers never call Cloud Storage directly (uploads go through the API).
  depends_on = [google_project_service.apis]
}

# Only the API reads circulars (the agents and the pipeline go through the API or never touch them).
resource "google_storage_bucket_iam_member" "circulars_read" {
  for_each = toset(["api"])
  bucket   = google_storage_bucket.circulars.name
  role     = "roles/storage.objectViewer"
  member   = "serviceAccount:${google_service_account.sa[each.value].email}"
}

# The board uploads a circular PDF through the API (POST /circulars).
resource "google_storage_bucket_iam_member" "circulars_api_create" {
  bucket = google_storage_bucket.circulars.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.sa["api"].email}"
}

# The pipeline only reads the uploaded object (pipeline/main.py: get_blob, download_as_bytes).
resource "google_storage_bucket_iam_member" "uploads_pipeline" {
  bucket = google_storage_bucket.uploads.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.sa["pipeline"].email}"
}

resource "google_storage_bucket_iam_member" "uploads_api_create" {
  bucket = google_storage_bucket.uploads.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.sa["api"].email}"
}

# POST /intake/ocr and /intake/stt (the agents' docai_ocr and stt tools) read an upload by its gs:// URI.
resource "google_storage_bucket_iam_member" "uploads_api_read" {
  bucket = google_storage_bucket.uploads.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.sa["api"].email}"
}
