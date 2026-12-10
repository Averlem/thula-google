# How access is controlled

For reviewers. Every statement points to the file that implements it. This describes the default deployment
(`public_access = false` in `infra/variables.tf`); the last section says what changes when it is `true`.
All people in the system are synthetic.

## Threat model

1. Anyone on the internet: must not reach the app, the API, the buckets or the data at all.
2. A Google account that is not on the access list: must stop at Google sign-in.
3. A signed-in user (teacher, principal): must not read or change another teacher's or another school's records.
4. A script or bot with a valid login: must not run up model, OCR or solver costs without limit.
5. Our own workloads: each service account gets only the roles its job needs, and every decision is logged.

## Layers, outside in

| # | Layer | What it does | Enforced in |
|---|---|---|---|
| 1 | Identity-Aware Proxy (IAP) | `thula-web` has IAP on (`iap_enabled = !var.public_access`). Only accounts in `var.iap_members` hold `roles/iap.httpsResourceAccessor`; the default list is empty. The IAP service agent is the only extra `roles/run.invoker` on `thula-web`. | `infra/run.tf` (`google_cloud_run_v2_service.web`, `web_iap_agent`, `web_users`), `infra/variables.tf` (`iap_members`) |
| 2 | One origin | nginx in `thula-web` serves the PWA and forwards `/api/` to the API container on 127.0.0.1:8081 in the same instance, so IAP guards both. | `web/nginx.conf.template`, `infra/run.tf` |
| 3 | Firebase Auth demo accounts | Identity Platform with email/password only, phone off, self sign-up and self deletion disabled. Accounts are created by a script with server-set custom claims `role`, `teacher_id`, `school_id`; the browser cannot set claims. Passwords are random (16 characters), stored in the Secret Manager secret `demo-accounts` and, like every Terraform-generated secret, in the Terraform state in `gs://<project>-tfstate` (see Known limits). | `infra/firebase.tf` (`google_identity_platform_config.auth`, `random_password.demo`, `demo_accounts`), `scripts/demo-users.sh`, `infra/variables.tf` (`demo_personas`) |
| 4 | Token on every API call | The browser sends its Firebase ID token in `X-Firebase-Auth` (IAP owns `Authorization`). The API verifies it against the project and reads the role from the claims; an unknown role becomes `public`. Local demo headers (`X-Demo-Role`) are honoured only when `THULA_MODE=local`. | `api/thula/api/deps.py` (`principal`, `_verify_bearer`), `web/lib/auth.tsx` |
| 5 | App Check | The browser attaches a reCAPTCHA Enterprise App Check token (`X-Firebase-AppCheck`). For Firebase user requests the API verifies it: `THULA_APPCHECK = off`, `monitor` (verify, log, allow) or `enforce` (401). Terraform sets `var.app_check_api`, default `monitor`. Service accounts are not checked. | `api/thula/api/deps.py` (`_check_app_check`), `web/lib/firebase.ts`, `infra/firebase.tf`, `infra/run.tf` (`THULA_APPCHECK`) |
| 6 | Role checks | `require(...)` allows only the listed roles (plus `admin` and `service`). Per-route checks: a teacher reads only their own record, letter, why-not case and plan items; a principal acts only for their own school; plans are hidden from teachers and principals until approved. | `api/thula/api/deps.py` (`require`), `api/thula/api/routes_core.py` (`teacher`, `_own_school`, `list_requests`, `confirm_request`, `plan_items`, `why_not`), `api/thula/api/routes_letters.py` (`_readable`), `api/thula/api/routes_intake.py` (`_can_act_for`), `api/thula/api/routes_compiler.py`, `api/thula/api/routes_rules.py`, `api/thula/api/routes_ask.py` |
| 7 | Rate limits | Token buckets per caller (verified uid, or client IP when anonymous): `ai` 30/60 s, `intake` 10/60 s, `solve` 6/60 s by default; 429 with `Retry-After`. On by default in cloud mode; service accounts are exempt. | `api/thula/api/ratelimit.py`, used in `routes_core.py`, `routes_ask.py`, `routes_intake.py`, `routes_letters.py` |
| 8 | Service-to-service IAM | `thula-api` has no public invoker: only the pipeline service account (nightly reset by Cloud Scheduler with an OIDC token) and the agents service account hold `roles/run.invoker`. The API accepts a Google OIDC token only from `thula-pipeline`, `thula-agents` or `thula-api` in this project, and only with this service's own URL as audience. `thula-guard` is invokable by the api and pipeline accounts only; `thula-pipeline` has internal-only ingress. | `infra/run.tf` (`pipeline_invoke_api`, `guard_invokers`, `pipeline_invoker`), `infra/agent_engine.tf` (`agents_invoke_api`), `infra/scheduler.tf`, `api/thula/api/deps.py` (`_verify_bearer`) |
| 9 | Data protections | Buckets: uniform bucket-level access and public access prevention `enforced`; teacher uploads deleted after 30 days. Firestore delete protection on. Secrets in Secret Manager; the API reads only `maps-server-key`. The browser has no Firestore or Storage client: all data goes through the API. | `infra/storage.tf`, `infra/firestore.tf`, `infra/secrets.tf`, `web/lib/firebase.ts` (imports only app, auth, app-check) |
| 10 | Audit log | `audit_log` is append-only in the store: `put`, `put_many` and `clear` refuse or skip it; only `audit()` writes. Actions logged include request submission and confirmation, staffing confirmation, plan creation and approval, overrides, appeal simulations, rule approval and rejection, circular upload and compilation, letter release and demo reset. The board reads it at `GET /api/audit`. | `api/thula/store.py`, `api/thula/api/routes_core.py` (`audit_log`) |
| 11 | Organization policies | The deploying organization enforces domain-restricted sharing (`iam.allowedPolicyMemberDomains`), no service-account key creation and uniform bucket-level access. These are set on the organization, not in this repository; the only project-level exception Terraform can add is `allow_external_members` (default `false`; `true` in the judging deployment, for the public link). | `infra/bootstrap/main.tf` (`google_org_policy_policy.public_members`, `allow_external_members`), `infra/bootstrap/terraform.tfvars.example` |

