# Thula: common tasks. Cloud deploys are Terraform only (see infra/README.md).
SHELL  := /bin/bash
PY     ?= .venv/bin/python
TFVARS ?= terraform.tfvars

.PHONY: help venv test local local-web down fmt validate bootstrap init plan deploy destroy seed

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-12s %s\n", $$1, $$2}'

venv: ## Create .venv (Python 3.12) with the API package and test deps
	python3.12 -m venv .venv && .venv/bin/pip install -q -e "api[dev]"

test: ## Run the API test suite (stub AI, no cloud)
	THULA_MODE=local THULA_AI_MODE=stub $(PY) -m pytest -q api/tests

local: ## Run the API locally in Docker (in-memory store, stubbed AI)
	docker compose up --build api

local-web: ## Run API + web locally in Docker
	docker compose --profile web up --build

down: ## Stop local containers
	docker compose --profile web down

fmt: ## Format Terraform
	terraform -chdir=infra fmt -recursive

validate: ## Offline Terraform checks (no cloud access)
	terraform -chdir=infra fmt -check -recursive
	terraform -chdir=infra/bootstrap init -backend=false -input=false >/dev/null && terraform -chdir=infra/bootstrap validate
	terraform -chdir=infra init -backend=false -input=false >/dev/null && terraform -chdir=infra validate

bootstrap: ## Create the project, link billing, create the state bucket (once; uses infra/bootstrap/terraform.tfvars)
	terraform -chdir=infra/bootstrap init && terraform -chdir=infra/bootstrap apply -var-file=$(TFVARS)

init: ## Point the main stack at the remote state bucket
	terraform -chdir=infra init -reconfigure -backend-config="bucket=$$(terraform -chdir=infra/bootstrap output -raw state_bucket)"

plan: init ## Show what deploy would change
	terraform -chdir=infra plan -var-file=$(TFVARS)

deploy: init ## Build images and deploy everything (uses infra/terraform.tfvars)
	terraform -chdir=infra apply -var-file=$(TFVARS)

destroy: init ## Remove all resources of the main stack (the project itself stays)
	terraform -chdir=infra destroy -var-file=$(TFVARS)

seed: ## Re-seed the demo data on the live API (runs the nightly Cloud Scheduler job now)
	gcloud scheduler jobs run thula-demo-reset --location "$$(terraform -chdir=infra output -raw region)" \
	  --project "$$(terraform -chdir=infra output -raw project_id)"
