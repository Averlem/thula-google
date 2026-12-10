variable "project_id" {
  type        = string
  description = "GCP project id (created by infra/bootstrap)"
}

variable "billing_account" {
  type        = string
  description = "Billing account id (XXXXXX-XXXXXX-XXXXXX), for the budget"
}

variable "region" {
  type        = string
  default     = "asia-south1"
  description = "Primary region. Services not offered here are listed in regions.tf with their exception."
}

variable "budget_usd" {
  type    = number
  default = 300
}

variable "alert_emails" {
  type        = list(string)
  default     = []
  description = "Emails for budget, uptime and error alerts (billing admins always get budget alerts)."
}

variable "web_min_instances" {
  type        = number
  default     = 0
  description = "Keeps one full web instance warm (5 vCPU and about 8.5 GiB with the API sidecar): a large share of a Free Trial credit. Leave 0 unless cold starts must be avoided and the cost is accepted."
}

variable "components" {
  type = object({
    web      = optional(bool, true)
    guard    = optional(bool, true)
    pipeline = optional(bool, true)
    agents   = optional(bool, true)
    firebase = optional(bool, true)
    search   = optional(bool, true)
  })
  default     = {}
  description = "Turn components off to deploy a subset. A component is also skipped while its source (Dockerfile) does not exist yet."
}

variable "models" {
  type = object({
    flash = optional(string, "gemini-3.8-flash")
    # Answers when `flash` is out of capacity (agents: agent.FallbackGemini; API and pipeline: thula.ai); "" = none.
    fallback = optional(string, "gemini-3.5-flash")
    lite     = optional(string, "gemini-3.5-flash-lite")
    embed    = optional(string, "gemini-embedding-2")
    live     = optional(string, "gemini-live-2.5-flash-native-audio")
    tts      = optional(string, "gemini-2.5-flash-tts")
  })
  default     = {}
  description = "Model ids are configuration (project doc 4.1): set the ids that are served in your project."
}

variable "agents_entrypoint" {
  type = object({
    module = optional(string, "thula_agents.app")
    object = optional(string, "app")
  })
  default = {}
}

variable "agent_engine_min_instances" {
  type        = number
  default     = 0
  description = "0 scales Agent Engine to zero (a cold start of several seconds on the first turn). 1 keeps one warm; idle minimum instances are not billed while min_instances is in Preview (Dec 2026), but Google says that may change."
}

variable "demo_personas" {
  type = map(object({
    role       = string
    teacher_id = optional(string)
    school_id  = optional(string)
  }))
  default = {
    board     = { role = "board" }
    ministry  = { role = "ministry" }
    principal = { role = "principal", school_id = "S5114" }
    teacher   = { role = "teacher", teacher_id = "T00042" }
    admin     = { role = "admin" }
  }
  description = "Demo sign-ins created in Identity Platform. teacher_id / school_id must exist in the seeded synthetic data."
}

variable "app_check_enforced_services" {
  type        = list(string)
  default     = []
  description = <<-EOT
    Firebase services where App Check is enforced, e.g. ["firestore.googleapis.com"] (ids the App Check API accepts:
    identitytoolkit, firestore, firebasedatabase, firebasestorage...). Firebase AI Logic (firebasevertexai) is not
    accepted by this API ("Service not supported"), so it is not enforced here. The web app sends App Check tokens
    and the API verifies them itself (var.app_check_api).
  EOT
}

variable "public_access" {
  type        = bool
  default     = false
  description = <<-EOT
    false (default): nothing is reachable anonymously; Cloud Run services accept only callers with run.invoker
    (team accounts, the pipeline and agent service accounts). true: grants allUsers run.invoker on the API and web
    so Firebase Hosting can serve the live link (needs the org-policy exception in infra/bootstrap).
  EOT
}

variable "iap_members" {
  type        = list(string)
  default     = []
  description = <<-EOT
    Who may open the web app through Identity-Aware Proxy, e.g. ["user:you@example.com", "group:team@example.com",
    "domain:example.com"]. Accounts outside the project's organization (or any account when the project has no
    organization) also need the one-time console step in README.md: IAP custom OAuth client, audience External.
  EOT
  validation {
    condition     = alltrue([for m in var.iap_members : can(regex("^(user|group|domain|serviceAccount):", m))])
    error_message = "iap_members: user:, group:, domain: or serviceAccount: members only (never allUsers)."
  }
}

variable "mfa_state" {
  type        = string
  default     = "ENABLED"
  description = "Two-step verification (authenticator app, TOTP) in Identity Platform: DISABLED | ENABLED (each user may turn it on) | MANDATORY."
  validation {
    condition     = contains(["DISABLED", "ENABLED", "MANDATORY"], var.mfa_state)
    error_message = "mfa_state: DISABLED, ENABLED or MANDATORY."
  }
}

variable "require_mfa_roles" {
  type        = list(string)
  default     = []
  description = "Roles whose API calls need a token from a two-step sign-in, e.g. [\"board\", \"admin\"]. Empty: not required. Turn on only after those users have set up an authenticator app."
}

variable "google_signin_client_id" {
  type        = string
  default     = ""
  description = "OAuth web client id for Sign in with Google (Google Auth Platform > Clients). Empty: off."
}

variable "google_signin_client_secret" {
  type      = string
  default   = ""
  sensitive = true
}

variable "apple_signin_services_id" {
  type        = string
  default     = ""
  description = "Sign in with Apple (needs an Apple Developer account): the Services ID. Empty: off."
}

variable "apple_signin_client_secret" {
  type        = string
  default     = ""
  sensitive   = true
  description = "The JWT signed with the Sign in with Apple key (team id, key id); Apple lets it live at most 6 months."
}

variable "app_check_api" {
  type        = string
  default     = "monitor"
  description = "How the API treats App Check tokens on browser requests: off | monitor (verify and log, allow) | enforce (401 when missing or invalid). Service accounts are never checked."
  validation {
    condition     = contains(["off", "monitor", "enforce"], var.app_check_api)
    error_message = "app_check_api must be off, monitor or enforce."
  }
}
