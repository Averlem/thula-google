variable "project_id" {
  type        = string
  description = "GCP project id"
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

variable "budget_alert_emails" {
  type        = list(string)
  default     = []
  description = "Extra emails for budget alerts (billing admins always get them)."
}

variable "api_image" {
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
  description = "Initial image; make deploy replaces it and Terraform ignores later image changes."
}

variable "web_min_instances" {
  type        = number
  default     = 0
  description = "Set to 1 during judging weeks to avoid cold starts on the live link."
}
