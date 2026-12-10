# Cloud Run services. Everything scales to zero; max instances are the real cost brakes.
locals {
  has = {
    web      = contains(keys(local.enabled_images), "web")
    guard    = contains(keys(local.enabled_images), "guard")
    pipeline = contains(keys(local.enabled_images), "pipeline")
  }

  api_env = {
    THULA_MODE                 = "cloud"
    GOOGLE_CLOUD_PROJECT       = var.project_id
    THULA_REGION               = var.region
    THULA_MODEL_FLASH          = var.models.flash
    THULA_MODEL_FALLBACK       = var.models.fallback
    THULA_MODEL_LITE           = var.models.lite
    THULA_MODEL_EMBED          = var.models.embed
    THULA_MODEL_LIVE           = var.models.live
    THULA_MODEL_TTS            = var.models.tts
    THULA_GEMINI_LOCATION      = local.loc.gemini
    THULA_DOCAI_LOCATION       = local.loc.documentai
    THULA_DOCAI_PROCESSOR      = google_document_ai_processor.ocr.id
    THULA_SEARCH_LOCATION      = local.loc.vertex_search
    THULA_SEARCH_ENGINE        = var.components.search ? google_discovery_engine_search_engine.circulars[0].engine_id : ""
    THULA_TRANSLATION_LOCATION = local.loc.translation
    THULA_SPEECH_LOCATION      = local.loc.speech_si
    THULA_MODEL_ARMOR_LOCATION = local.loc.model_armor
    THULA_MODEL_ARMOR_TEMPLATE = google_model_armor_template.default.template_id
    THULA_BQ_DATASET           = google_bigquery_dataset.thula.dataset_id
    THULA_BQ_VIEWS             = google_bigquery_dataset.views.dataset_id
    THULA_CIRCULARS_BUCKET     = google_storage_bucket.circulars.name
    THULA_UPLOADS_BUCKET       = google_storage_bucket.uploads.name
    THULA_GLOSSARY             = local.glossary_id
    THULA_APPCHECK             = var.app_check_api
    THULA_REQUIRE_MFA_ROLES    = join(",", var.require_mfa_roles)
    # The assistants run on Agent Engine; empty when components.agents is off (the API then answers 503).
    THULA_AGENT_ENGINE = local.agents_on ? google_vertex_ai_reasoning_engine.agents[0].id : ""
  }
}

# --------------------------------------------------------------------------- api
resource "google_cloud_run_v2_service" "api" {
  name                = "thula-api"
  location            = local.loc.run
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.sa["api"].email
    # The nightly demo reset (scheduler) runs here and took 229 s on 10 Dec 2026; browser calls go through
    # thula-web's sidecar, which keeps its own 300 s limit.
    timeout                          = "900s"
    max_instance_request_concurrency = 8
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    containers {
      image = terraform_data.image["api"].output
      resources {
        limits            = { cpu = "4", memory = "8Gi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      dynamic "env" {
        for_each = merge(local.api_env, local.has.guard ? { THULA_GUARD_URL = google_cloud_run_v2_service.guard[0].uri } : {})
        content {
          name  = env.key
          value = env.value
        }
      }
      env {
        name = "THULA_MAPS_SERVER_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.s["maps-server-key"].secret_id
            version = "latest"
          }
        }
      }
      startup_probe {
        http_get { path = "/health" }
        initial_delay_seconds = 2
        period_seconds        = 5
        failure_threshold     = 24
      }
    }
  }
  depends_on = [google_secret_manager_secret_version.maps_server, google_secret_manager_secret_iam_member.api]
}

# Firebase Hosting proxies anonymously, so a public live link needs allUsers at the Cloud Run layer; the
# application still enforces Firebase Auth roles. Off unless var.public_access = true.
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  count    = var.public_access ? 1 : 0
  name     = google_cloud_run_v2_service.api.name
  location = google_cloud_run_v2_service.api.location
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# The nightly reset (Cloud Scheduler, signed as the pipeline account) must reach the API even where an
# organization forbids allUsers.
resource "google_cloud_run_v2_service_iam_member" "pipeline_invoke_api" {
  name     = google_cloud_run_v2_service.api.name
  location = google_cloud_run_v2_service.api.location
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.sa["pipeline"].email}"
}

# --------------------------------------------------------------------------- web (PWA + API sidecar, one origin)
# nginx serves the static PWA and forwards /api/ to an API container on the same instance (127.0.0.1:8081), so the
# browser talks to one origin and Identity-Aware Proxy guards both. thula-api above stays for the scheduler and the
# agents (service-to-service, IAM only).
locals {
  # Deterministic Cloud Run URL (known before the service exists: Firebase Auth, App Check and Maps need it).
  web_host = "thula-web-${data.google_project.this.number}.${local.loc.run}.run.app"
  # Deterministic too. The agents use this one, so the engine does not depend on the API service, which depends
  # on the engine's id (THULA_AGENT_ENGINE): no cycle.
  api_url = "https://thula-api-${data.google_project.this.number}.${local.loc.run}.run.app"
  web_url = "https://${local.web_host}"
}

