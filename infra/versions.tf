terraform {
  required_version = ">= 1.9"
  required_providers {
    google      = { source = "hashicorp/google", version = ">= 7.0, < 8.0" }
    google-beta = { source = "hashicorp/google-beta", version = ">= 7.0, < 8.0" }
    random      = { source = "hashicorp/random", version = ">= 3.6, < 4.0" }
    external    = { source = "hashicorp/external", version = ">= 2.3, < 3.0" }
  }
  # bucket is passed at init time: terraform init -backend-config="bucket=<project>-tfstate"
  backend "gcs" {
    prefix = "thula/main"
  }
}

provider "google" {
  project               = var.project_id
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}

provider "google-beta" {
  project               = var.project_id
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}
