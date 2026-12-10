# Firebase: project, web app, Auth (Identity Platform), App Check; Hosting in front of Cloud Run only when public_access.
locals {
  fb           = var.components.firebase
  hosting_site = "${var.project_id}-app"
  hosting_domains = [
    "${local.hosting_site}.web.app",
    "${local.hosting_site}.firebaseapp.com",
    "${var.project_id}.firebaseapp.com",
  ]
  recaptcha_site_key = local.fb ? element(split("/", google_recaptcha_enterprise_key.web[0].id), length(split("/", google_recaptcha_enterprise_key.web[0].id)) - 1) : ""
}

resource "google_firebase_project" "this" {
  count      = local.fb ? 1 : 0
  provider   = google-beta
  project    = var.project_id
  depends_on = [google_project_service.apis]
}

resource "google_firebase_web_app" "web" {
  count           = local.fb ? 1 : 0
  provider        = google-beta
  display_name    = "Thula PWA"
  deletion_policy = "DELETE"
  depends_on      = [google_firebase_project.this]
}

data "google_firebase_web_app_config" "web" {
  count      = local.fb ? 1 : 0
  provider   = google-beta
  web_app_id = google_firebase_web_app.web[0].app_id
}

resource "google_identity_platform_config" "auth" {
  count                      = local.fb ? 1 : 0
  provider                   = google-beta
  autodelete_anonymous_users = true
  authorized_domains         = concat(["localhost", local.web_host], local.hosting_domains)
  sign_in {
    allow_duplicate_emails = false
    email {
      enabled           = true
      password_required = true
    }
    phone_number {
      enabled = false
    }
  }
  client {
    permissions {
      disabled_user_signup   = true # demo accounts only; no self sign-up (also for Google and Apple sign-in)
      disabled_user_deletion = true
    }
  }
  # Two-step verification with an authenticator app (TOTP). ENABLED lets each user turn it on from the web app;
  # MANDATORY would require it of everyone. The API can require it for given roles (var.require_mfa_roles).
  mfa {
    state = var.mfa_state
    provider_configs {
      state = var.mfa_state
      totp_provider_config {
        adjacent_intervals = 1
      }
    }
  }
  depends_on = [google_firebase_project.this]
}

# Sign in with Google / Apple. Off until their OAuth credentials are set in the gitignored terraform.tfvars.
# Sign-up stays disabled, so only accounts that already exist (same email) can use them.
resource "google_identity_platform_default_supported_idp_config" "google" {
  count         = local.fb && var.google_signin_client_id != "" ? 1 : 0
  provider      = google-beta
  idp_id        = "google.com"
  client_id     = var.google_signin_client_id
  client_secret = var.google_signin_client_secret
  enabled       = true
  depends_on    = [google_identity_platform_config.auth]
}

resource "google_identity_platform_default_supported_idp_config" "apple" {
  count         = local.fb && var.apple_signin_services_id != "" ? 1 : 0
  provider      = google-beta
  idp_id        = "apple.com"
  client_id     = var.apple_signin_services_id
  client_secret = var.apple_signin_client_secret
  enabled       = true
  depends_on    = [google_identity_platform_config.auth]
}

# --------------------------------------------------------------------------- App Check (reCAPTCHA Enterprise)
resource "google_recaptcha_enterprise_key" "web" {
  count        = local.fb ? 1 : 0
  provider     = google-beta
  display_name = "thula-web-app-check"
  web_settings {
    integration_type  = "SCORE"
    allow_all_domains = false
    allowed_domains   = concat(["localhost", local.web_host], local.hosting_domains)
  }
  depends_on = [google_project_service.apis]
}

resource "google_firebase_app_check_recaptcha_enterprise_config" "web" {
  count     = local.fb ? 1 : 0
  provider  = google-beta
  app_id    = google_firebase_web_app.web[0].app_id
  site_key  = local.recaptcha_site_key
  token_ttl = "7200s"
}

resource "google_firebase_app_check_service_config" "enforced" {
  for_each         = local.fb ? toset(var.app_check_enforced_services) : toset([])
  provider         = google-beta
  service_id       = each.value
  enforcement_mode = "ENFORCED"
  depends_on       = [google_firebase_app_check_recaptcha_enterprise_config.web]
}

# --------------------------------------------------------------------------- Hosting (only when public_access): /api/** -> thula-api, rest -> thula-web
resource "google_firebase_hosting_site" "app" {
  count    = local.fb && var.public_access ? 1 : 0
  provider = google-beta
  site_id  = local.hosting_site
  app_id   = google_firebase_web_app.web[0].app_id
}

resource "google_firebase_hosting_version" "app" {
  count    = local.fb && var.public_access ? 1 : 0
  provider = google-beta
  site_id  = google_firebase_hosting_site.app[0].site_id
  config {
    rewrites {
      glob = "/api/**"
      run {
        service_id = google_cloud_run_v2_service.api.name
        region     = local.loc.run
      }
    }
    dynamic "rewrites" {
      for_each = local.has.web ? [1] : []
      content {
        glob = "**"
        run {
          service_id = google_cloud_run_v2_service.web[0].name
          region     = local.loc.run
        }
      }
    }
    headers {
      glob = "**"
      headers = {
        "X-Content-Type-Options" = "nosniff"
        "Referrer-Policy"        = "strict-origin-when-cross-origin"
      }
    }
  }
  depends_on = [google_cloud_run_v2_service_iam_member.api_public, google_cloud_run_v2_service_iam_member.web_public]
}

resource "google_firebase_hosting_release" "app" {
  count        = local.fb && var.public_access ? 1 : 0
  provider     = google-beta
  site_id      = google_firebase_hosting_site.app[0].site_id
  version_name = google_firebase_hosting_version.app[0].name
  message      = "terraform apply"
}

# --------------------------------------------------------------------------- demo sign-ins (passwords never in git)
resource "random_password" "demo" {
  for_each         = local.fb ? var.demo_personas : {}
  length           = 16
  special          = false
  override_special = ""
}

locals {
  demo_email = { for k, p in var.demo_personas : k => "${k}@demo.${var.project_id}.firebaseapp.com" }
  demo_users = local.fb ? join("\n", [
    for k, p in var.demo_personas : join("|", [
      local.demo_email[k], random_password.demo[k].result,
      jsonencode({ for ck, cv in { role = p.role, teacher_id = p.teacher_id, school_id = p.school_id } : ck => cv if cv != null })
    ])
  ]) : ""
}

resource "google_secret_manager_secret" "demo_accounts" {
  count     = local.fb ? 1 : 0
  secret_id = "demo-accounts"
  replication {
    user_managed {
      replicas { location = local.loc.secrets }
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "demo_accounts" {
  count  = local.fb ? 1 : 0
  secret = google_secret_manager_secret.demo_accounts[0].id
  secret_data = jsonencode({ for k, p in var.demo_personas : k => {
    email = local.demo_email[k], password = random_password.demo[k].result, role = p.role
  } })
}

resource "terraform_data" "demo_users" {
  count            = local.fb ? 1 : 0
  triggers_replace = [sha256(local.demo_users)]

  provisioner "local-exec" {
    command     = "bash ${local.repo_root}/scripts/demo-users.sh ${var.project_id}"
    environment = { DEMO_USERS = local.demo_users }
  }
  depends_on = [google_identity_platform_config.auth]
}