resource "google_cloud_run_v2_service" "web" {
  count               = local.has.web ? 1 : 0
  provider            = google-beta
  name                = "thula-web"
  location            = local.loc.run
  ingress             = "INGRESS_TRAFFIC_ALL"
  launch_stage        = "GA" # IAP on Cloud Run is GA
  iap_enabled         = !var.public_access
  deletion_protection = false

  template {
    service_account                  = google_service_account.sa["api"].email # the sidecar is the API
    timeout                          = "300s"
    max_instance_request_concurrency = 16
    scaling {
      min_instance_count = var.web_min_instances
      max_instance_count = 3
    }
    containers {
      name       = "web"
      image      = terraform_data.image["web"].output
      depends_on = ["api"]
      ports { container_port = 8080 }
      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }
      # Public config is inlined at build time (builds.tf build_args); API_UPSTREAM defaults to 127.0.0.1:8081.
    }
    containers {
      name  = "api"
      image = terraform_data.image["api"].output
      resources {
        limits            = { cpu = "4", memory = "8Gi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      env {
        name  = "PORT"
        value = "8081"
      }
      dynamic "env" {
        for_each = merge(local.api_env, local.has.guard ? { THULA_GUARD_URL = google_cloud_run_v2_service.guard[0].uri } : {})
        content {
          name  = env.key
          value = env.value
        }
      }
      env {
        name = "THULA_MAPS_SERVER_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.s["maps-server-key"].secret_id
            version = "latest"
          }
        }
      }
      startup_probe {
        http_get {
          path = "/health"
          port = 8081
        }
        initial_delay_seconds = 2
        period_seconds        = 5
        failure_threshold     = 24
      }
    }
  }
  depends_on = [google_secret_manager_secret_version.maps_server, google_secret_manager_secret_iam_member.api]
}

resource "google_cloud_run_v2_service_iam_member" "web_public" {
  count    = local.has.web && var.public_access ? 1 : 0
  name     = google_cloud_run_v2_service.web[0].name
  location = google_cloud_run_v2_service.web[0].location
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# Identity-Aware Proxy: Google sign-in in front of the web app; only var.iap_members get through.
resource "google_project_service_identity" "iap" {
  count    = local.has.web && !var.public_access ? 1 : 0
  provider = google-beta
  service  = "iap.googleapis.com"
}

resource "google_cloud_run_v2_service_iam_member" "web_iap_agent" {
  count    = local.has.web && !var.public_access ? 1 : 0
  name     = google_cloud_run_v2_service.web[0].name
  location = google_cloud_run_v2_service.web[0].location
  role     = "roles/run.invoker"
  member   = google_project_service_identity.iap[0].member
}

resource "google_iap_web_cloud_run_service_iam_member" "web_users" {
  for_each               = local.has.web && !var.public_access ? toset(var.iap_members) : toset([])
  project                = var.project_id
  location               = local.loc.run
  cloud_run_service_name = google_cloud_run_v2_service.web[0].name
  role                   = "roles/iap.httpsResourceAccessor"
  member                 = each.value
}

# --------------------------------------------------------------------------- guard (Gemma 4, CPU: Free Trial has no GPUs)
resource "google_cloud_run_v2_service" "guard" {
  count               = local.has.guard ? 1 : 0
  name                = "thula-guard"
  location            = local.loc.run
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account                  = google_service_account.sa["guard"].email
    timeout                          = "300s"
    max_instance_request_concurrency = 2
    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }
    containers {
      image = terraform_data.image["guard"].output
      resources {
        limits            = { cpu = "4", memory = "16Gi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      startup_probe {
        http_get { path = "/healthz" } # answers once Ollama is up and Gemma is loaded (guard/entrypoint.sh)
        initial_delay_seconds = 10
        period_seconds        = 10
        timeout_seconds       = 5
        failure_threshold     = 60
      }
    }
  }
}

resource "google_cloud_run_v2_service_iam_member" "guard_invokers" {
  for_each = local.has.guard ? toset(["api", "pipeline"]) : toset([])
  name     = google_cloud_run_v2_service.guard[0].name
  location = google_cloud_run_v2_service.guard[0].location
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.sa[each.value].email}"
}

# --------------------------------------------------------------------------- pipeline (Eventarc target)
resource "google_cloud_run_v2_service" "pipeline" {
  count               = local.has.pipeline ? 1 : 0
  name                = "thula-pipeline"
  location            = local.loc.run
  ingress             = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  deletion_protection = false

  template {
    service_account                  = google_service_account.sa["pipeline"].email
    timeout                          = "600s"
    max_instance_request_concurrency = 4
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    containers {
      image = terraform_data.image["pipeline"].output
      resources {
        limits   = { cpu = "2", memory = "2Gi" }
        cpu_idle = true
      }
      dynamic "env" {
        for_each = merge(local.api_env, local.has.guard ? { THULA_GUARD_URL = google_cloud_run_v2_service.guard[0].uri } : {})
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service_iam_member" "pipeline_invoker" {
  count    = local.has.pipeline ? 1 : 0
  name     = google_cloud_run_v2_service.pipeline[0].name
  location = google_cloud_run_v2_service.pipeline[0].location
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.sa["pipeline"].email}"
}

resource "google_eventarc_trigger" "uploads" {
  count           = local.has.pipeline ? 1 : 0
  name            = "thula-uploads-finalized"
  location        = local.loc.storage # must match the bucket location
  service_account = google_service_account.sa["pipeline"].email

  matching_criteria {
    attribute = "type"
    value     = "google.cloud.storage.object.v1.finalized"
  }
  matching_criteria {
    attribute = "bucket"
    value     = google_storage_bucket.uploads.name
  }
  destination {
    cloud_run_service {
      service = google_cloud_run_v2_service.pipeline[0].name
      region  = local.loc.run
      path    = "/"
    }
  }
  # No retry_policy: Eventarc accepts only max_attempts = 1 for this trigger; Pub/Sub redelivers failed pushes,
  # and the pipeline skips jobs it has already processed.

  depends_on = [
    google_project_iam_member.gcs_pubsub,
    google_project_iam_member.sa,
    google_cloud_run_v2_service_iam_member.pipeline_invoker,
    google_project_service_identity.agents,
  ]
}
