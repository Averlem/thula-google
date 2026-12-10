# Container images, built by Cloud Build from this repo and tagged with a hash of their sources (and build args),
# so `terraform apply` rebuilds exactly what changed. Requires an authenticated gcloud CLI.
locals {
  repo_root = abspath("${path.module}/..")
  # Relative form for file `source` fields: stable across machines and path spellings (no spurious re-uploads).
  repo_rel   = "${path.module}/.."
  image_repo = "${local.loc.artifacts}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.thula.repository_id}"

  images = {
    api = {
      dockerfile = "api/Dockerfile"
      paths      = ["api/thula", "api/pyproject.toml", "api/Dockerfile", "api/Dockerfile.dockerignore", "data/rulebooks", "data/raw/moe2024", "data/raw/circulars", "data/circulars", "data/glossary", "data/derived"]
      enabled    = true
      build_args = {}
    }
    web = {
      dockerfile = "web/Dockerfile"
      paths      = ["web"]
      enabled    = var.components.web && fileexists("${local.repo_root}/web/Dockerfile")
      # Next.js static export inlines NEXT_PUBLIC_* at build time (web/lib/config.ts).
      build_args = {
        NEXT_PUBLIC_API_BASE                = "/api"
        NEXT_PUBLIC_FIREBASE_API_KEY        = local.fb ? data.google_firebase_web_app_config.web[0].api_key : ""
        NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN    = local.fb ? data.google_firebase_web_app_config.web[0].auth_domain : ""
        NEXT_PUBLIC_FIREBASE_PROJECT_ID     = var.project_id
        NEXT_PUBLIC_FIREBASE_APP_ID         = local.fb ? google_firebase_web_app.web[0].app_id : ""
        NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET = google_storage_bucket.uploads.name
        NEXT_PUBLIC_APPCHECK_SITE_KEY       = local.recaptcha_site_key
        NEXT_PUBLIC_AUTH_PROVIDERS          = join(",", compact([var.google_signin_client_id != "" ? "google" : "", var.apple_signin_services_id != "" ? "apple" : ""]))
        NEXT_PUBLIC_MFA                     = var.mfa_state
        NEXT_PUBLIC_MAPS_KEY                = google_apikeys_key.maps_browser.key_string
        NEXT_PUBLIC_AI_BACKEND              = "vertex"
        NEXT_PUBLIC_AI_LOCATION             = local.loc.gemini
        NEXT_PUBLIC_LIVE_MODEL              = var.models.live
      }
    }
    guard = {
      dockerfile = "guard/Dockerfile"
      # Exactly what guard/Dockerfile copies: a 20-minute build (Gemma weights) only when the guard really changes.
      paths = ["guard/Dockerfile", "guard/requirements.txt", "guard/app.py", "guard/entrypoint.sh",
      "api/thula/__init__.py", "api/thula/config.py", "api/thula/intake/__init__.py", "api/thula/intake/redact.py"]
      enabled    = var.components.guard && fileexists("${local.repo_root}/guard/Dockerfile")
      build_args = {}
    }
    pipeline = {
      dockerfile = "pipeline/Dockerfile"
      paths      = ["pipeline", "api/thula/__init__.py", "api/thula/config.py", "api/thula/store.py", "api/thula/ai.py", "api/thula/intake"]
      enabled    = var.components.pipeline && fileexists("${local.repo_root}/pipeline/Dockerfile")
      build_args = {}
    }
  }
  enabled_images = { for k, v in local.images : k => v if v.enabled }

  build_args_str = { for k, v in local.enabled_images : k => join(" ", [for ak, av in v.build_args : "--build-arg=${ak}=${av}" if av != ""]) }
  image_ref = { for k, v in local.enabled_images : k => format("%s/%s:%s%s", local.image_repo, k,
    data.external.src_hash[k].result.hash,
  length(v.build_args) > 0 ? "-${substr(sha1(local.build_args_str[k]), 0, 8)}" : "") }
}

data "external" "src_hash" {
  for_each = local.enabled_images
  program  = concat(["bash", "${local.repo_root}/scripts/src-hash.sh", local.repo_root], each.value.paths)
}

resource "terraform_data" "image" {
  for_each         = local.enabled_images
  input            = local.image_ref[each.key]
  triggers_replace = [local.image_ref[each.key]]

  provisioner "local-exec" {
    working_dir = local.repo_root
    environment = { BUILD_ARGS = local.build_args_str[each.key] }
    command     = <<-EOT
      gcloud builds submit . --quiet \
        --project=${var.project_id} --region=${var.region} \
        --config=scripts/cloudbuild-image.yaml --ignore-file=scripts/gcloudignore \
        "--substitutions=^~^_IMAGE=${self.input}~_DOCKERFILE=${each.value.dockerfile}~_BUILD_ARGS=$BUILD_ARGS" \
        --service-account=${google_service_account.sa["build"].id} \
        --default-buckets-behavior=regional-user-owned-bucket
    EOT
  }

  depends_on = [
    google_project_service.apis,
    google_artifact_registry_repository_iam_member.build_push,
    google_project_iam_member.sa,
  ]
}
