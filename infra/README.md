# Thula infrastructure (Terraform)

Every cloud resource is created by Terraform, so anyone can recreate the whole system in their own Google Cloud
project with two `apply` commands. Steps that have no Terraform resource are run by Terraform itself
(`terraform_data` with a script in `scripts/`). The only console step is optional: letting accounts from outside
your organization through Identity-Aware Proxy (see [Access](#access)).

## Prerequisites

- Terraform ≥ 1.9, and the Google Cloud CLI logged in **twice**: `gcloud auth login` and
  `gcloud auth application-default login`. Builds and the scripted steps use the CLI. (Instead of the second
  login you can `export GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token)`, valid for one hour.)
- `bash`, `curl` and `python3` on PATH (used by the scripts).
- An **open** billing account where you are Billing Admin. Free Trial accounts work; the design needs no GPUs.
  A billing account links a limited number of projects (often 5); unlink an idle one if `make bootstrap` fails with
  "Precondition check failed".
- **Firebase terms accepted once by your Google account.** If you have never used Firebase, Google refuses to add it
  to a project (`403 The caller does not have permission` on `google_firebase_project`). Fix: open
  https://console.firebase.google.com, choose **Add Firebase to a Google Cloud project**, pick your project, accept
  the terms, turn Google Analytics off, then run
  `terraform -chdir=infra import 'google_firebase_project.this[0]' projects/<project_id>` and `make deploy` again.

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
`gcloud secrets versions access latest --secret=demo-accounts --project <project_id>`.
Load the synthetic district (also runs nightly): `make seed`.

## Access

Nothing is public by default (`public_access = false`):

- **Web app** (`thula-web`): behind Identity-Aware Proxy. Only the accounts in `iap_members` get past Google
  sign-in; inside, each person signs in with a demo account, which decides their role. The API runs as a sidecar in
  the same service, so the browser talks to one origin.
- **API** (`thula-api`): IAM only. Callers are the nightly reset (pipeline service account) and the agents.
- **Buckets**: public access prevention enforced.

**Accounts from outside your organization** (for example a Gmail account), or any account when the project has no
organization, need one console step, because IAP's default OAuth client admits only in-organization users and
Google no longer lets Terraform create OAuth clients:

1. Console, **Security, Identity-Aware Proxy**: select `thula-web` and turn IAP off and on once. The console then
   creates a custom OAuth client for the project.
2. **Google Auth Platform, Audience**: **Make external**, and keep the publishing status in **Testing** with the same
   accounts added as test users (or publish the app).
3. If your organization restricts IAM members to its own domain, set `allow_external_members = true` in
   `infra/bootstrap/terraform.tfvars` and run `make bootstrap` again (needs Org Policy Administrator).

Without IAP, a project owner can always open the app privately:
`gcloud run services proxy thula-web --region asia-south1 --project <project_id>` and browse http://localhost:8080.

To serve an anonymous public link instead, set `public_access = true`: Firebase Hosting then fronts the web app and
API, and the application still requires a demo sign-in for every role except the public results page.

To deploy a subset while parts are unfinished, set `components = { guard = false }` in `terraform.tfvars`. A
component is skipped automatically while its `Dockerfile` does not exist yet.

## What Terraform creates

| Area | Resources |
|---|---|
| Project | project + billing link, state bucket (bootstrap); ~36 APIs; service agents |
| Identity | 5 service accounts (`api`, `agents`, `pipeline`, `guard`, `build`), least-privilege roles |
| Data | Firestore (Native) + clause vector index; buckets `circulars` and `uploads` (30-day deletion); BigQuery `thula` tables (`bq_schemas/`) and `thula_views` authorised views (`bq_views/`); Secret Manager |
| AI | Document AI OCR processor; Vertex AI Search data store + engine, with circular PDFs uploaded and imported; Model Armor template; Translation glossary from `data/glossary/terms.csv`; Agent Engine (ADK agents from `agents/`) |
| Compute | Images built by Cloud Build (tag = hash of sources); Cloud Run `thula-api`, `thula-web` (nginx + API sidecar), `thula-guard` (Gemma on CPU), `thula-pipeline`; Eventarc trigger on uploads |
| Web | Firebase project, web app, Identity Platform (email sign-in, no self sign-up), demo accounts with role claims, App Check (reCAPTCHA Enterprise); Identity-Aware Proxy on `thula-web` for `iap_members` (default), or Firebase Hosting when `public_access = true` |
| Maps | Browser key (Maps JS, referrer-restricted), server key (Routes API, in Secret Manager) |
| Operations | Budget alerts at 10/25/50/90% (+ forecast 100%), Cloud Run 5xx alert, uptime check + alert (public mode only), nightly demo reset (Cloud Scheduler), Artifact Registry clean-up |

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
| Web warm instance | `web_min_instances = 1` keeps one full web instance (5 vCPU, about 8.5 GiB with the API sidecar) warm: a large share of the credit. This deployment keeps 0 |
| Cloud Build | the guard image (Gemma weights) is the slow, large one |

To tear down: `make destroy` (main stack). The project itself is protected; set `deletion_policy = "DELETE"`
in the bootstrap variables to allow deleting it.

## If an apply is interrupted

Seen on 9 Dec 2026, when the network dropped mid-apply: Terraform cannot upload its state or release the lock, and
writes the state it has to `infra/errored.tfstate`. Nothing is lost if you push that file back:

```bash
cd infra
gcloud storage objects describe gs://<project>-tfstate/thula/main/default.tflock --format="value(generation)"
terraform force-unlock -force <generation>   # the GCS backend's lock id is the lock object's generation
terraform state push errored.tfstate         # only if its serial is higher than the remote state's
rm errored.tfstate && terraform plan         # the plan shows what still needs doing
```

Vertex AI Search keeps a deleted data store's id for a few hours; to recreate one sooner, give it a new id
(`ai_services.tf`).

## Live smoke test

`scripts/live_smoke.py` exercises every user-facing feature end to end, once per demo role (public, teacher,
principal, board, ministry, admin), and prints one PASS / FAIL / SKIP line per check with its latency, then a
summary. Exit code 1 on any FAIL. Standard library only.

```bash
python3 scripts/live_smoke.py --project <project_id>            # cloud: gcloud as a project owner
python3 scripts/live_smoke.py --local http://127.0.0.1:8000 --reset   # local API, X-Demo-* headers, no Google calls
```

Cloud mode reads the `thula-api` URL, the `demo-accounts` secret and the Firebase web API key with `gcloud`, signs
each persona in, and sends the operator's identity token in `Authorization` (Cloud Run IAM) with the persona's
Firebase ID token in `X-Firebase-Auth`. Passwords and tokens are never printed. `--only teacher,board` limits the
roles; `--skip-ai` skips checks that need Gemini, TTS, Translation or Vertex AI Search. On the deployment an AI
check fails if it falls back to stub or offline output (for example archive search not served by Vertex AI Search).
With `THULA_APPCHECK=enforce` the signed-in checks fail (a script cannot obtain an App Check token).

It changes demo state: it solves and approves a plan labelled `live-smoke ...` (which becomes the public results),
runs a 5 km policy-lab scenario, makes a no-op board override on that plan, generates and releases the demo
teacher's letters, records a staffing confirmation for the demo principal's school and leaves an unconfirmed intake
draft. It never confirms or edits teacher requests, so the data version is unchanged. The nightly demo reset
clears all of it except the (append-only) audit log entries.