## Who can reach what

"Public routes" are the API routes that need no sign-in: `/health`, `/district`, `/schools/{id}`, `/public/results`,
circular pages, clause and archive search, glossary lookup (`api/thula/api/routes_core.py`,
`routes_compiler.py`, `routes_letters.py`). They return school-level and circular data, no personal records.

| Caller | `thula-web` (PWA + `/api/`) | `thula-api` | Data stores |
|---|---|---|---|
| Anonymous (internet) | 302 to Google sign-in (IAP) | 403 (Cloud Run IAM) | None |
| Google account not in `iap_members` | IAP access-denied page after Google sign-in | 403 | None |
| IAP member, no demo login | PWA loads; API answers public routes only; anything else 401 or 403 | 403 | None |
| Teacher (demo account) | Own record, own requests and intake jobs, own letter (once released), own why-not, own items of approved plans, assistant | 403 | Only through the API |
| Principal | Own school's requests, teachers and staffing confirmation; approved plans filtered to own school | 403 | Only through the API |
| Transfer Board | Requests, plans, approval, overrides, appeals, rulebook, letters, staffing confirmations, `GET /api/audit` | 403 | Only through the API |
| Ministry | Plans, chains, scenarios (policy lab), rulebooks read-only, Ask Thula | 403 | Only through the API |
| Admin (demo account) | Everything `require()` allows, including `POST /admin/reset-demo` | 403 | Only through the API |
| Pipeline service account | No IAP grant | Invoker; acts as role `service` (all routes); used for the nightly reset | Firestore, uploads bucket (read) |
| Agents service account | No IAP grant | Invoker; acts as `service`, or as the end user's role when it sends `X-Thula-Role` (never `admin` or `service`) | None directly: search, Ask Thula and files go through the API |
| Project owner | Through IAP only if granted access like anyone else | Passes Cloud Run IAM; the API still requires a Firebase or service-account token | Everything (owner can read secrets, edit Firestore, change IAM) |

## Service accounts

All five are created in `infra/iam.tf` as `thula-<name>@<project>.iam.gserviceaccount.com`. No keys are created by
Terraform; workloads use their attached identity.

