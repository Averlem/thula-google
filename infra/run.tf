# thula-api: FastAPI + OR-Tools CP-SAT. Scales to zero; CPU sized for the solver.
resource "google_cloud_run_v2_service" "api" {
  name                = "thula-api"
  location            = local.loc.run
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account                  = google_service_account.sa["api"].email
    timeout                          = "300s"
    max_instance_request_concurrency = 8
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    containers {
      image = var.api_image
      resources {
        limits            = { cpu = "4", memory = "8Gi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "THULA_REGION"
        value = var.region
      }
      env {
        name  = "THULA_GEMINI_LOCATION"
        value = local.loc.gemini
      }
      env {
        name  = "THULA_BQ_DATASET"
        value = google_bigquery_dataset.thula.dataset_id
      }
      env {
        name  = "THULA_CIRCULARS_BUCKET"
        value = google_storage_bucket.circulars.name
      }
      env {
        name  = "THULA_UPLOADS_BUCKET"
        value = google_storage_bucket.uploads.name
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }
  depends_on = [google_project_service.apis]
}

# The web front end calls the API with Firebase ID tokens checked in the app, so the service is public at the
# Cloud Run layer; AI endpoints additionally require App Check and are rate limited in the app.
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  name     = google_cloud_run_v2_service.api.name
  location = google_cloud_run_v2_service.api.location
  role     = "roles/run.invoker"
  member   = "allUsers"
}
