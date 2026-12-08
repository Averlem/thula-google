# Thula infrastructure (Terraform)

Every cloud resource is created by Terraform, so anyone can recreate the whole system in their own Google Cloud
project with two `apply` commands. Steps that have no Terraform resource are run by Terraform itself
(`terraform_data` with a script in `scripts/`). Nothing is clicked in the console.

## Prerequisites

- Terraform ≥ 1.9, and the Google Cloud CLI logged in **twice**: `gcloud auth login` and
  `gcloud auth application-default login`. Builds and the scripted steps use the CLI.
- `bash`, `curl` and `python3` on PATH (used by the scripts).
- An **open** billing account where you are Billing Admin. Free Trial accounts work; the design needs no GPUs.

## Recreate in two commands

```bash
# 1. Project, billing link, remote-state bucket (local state, run once)
cp infra/bootstrap/terraform.tfvars.example infra/bootstrap/terraform.tfvars   # set project_id, billing_account, org_id
make bootstrap

# 2. Everything else: APIs, IAM, data stores, AI services, image builds, Cloud Run, Firebase, Agent Engine
cp infra/terraform.tfvars.example infra/terraform.tfvars                          # same project_id and billing_account
make deploy
```

`terraform -chdir=infra output live_url` prints the link. Demo sign-ins:
`gcloud secrets versions access latest --secret=demo-accounts`.

To deploy a subset while parts are unfinished, set `components = { guard = false }` in `terraform.tfvars`. A
component is skipped automatically while its `Dockerfile` does not exist yet.

## What Terraform creates

| Area | Resources |
|---|---|
| Project | project + billing link, state bucket (bootstrap); ~36 APIs; service agents |
| Identity | 5 service accounts (`api`, `agents`, `pipeline`, `guard`, `build`), least-privilege roles |
| Data | Firestore (Native) + clause vector index; buckets `circulars` and `uploads` (30-day deletion); BigQuery `thula` tables (`bq_schemas/`) and `thula_views` authorised views (`bq_views/`); Secret Manager |
| AI | Document AI OCR processor; Vertex AI Search data store + engine, with circular PDFs uploaded and imported; Model Armor template; Translation glossary from `data/glossary/terms.csv`; Agent Engine (ADK agents from `agents/`) |
| Compute | Images built by Cloud Build (tag = hash of sources); Cloud Run `thula-api`, `thula-web`, `thula-guard` (Gemma on CPU), `thula-pipeline`; Eventarc trigger on uploads |
| Web | Firebase project, web app, Identity Platform (email sign-in, no self sign-up), demo accounts with role claims, App Check (reCAPTCHA Enterprise), Hosting: `/api/**` to the API, everything else to the web service |
| Maps | Browser key (Maps JS, referrer-restricted), server key (Routes API, in Secret Manager) |
| Operations | Budget alerts at 25/50/90% (+ forecast 100%), uptime check + alert, Cloud Run 5xx alert, nightly demo reset (Cloud Scheduler), Artifact Registry clean-up |

## Scripted steps (no Terraform resource exists)

| Step | Script | Re-runs when |
|---|---|---|
| Container builds | `gcloud builds submit` with `scripts/cloudbuild-image.yaml` | source hash or build args change |
| Vertex AI Search document import | `scripts/search-import.sh` | a circular PDF changes |
| Translation glossary | `scripts/glossary.sh` (glossaries are immutable: delete + create) | the glossary CSV changes |
| Demo sign-ins with role claims | `scripts/demo-users.sh` (Identity Toolkit REST) | personas or passwords change |

## Regions

Default region is **asia-south1 (Mumbai)**. These services run elsewhere (`regions.tf`), and the privacy notice says so:

| Service | Location | Why |
|---|---|---|
| Document AI | `us` | asia-south1 needs a single-region access request |
| Vertex AI Search | `global` | data stores are global / us / eu only |
| Gemini (Vertex AI) | `global` endpoint | where the latest models are served |
| Cloud Translation (glossary, Translation LLM) | `us-central1` | documented location for glossaries |
| Speech-to-Text Chirp, Sinhala | `asia-southeast1` | where si-LK is listed |
| Firebase Hosting, Auth, Maps | global | global services |

## Cost notes (US$300 Free Trial credit)

Everything scales to zero; maximum instances are capped on every service. Budget alerts do not stop spending.

| Driver | Notes |
|---|---|
| Vertex AI Search (Enterprise + LLM add-on) | per 1,000 queries, plus index storage. Small for a demo |
| Gemini calls | compiler, intake, letters, agents. The largest variable cost |
| Agent Engine | billed while instances run. `agent_engine_min_instances = 0` avoids a monthly always-on charge |
| Cloud Run guard (4 vCPU, 16 GiB) | only while it is processing uploads; cold start loads Gemma weights |
| Web warm instance | `web_min_instances = 1` during judging, about one small instance-month |
| Cloud Build | the guard image (Gemma weights) is the slow, large one |

To tear down: `make destroy` (main stack). The project itself is protected; set `deletion_policy = "DELETE"`
in the bootstrap variables to allow deleting it.