| Account | Runs | Project roles (`infra/iam.tf`) | Resource-level grants |
|---|---|---|---|
| `thula-api` | `thula-api` and the API sidecar in `thula-web` | `roles/datastore.user`, `roles/bigquery.jobUser`, `roles/aiplatform.user`, `roles/documentai.apiUser`, `roles/cloudtranslate.user`, `roles/discoveryengine.viewer`, `roles/modelarmor.user`, `roles/speech.client`, `roles/logging.logWriter`, `roles/cloudtrace.agent`, `roles/monitoring.metricWriter`, `roles/serviceusage.serviceUsageConsumer` | `roles/bigquery.dataEditor` on dataset `thula` and `roles/bigquery.dataViewer` on the views dataset (`infra/bigquery.tf`); `roles/storage.objectViewer` and `roles/storage.objectCreator` on the circulars bucket (board uploads a circular) and on the uploads bucket (intake uploads; `/intake/ocr` and `/intake/stt` read an upload) (`infra/storage.tf`); `roles/secretmanager.secretAccessor` on `maps-server-key` (`infra/secrets.tf`); `roles/run.invoker` on `thula-guard` when deployed (`infra/run.tf`) |
| `thula-agents` | ADK agents on Vertex AI Agent Engine | `roles/aiplatform.user`, `roles/aiplatform.sessionUser`, `roles/aiplatform.memoryUser` (Sessions and Memory Bank: no longer part of `aiplatform.user` since 7 Dec 2026), `roles/modelarmor.user`, `roles/logging.logWriter`, `roles/cloudtrace.agent`, `roles/serviceusage.serviceUsageConsumer` | `roles/run.invoker` on `thula-api` (`infra/agent_engine.tf`). Archive search, Ask Thula and files are reached through the API, so the agents hold no search, BigQuery or Storage roles |
| `thula-pipeline` | Eventarc upload pipeline, Cloud Scheduler reset | `roles/datastore.user`, `roles/documentai.apiUser`, `roles/speech.client`, `roles/aiplatform.user`, `roles/modelarmor.user`, `roles/eventarc.eventReceiver`, `roles/logging.logWriter`, `roles/cloudtrace.agent`, `roles/serviceusage.serviceUsageConsumer` | `roles/storage.objectViewer` on the uploads bucket (it only reads the uploaded file) (`infra/storage.tf`); `roles/run.invoker` on `thula-api`, and on `thula-pipeline` and `thula-guard` when deployed (`infra/run.tf`) |
| `thula-guard` | Gemma privacy guard on Cloud Run | `roles/logging.logWriter`, `roles/monitoring.metricWriter` | None |
| `thula-build` | Cloud Build image builds | `roles/logging.logWriter`, `roles/storage.objectViewer` | `roles/artifactregistry.writer` on the `thula` repository (`infra/iam.tf`) |

Three Google-managed identities also get grants: the Cloud Storage service agent has `roles/pubsub.publisher` for
Eventarc (`infra/iam.tf`); the IAP service agent has `roles/run.invoker` on `thula-web` (`infra/run.tf`); the
Vertex AI Search service agent has `roles/storage.legacyBucketReader`, `roles/storage.objectViewer` and
`roles/storage.objectCreator` on the circulars bucket only, to import the PDFs and write import errors under
`search-import-errors/` (`infra/ai_services.tf`).

## Checking it

`scripts/access-check.sh <project_id>` is read-only. It checks that anonymous requests to `thula-web` are redirected
to Google sign-in, that `thula-api` answers 403, that no Cloud Run service grants `allUsers` or
`allAuthenticatedUsers`, that the Terraform-managed buckets enforce public access prevention, that no `thula-*`
service account has a user-managed key, that IAP is enabled on `thula-web` and that Identity Platform self sign-up
is disabled. It prints PASS or FAIL per check and exits non-zero on any FAIL. Demo logins:
`gcloud secrets versions access latest --secret=demo-accounts --project <project_id>`.

## Access fixes covered by regression tests

`scripts/live_smoke.py` signs in as every role and calls every feature; the unit tests cover each route's rules.
These access holes were found that way, fixed, and are covered by regression tests (`api/tests/test_integration.py`,
`api/tests/test_unit_api_auth.py`):

- `GET /compiler/jobs/{id}` had no role check and read the shared `jobs` collection, so anyone holding a job id
  could read a teacher's intake job (the redacted draft). It is now board-only and serves compile jobs only.
- `GET /plans/{id}/why-not/{teacher}` let a teacher query a draft plan and a principal query another school's
  teacher. It now follows the plan-items rules: approved plans only, own case or own school.

