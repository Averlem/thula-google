# Stage 1 of 2: the project itself, its billing link, and the bucket for the main stack's remote state.
# Uses local state (terraform.tfstate in this folder, git-ignored). Run once:
#
#   terraform -chdir=infra/bootstrap init
#   terraform -chdir=infra/bootstrap apply -var project_id=<id> -var billing_account=<XXXXXX-XXXXXX-XXXXXX> [-var org_id=<org>]
#
# Then the main stack:  terraform -chdir=infra init -backend-config="bucket=<id>-tfstate" && terraform -chdir=infra apply
terraform {
  required_version = ">= 1.9"
  required_providers {
    google = { source = "hashicorp/google", version = ">= 7.0, < 8.0" }
  }
}

variable "project_id" {
  type        = string
  description = "Globally unique project id to create, e.g. thula-averlem"
}

variable "project_name" {
  type    = string
  default = "Thula"
}

variable "billing_account" {
  type        = string
  description = "Open billing account id. Free Trial accounts work; GPUs are not available on them."
}

variable "org_id" {
  type        = string
  default     = null
  description = "Organization id to create the project under (null = no organization)."
}

variable "region" {
  type    = string
  default = "asia-south1"
}

variable "deletion_policy" {
  type        = string
  default     = "PREVENT"
  description = "Set to DELETE to allow terraform destroy to delete the whole project."
}

variable "allow_external_members" {
  type        = bool
  default     = false
  description = <<-EOT
    Many organizations restrict IAM members to their own domain (iam.allowedPolicyMemberDomains). Set true to add a
    project-level exception (needs Org Policy Admin) so accounts from other domains, e.g. judges' Gmail accounts in
    iap_members, can be granted access. This alone makes nothing public: the main stack grants allUsers only when
    its public_access is true.
  EOT
}

provider "google" {
  region = var.region
}

# Calls billed to the new project (the Org Policy API needs a quota project).
provider "google" {
  alias                 = "in_project"
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}

resource "google_project" "thula" {
  project_id          = var.project_id
  name                = var.project_name
  org_id              = var.org_id
  billing_account     = var.billing_account
  auto_create_network = false
  deletion_policy     = var.deletion_policy
  labels              = { app = "thula", event = "ai-kasthiram-2026", data = "synthetic" }
}

resource "google_project_service" "bootstrap" {
  for_each                   = toset(["storage.googleapis.com", "serviceusage.googleapis.com", "cloudresourcemanager.googleapis.com", "cloudbilling.googleapis.com", "orgpolicy.googleapis.com", "billingbudgets.googleapis.com"])
  project                    = google_project.thula.project_id
  service                    = each.value
  disable_on_destroy         = false
  disable_dependent_services = false
}

resource "google_storage_bucket" "tfstate" {
  project                     = google_project.thula.project_id
  name                        = "${var.project_id}-tfstate"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  versioning { enabled = true }
  lifecycle_rule {
    condition { num_newer_versions = 20 }
    action { type = "Delete" }
  }
  depends_on = [google_project_service.bootstrap]
}

resource "google_org_policy_policy" "public_members" {
  count    = var.allow_external_members && var.org_id != null ? 1 : 0
  provider = google.in_project
  name     = "projects/${google_project.thula.project_id}/policies/iam.allowedPolicyMemberDomains"
  parent   = "projects/${google_project.thula.project_id}"
  spec {
    rules { allow_all = "TRUE" }
  }
  depends_on = [google_project_service.bootstrap]
}

output "project_id" { value = google_project.thula.project_id }
output "project_number" { value = google_project.thula.number }
output "state_bucket" { value = google_storage_bucket.tfstate.name }
output "next" {
  value = "terraform -chdir=infra init -backend-config=\"bucket=${google_storage_bucket.tfstate.name}\" && terraform -chdir=infra apply -var-file=terraform.tfvars"
}