- `POST /requests/{id}/confirm` accepted an intake draft's id, so an officer could confirm a draft the teacher had
  not checked. Only a teacher's own request is confirmed there; a draft is confirmed by the teacher through
  `/intake/jobs/{id}/confirm`.

## Known limits

- **The audit log is append-only in application code only.** `api/thula/store.py` refuses to overwrite it, but
  anyone with Firestore write access (the `thula-api` and `thula-pipeline` service accounts, a project owner) can
  still edit or delete documents directly. Denied requests (401/403) are not written to it; they appear only in
  the Cloud Run request logs.
- **Rate limits are per instance.** Buckets live in memory, so the effective limit is up to N times the number of
  instances (max 3 per service, `infra/run.tf`) and resets on restart. Anonymous callers are keyed by client IP,
  best effort (`api/thula/api/ratelimit.py`).
- **App Check is in monitor mode by default.** Missing or invalid tokens are logged and the request is allowed
  (`var.app_check_api = "monitor"`). Switching to `enforce` is one variable. App Check is not enforced on Firebase
  AI Logic, which its API does not support (`infra/variables.tf`, `app_check_enforced_services`).
- **Voice goes from the browser to Gemini directly.** `web/components/VoiceSession.tsx` uses Firebase AI Logic,
  not the API, so the API's role checks and rate limits do not apply to it. The teacher page hides it from other
  roles (client-side `RoleGate`), and sessions are capped at 5 minutes and stopped when the page is hidden. The
  bundle that contains the Firebase config is only served behind IAP.
- **Demo accounts share passwords through Secret Manager.** One account per role (`infra/variables.tf`,
  `demo_personas`), so everyone given the secret signs in as the same teacher, principal or board member and the
  audit log cannot tell them apart. Anyone with `roles/secretmanager.secretAccessor` on the project (owners
  included) can read every password, including the admin account's.
- **`admin` and `service` pass every role check.** `require()` always allows them (`api/thula/api/deps.py`). The
  pipeline service account therefore has full API rights once invoked, and the agents service account can act as
  any end-user role it names (`X-Thula-Role`). That role comes from session state, which only the API writes: it
  opens each Agent Engine session itself, from the user's verified Firebase token, and records who opened it for
  which assistant (`api/thula/api/routes_ask.py`). The engine is callable only by principals with
  `aiplatform.reasoningEngines.query`, which comes with `roles/aiplatform.user`: the api, pipeline and agents
  service accounts and project owners, none of them end users, so a user cannot open a session with a role of
  their choosing. (Narrowing query rights to the api account alone would need a resource-level grant instead of
  the project-level `aiplatform.user`; not done.) Inside the engine the router and every agent's role guard check the role
  again (`agents/thula_agents/agent.py`, `guards.py`). The ADK server inside the engine's container logs "no
  authentication" at startup: it is not exposed. The only way in is Agent Engine's API (`:query`, `:streamQuery`),
  which checks IAM first.
- **No IAP check inside the API.** The sidecar does not verify the IAP JWT; it relies on Cloud Run allowing only
  IAP-proxied traffic to `thula-web`.
- **`thula-build` has project-level `roles/storage.objectViewer`**, which covers every bucket in the project,
  including uploads and the Terraform state bucket (`infra/iam.tf`). The state holds the demo passwords and the
  Maps keys, as Terraform state does for every secret Terraform generates. Narrowing it needs a dedicated build
  source bucket; not done.
- **Firestore has no security rules in this repository.** The browser never uses the Firestore SDK, so access is
  by IAM only (the API and pipeline service accounts and project owners).
- **Organization policies are not in Terraform.** They come from the deploying organization; another organization
  may not have them. `scripts/access-check.sh` checks their effects (no keys, public access prevention) rather than
  the policies themselves.

## If `public_access = true`

Not used by default; the judging deployment uses it so judges can open the app without an account. Terraform then
turns IAP off on `thula-web`, grants `allUsers` `roles/run.invoker` on `thula-api` and `thula-web`, and serves both
through Firebase Hosting (`infra/run.tf`, `infra/firebase.tf`). The judging deployment applies only the `thula-web`
part: its API stays private behind the web app's sidecar. The
application still requires a demo sign-in for every role except the public routes. It needs an organization-policy
exception in `infra/bootstrap` where domain-restricted sharing is enforced.
