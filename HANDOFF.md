# Thula: team handoff (state at 10 Dec 2026, 00:20 Colombo)

For Nethum and Navodhya, and for the AI coding agent each of you uses (Claude Code or Codex). It describes the whole
system, everything built and deployed between the evening of 8 Dec and the early hours of 10 Dec, every decision
and its reason, the measured results, and what is still open. Read it once completely before changing anything.

**Deadline:** Thursday 10 Dec 2026, 23:59 Colombo. Internal freeze 14:00, submit by 22:00.
**Plan from here:** you two review everything and change what needs changing. The project lead then does a final
verification pass with Claude before Stage 8 (submission material) is finished and submitted.

---

## 0. The ten rules (read before touching anything)

These were set by the project lead during the build. They are not suggestions.

1. **Everything in Google Cloud goes through Terraform** (`infra/` and `infra/bootstrap/`). No console clicks, no
   one-off `gcloud ... create`. The judges must be able to recreate the whole system in their own project with two
   `apply` commands (`make bootstrap`, `make deploy`). If something has no Terraform resource, Terraform runs a
   script for it (`terraform_data` + `scripts/*.sh`), as the image builds, search import, glossary and demo users do.
   If you create anything by hand while experimenting, delete it, or put it in Terraform before you finish.
2. **Honesty.** Only claim Google products the demo really uses. Every number in the README, the docs and the
   submission must be measured, and say how. Stub-mode results are labelled `STUB` and never quoted. If something
   slips, drop the claim, don't fake it. Report misses (two targets are missed today; they stay in the docs).
3. **Privacy.** Only synthetic people anywhere: no real names, NIC numbers, phone numbers or emails in code, data,
   tests, prompts or screenshots. The school list is the real 2024 MoE list. Design to Sri Lanka's PDPA (in force 1
   Jan 2027). Never commit anyone's personal email address or the billing account id.
4. **Nothing public.** No `allUsers`, no public buckets, no public links. The web app is behind Identity-Aware Proxy.
   Judges get **no** accounts: the demo video shows the secure sign-in and IAM instead.
5. **No co-author lines in commits.** No `Co-Authored-By:` trailers or similar. Claude Code and Codex may add them
   by default: switch that off, or remove them before committing.
6. **Free Trial credit (about USD 300) must last through Stage 8.** Everything scales to zero; keep it that way. No
   GPUs, no `min_instances` above 0, no long-running jobs. Every live evaluation run and every guard image rebuild
   costs money (see section 7.4). Check the billing page before and after anything big.
7. **Models run in the cloud, never on a laptop.** No local Ollama/Gemma. Use the deployed `thula-guard` service.
   (Thin local scripts that call cloud APIs, such as the evaluation runners and the smoke test, are fine.)
8. **One person deploys at a time, from an up-to-date `main`.** Terraform builds the container images from the
   *working tree of whoever runs `apply`*, uncommitted changes included (section 6.3). Two people applying from
   different branches overwrite each other's deployment.
9. **Verify before you say something is done.** Unit tests, then a deploy, then the live smoke test
   (`scripts/live_smoke.py`) and `scripts/access-check.sh`. Write what you measured in the commit message.
10. **Push to GitHub only after agreeing with the team.** Work on branches and open pull requests into `main`.

---

## 1. What Thula is

Fair, explainable teacher-transfer placement for Sri Lanka's provincial schools. Team Averlem, AI Kasthiram
(DevFest Sri Lanka 2026), Track 1: Government Digitalisation. The spec is `THULA_GDG.pdf` (not in the repo; the
project lead has it).

**AI proposes; the Transfer Board decides.** Nothing is applied until an officer approves it, and every action goes
to an append-only audit log.

| Who | What they get |
|---|---|
| Teacher | Apply by chat, form, photo of a paper form or voice note (si/ta/en). Follow the request, read the decision letter, hear it read aloud, ask "why not my first choice?". Assistant: **Sahaya** |
| Principal | Confirm requests from their own school; confirm or flag staffing needs |
| Transfer Board | Rulebook studio (rules drafted from the circular, each with a verified quote and page), run the plan, replacement chains, why-not, appeal simulation, logged overrides, approve and release letters |
| Ministry | Policy lab (sandbox what-ifs), fairness audit, Ask Thula (plain-language questions answered with checked read-only SQL on BigQuery) |
| Public | Aggregate results per school, no names |

The six main parts:

1. **Policy Compiler.** Document AI OCR of the circular, then clause segmentation, Gemini structured output that
   drafts typed rules, and a check that each rule's quote appears word for word on the cited page. Rules validate
   against `api/thula/rules/rule.schema.json` and carry their own test cases. An officer approves each rule.
2. **Planner.** A lexicographic, exact optimiser in stages: place recruits, fill classrooms (weighted by
   criticality), release long-serving teachers, respect preferences and commute. Each stage is solved as an LP
   (OR-Tools GLOP) restricted to the previous stage's optimal face; CP-SAT is the fallback (section 9.2). Also a
   seniority-first baseline for comparison, and replacement chains.
3. **Explainer.** "Why not?" re-solves with the teacher forced into the school and reports the cost, or names the
   rule that ruled the move out.
4. **Letters.** Composed from plan facts only, checked by a deterministic Auditor (and back-translation for si/ta)
   before release.
5. **Intake.** Paper form photo or voice note → OCR / speech-to-text → redaction by rules plus a **Gemma** privacy
   guard → Gemini extraction → school-name resolver → a draft request the teacher confirms.
6. **Agents.** 11 ADK agents (an orchestrator plus `sahaya`, `policy_compiler`, `intake`, `planner`, `explainer`,
   `auditor`, `sandbox`, `appeals`, `fairness`, `ask_thula`) on **Vertex AI Agent Engine**, with per-agent tool
   allowlists, role routing, Model Armor screening, Sessions and Memory Bank.

Data: 543 real Nuwara Eliya schools (MoE 2024), and a synthetic district generated from it (seed 2026): 8,963
teachers, 1,267 recruits, 2,763 posts. The circular is NTTP 20/2007 in English, Sinhala and Tamil (37 clauses in
English).

---

## 2. What is deployed now (cloud inventory)

GCP project **`thula-averlem`** (number 721187735680), in the project lead's organization, on a Free Trial billing
account. The owner account is the one in `infra/terraform.tfvars` (gitignored; ask the project lead). Default region
**asia-south1 (Mumbai)**.

| Thing | Name / where | Notes |
|---|---|---|
| Web app | Cloud Run `thula-web` (nginx + API sidecar on 127.0.0.1:8081), https://thula-web-qvx22fw2sq-el.a.run.app | Behind IAP: only `iap_members` get through Google sign-in; then a demo account decides the role |
| API | Cloud Run `thula-api`, https://thula-api-qvx22fw2sq-el.a.run.app | IAM only (no public access). The web's sidecar is the same image |
| Privacy guard | Cloud Run `thula-guard` (Gemma 4 `gemma4:e4b` on Ollama 0.40.21, CPU, 4 vCPU / 16 GiB) | Private. Model baked into the image (6.6 GB); warmed at startup |
| Intake pipeline | Cloud Run `thula-pipeline`, triggered by Eventarc on uploads to the uploads bucket | |
| Agents | Vertex AI Agent Engine `projects/thula-averlem/locations/asia-south1/reasoningEngines/7507526967105683456` | ADK container; Sessions + Memory Bank via `agentengine://` |
| Archive search | Vertex AI Search data store + engine `thula-circular-archive` (global) | The 3 circular PDFs imported with OCR parsing |
| OCR | Document AI Enterprise OCR processor (location `us`) | |
| Database | Firestore (Native), with vector indexes for clauses (`clause_vectors`, `clause_vectors_all`) | Collections include schools, teachers, posts, recruits, clauses, plans, letters, jobs, requests, assistant_sessions, meta, audit_log |
| Analytics | BigQuery dataset `thula` (tables incl. `eval_runs`), authorised views in `thula_views` | Schema generated from code (section 9.2) |
| Buckets | `thula-averlem-circulars`, `thula-averlem-uploads` (30-day deletion), `thula-averlem-tfstate` (Terraform state) | Public access prevention enforced |
| Secrets | Secret Manager: `demo-accounts` (demo sign-in emails and passwords), Maps server key | Read with `gcloud secrets versions access latest --secret=demo-accounts --project thula-averlem` |
| Sign-in | Identity Platform (email, **no self sign-up**), App Check (reCAPTCHA Enterprise; API in `monitor` mode) | |
| Model Armor | Template screening prompts and replies (prompt injection, jailbreak, sensitive data) | |
| Translation | Cloud Translation glossary `thula-terms` (from `data/glossary/terms.csv`), us-central1 | Used by letter back-translation |
| Scheduler | `thula-demo-reset`, cron `30 1 * * *` | Re-seeds the synthetic demo data nightly (`make seed` runs it now) |
| Budget | Alerts at 10/25/50/90% + forecast 100% of USD 300 | Alerts do not stop spending |
| Service accounts | `thula-api`, `thula-agents`, `thula-pipeline`, `thula-guard`, `thula-build`; no user-managed keys | Least privilege, see `docs/security.md` |

**Models** (`var.models` in `infra/variables.tf`):

| Use | Model | Where |
|---|---|---|
| Main (compiler, intake extraction, letters phrasing, agents, Ask Thula) | `gemini-3.8-flash` | Vertex AI, `global` endpoint (it 404s in asia-south1) |
| Fallback when the main one is out of capacity | `gemini-3.5-flash` | `global` |
| Lite tasks | `gemini-3.5-flash-lite` | |
| Embeddings | `gemini-embedding-2` | one text per call (a list is merged into one vector) |
| Text to speech | `gemini-2.5-flash-tts` | |
| Live voice | `gemini-live-2.5-flash-native-audio` (there is no `gemini-3.8-live`) | |
| Privacy guard | Gemma 4 `gemma4:e4b`, thinking **off** | Cloud Run |
| Evaluation judge | `gemini-3.5-flash` (global), named explicitly | the service's default `gemini-2.5-flash` returns 404 |

**Regions that are not asia-south1** (`infra/regions.tf`, and the privacy notice says so): Document AI `us`;
Vertex AI Search `global`; Gemini `global`; Translation glossary `us-central1`; Speech-to-Text Chirp for si-LK
`asia-southeast1`.

**Demo personas** (`var.demo_personas`, created by `scripts/demo-users.sh`): `teacher` (T00042), `principal`
(school S5114), `board`, `ministry`, `admin`. The passwords are only in the `demo-accounts` secret.

**How to open the app as an owner** without going through IAP: `gcloud run services proxy thula-web --region
asia-south1 --project thula-averlem`, then browse http://localhost:8080 (needs the `cloud-run-proxy` gcloud
component).

---

## 3. Repository map

| Path | Contents |
|---|---|
| `api/thula/solver` | Staged LP-first engine (`engine.py`), eligibility, chains, baseline, counterfactuals ("why not"), metrics |
| `api/thula/rules` | Rule JSON Schema, rulebook → solver policy (`rulebook.py`) |
| `api/thula/compiler` | OCR (`ocr.py`: Document AI, Gemini, fixtures; **`join_split_rows`**), clause segmentation (`segment.py`), rule drafting (`compile.py`) |
| `api/thula/retrieval` | Clause index (Firestore vectors), Vertex AI Search archive search |
| `api/thula/intake` | Redaction (`redact.py`: rules + guard client), extraction (`extract.py`), school resolver (`schools.py`), pipeline jobs (`jobs.py`) |
| `api/thula/letters` | Composition (`compose.py`), Auditor (`audit.py`), service (`service.py`: **`compose_audited`**, release), glossary, TTS |
| `api/thula/analytics` | BigQuery export (`export.py`), Ask Thula (`ask.py`), fairness, `views.sql` |
| `api/thula/api` | FastAPI routes; `routes_ask.py` is the assistant gateway (Agent Engine client, session ownership) |
| `api/thula/ai.py` | The one Gemini client: per-attempt timeouts, fallback model + circuit breaker, per-model usage counts, stub mode |
| `api/thula/config.py` | Every setting, from `THULA_*` environment variables |
| `api/tests` | API test suite (481 pass, 12 skipped) |
| `agents/thula_agents` | ADK agents: `agent.py` (graph, EntryRouter, FallbackGemini, busy notice), `prompts.py`, `tools.py` (allowlists), `guards.py` (role guard, Model Armor, Memory Bank callbacks), `settings.py`; `agents/tests` (39 pass) |
| `guard/` | Gemma privacy guard service (`app.py`), Dockerfile, `entrypoint.sh` (warm-up), `README.md` (measured latency), `train/` (guard data sets, see 8.3) |
| `pipeline/` | Eventarc-triggered intake worker |
| `web/` | Next.js PWA: views `teacher`, `principal`, `board`, `ministry`, `public`, `circular`, `privacy`; si/ta/en strings; nginx template |
| `infra/` | Main Terraform stack (`*.tf`), `bq_schemas/` + `bq_views/` (generated), `README.md` (runbook) |
| `infra/bootstrap/` | Project, billing link, state bucket, org-policy bits (local state) |
| `scripts/` | `live_smoke.py`, `access-check.sh`, `gen_bq_schema.py`, `make_samples.py`, `agents-archive.sh`, `demo-users.sh`, `glossary.sh`, `search-import.sh`, `src-hash.sh`, `cloudbuild-image.yaml`, `gcloudignore` |
| `eval/` | Evaluations (`assistant_grounding`, `compiler`, `guard`, `intake`, `letters`, `plan`, `retrieval`), `run_all.py`, `results/`, `README.md` (**results table**) |
| `data/` | `raw/moe2024` (MoE tables), `raw/circulars` (PDFs), `circulars` (transcriptions/fixtures), `rulebooks` (gold NTTP 2007 rules, SLAS demo), `synthetic` (generated district), `samples` (photo form + Sinhala voice note), `eval` (question sets), `glossary`, `ASSUMPTIONS.md` |
| `docs/` | `api.md` (API contract), `security.md` (security layers, IAM, evidence), `demo-security-scene.md`, `scale-demo.md` (Administrative Service demo) |
| `Makefile` | `venv`, `test`, `local`, `local-web`, `validate`, `bootstrap`, `plan`, `deploy`, `destroy`, `seed` |

---

## 4. Timeline: what was done in each stage

Stage numbers below are the ones used in conversation with the project lead. Commit hashes are on `main`.

### Before the cloud (8 Dec evening to 9 Dec early morning): the product itself

- Rule JSON Schema, the NTTP 20/2007 gold rulebook, staged engine with chains, baseline, why-not (`34349b8`).
- Synthetic Nuwara Eliya generator, exact counterfactuals (`f77ff5d`).
- Contracts: settings, Store (memory/Firestore), AI client with stub mode, API skeleton, `docs/api.md` (`76ea2bc`).
- Letters + Auditor (`30bf475`); Policy Compiler + retrieval (`1427452`); intake pipeline + Gemma guard
  (`81262ca`); ADK agents + Ask Thula + fairness (`8a552be`); plans, policy lab, rulebook approval (`dc34c26`).
- Terraform for everything (`2b1a6bc`, `8c6a784`), web PWA (`c6a3563`), README (`fc008e8`).
- **Solver made exact and fast:** CP-SAT stages hit time limits at full district size (138 s, not proven optimal).
  Switched to LP-first stages: 3.8 s, 30/30 groups integral and equal to CP-SAT's proven optima (`17adec8`).
  Deterministic across processes (`6de7787`).
- Data: MoE 2024 tables, OSM locations (72 of 543 schools matched; the rest at division centroids, labelled),
  calibration, assumptions (`bf7d0af`); plan evaluation over 5 seeds (`1d16edb`, `dd3a655`).

### Stage 1: bootstrap (9 Dec morning)

- `infra/bootstrap` created project `thula-averlem`, linked billing and created the state bucket. Billing link
  first failed ("Precondition check failed": the billing account already had 5 projects); the project lead unlinked
  an idle project.
- Org constraints found and handled: `iam.allowedPolicyMemberDomains` (only the org's own domain can be in IAM; this
  blocks `allUsers` and outside Gmail accounts), `disableServiceAccountKeyCreation` (we use no SA keys),
  `automaticIamGrantsForDefaultServiceAccounts` (default SAs are granted explicitly), uniform bucket access.
- Budget alerts 10/25/50/90% + forecast.

### Stage 2: core stack (9 Dec morning)

- About 128 resources: APIs, IAM, Firestore, buckets, BigQuery, Document AI, Model Armor, the API on Cloud Run.
- Seeded through the Cloud Scheduler job: schools 543, teachers 8,963, posts 2,763, recruits 1,267, clauses 37;
  live vector search returned the right clauses.
- Fixes: per-text embeddings, a race in the shared genai client (now one client under a lock), relative source paths
  in Terraform (`80d4b9a`, `8bca7bf`, `f86f418`).
- **Decision, "dont keep anything public":** `var.public_access` (default false) gates every `allUsers` grant and the
  anonymous uptime check.

### Stage 3: web app, sign-in, images (9 Dec, around midday)

- `thula-web` = nginx + the API as a sidecar (one origin), behind **IAP** (`169f077`). `var.iap_members` holds who
  may pass. Firebase Hosting is used only when `public_access = true`.
- The browser sends the Firebase user token in `X-Firebase-Auth`, because `Authorization` belongs to IAP or Cloud Run
  IAM in front (`ff276ba`).
- Firebase had to be added once in the console (Firebase terms acceptance), then imported into Terraform.
- Built in parallel by sub-agents, then verified: the Administrative Service scale demo (`99a912c`), App Check
  verification + per-caller rate limits + a 5-minute voice cap (`2d9ba6d`), privacy notice page + principal
  staffing confirmation (`107f24c`), assistant grounding evaluation harness (`b084176`).
- Verified by the project lead in a browser through IAP.
- **Decision:** judges get no accounts; external IAP members were tried and dropped (`allow_external_members = false`).

### Stage 7 (done during stages 3–4): security evidence and honest wording

- `docs/security.md` (layers, who can reach what, service account roles, known limits), `scripts/access-check.sh`
  (live checks: anonymous access denied, no `allUsers`, IAP on, buckets locked, no SA keys, no self sign-up),
  LICENSE (Apache-2.0, "Team Averlem"), `docs/demo-security-scene.md`, wording fixes (`220c1b8`).
- The first live smoke test found two access holes, both fixed: `/compiler/jobs` let intake jobs be read by id; the
  why-not endpoint was not scoped to the caller (`a5497b0`, `d18d79c`).

### Stage 4: AI services live (9 Dec afternoon to evening)

- Guard, pipeline, Eventarc, Vertex AI Search (+ import of the circulars), Document AI, Translation glossary deployed.
- **Glossary** was set by Terraform but never read; now back-translation uses it (`e38dd58`).
- **Sinhala and Tamil circulars** run through Document AI; the Gemini rule schema had to be flattened (Vertex
  rejected a 15-way `anyOf`; live compilation had never worked before) (`d79b920`).
- Synthetic intake samples: a photographed paper form (en) and a Sinhala voice note (Gemini TTS) for teacher T00042,
  expected reason `medical`, schools S5539 then S5009 (`dd3c4e4`).
- Vertex AI Search recreated under the new id `thula-circular-archive` (a deleted data store's id stays held for
  hours) to get OCR parsing of the scanned PDFs (`24f9907`).
- **BigQuery** schema in Terraform was an old design: now generated from the API's `TABLES`/`views.sql` and eval's
  `EVAL_RUNS` by `scripts/gen_bq_schema.py`, with a drift test; the API does no DDL in the cloud (`b90fa02`).
- Firestore vector index without the language prefilter (`clause_vectors_all`), so `/search/clauses` works for
  any language.
- Letters back-translation compares ignoring punctuation ("M.V." vs "MV").
- **School resolver:** P.S. and romanised Sinhala type words expanded, commas no longer block expansion, half the
  fuzzy score from the distinctive part of the name. On all 543 schools, spoken names resolve 543/543; never
  confidently wrong (`ab76f54`).
- **The Gemma guard had never worked live:** with thinking on, Gemma wrote ~600 hidden tokens, 90–110 s per request
  on CPU, so every call hit the 60 s timeout and silently fell back to rules. Fix: thinking off (13–15 s), warm-up at
  startup, and the job now records honestly whether Gemma or the rule fallback answered (`2ae77bd`, `bb08d7a`,
  `49416b7`).
- Guard image hash covers exactly the files its Dockerfile copies, so unrelated intake changes don't trigger a
  20-minute Gemma rebuild (`b1bd011`).
- Ask Thula: the plan export to BigQuery runs its ten jobs in parallel and is skipped when the same rows are already
  there; the first call was 71 s (`923868b`).
- Held-out guard evaluation set (section 8.3) (`7cd0fbb`).

### Stage 5: agents on Agent Engine (9 Dec evening)

- **EntryRouter** (`agents/thula_agents/agent.py`): the API writes `entry_agent` into the session state; the router
  runs that specialist directly. The LLM orchestrator only routes open chat. Specialists cannot hand back to the
  parent or to each other (`2307eb8`).
- The API image contains no ADK: in the cloud, assistants run only on Agent Engine (in-process assistants are for
  local development). Session ownership is stored in `assistant_sessions` (uid + role + ids + agent); another user's
  session id gets a fresh session.
- Agent Engine container: `--gemini_enterprise_app_name=thula_agents`, Sessions and Memory Bank addressed with the
  full `agentengine://projects/...` URI; agents SA has `aiplatform.sessionUser` and `memoryUser` (`92e9aa4`).
- Gemini thinking LOW and a 25 s per-attempt timeout with 3 attempts (measured: median ~4.7 s but a heavy tail)
  (`955f358`).
- **Outage handling:** when Gemini fails every retry (429/5xx/timeout), the router ends the turn with a busy notice in
  the user's language (`MODEL_UNAVAILABLE`), and the API answers 503 + `Retry-After: 30`; an empty reply is 502.
  Before, the user got HTTP 200 with an empty answer. A 400 is still treated as a bug. There is a contract test
  through ADK's real server (`bcebf8e`).
- **Memory Bank:** the memory id is a hash of the case facts, so repeating the same facts is refused as a duplicate.
  Before, 10 copies were stored. A memory error never fails the answer. Only case facts are stored, never reasons or
  medical details (`8bdd289`).
- **Fallback model:** one evening, `gemini-3.8-flash` was congested on its own (median 67 s while `gemini-3.5-flash`
  answered in 1.9 s, same minute). Now, in the agents, the primary gets one 20 s attempt, then the fallback answers.
  In the API and pipeline, there is a 40 s per-attempt timeout (rule compilation 150 s). In both, a 2-minute circuit
  breaker then sends every call to the fallback. An explicit model never falls back, and a 400 never switches
  (`df36a5b`, `d92cf0f`, `5922814`). Live, the fallback fired 4 times in one smoke run, with no failures.
- `docs/security.md`: why ADK's "no authentication" startup warning inside Agent Engine is not an exposure (the only
  way in is Agent Engine's API, which checks IAM) (`de0070a`).
- **Verified:** full live smoke test with uploads 65/65; `access-check.sh` all PASS. Pushed to GitHub.

### Stage 6: live evaluations (9 Dec night to 10 Dec 00:20)

Every evaluation was run once against the deployment, problems found were fixed, and the affected ones re-run.
Results are in section 8 and `eval/README.md`; all are in BigQuery `thula.eval_runs`.

Problems found and fixed during stage 6:

- **Document AI read the circular's margin column separately.** Clause numbers (iii, iv, v…, 5., 6., 7.) sat in a left
  margin and came back as their own block before the paragraphs. The segmenter then merged 3.4 (iv)–(vii) and lost
  clauses 5–7; the years column in 3.2 was split from the school categories. Fix: `join_split_rows` in `ocr.py`
  rebuilds rows (lines on the same row where one side is a short fragment; a bare clause number only ever labels the
  line to its right). English segmentation now matches the reference exactly; Sinhala and Tamil improved (8.4). A
  roman item may start with a digit, as Tamil 3.4 (i) does ("(i) 55 வயதை…") (`00e0bb4`). Retrieval went from 0.68
  to 1.00.
- **Evaluations could misreport the model.** With the fallback, "gemini-3.8-flash" in the config does not mean every
  answer came from it (one guard run: 35 answers from 3.8, 45 from 3.5). `thula.ai` now counts answers per model.
  The evaluations write `models_used`, and guard runs record who answered each row: Gemma, or the guard's rule
  fallback (`ae3809f`).
- **Letters:** with Gemini phrasing, 7 of 24 letters failed the audit, which meant 7 teachers would get no letter.
  Now Gemini's phrasing is kept only if it passes the audit; otherwise the template letter is used and the rejected
  phrasing is recorded. Two auditor false positives fixed: a sentence-final full stop was taken as part of a name
  ("AI.") or a rule id (`1cb579c`).
- **Grounding evaluation:** the judge's default model (`gemini-2.5-flash`) returned 404, so nothing was scored. The
  judge is now named explicitly (Gemini 3.5 Flash, global). `--rescore` re-judges saved answers without new assistant
  calls. The judge now sees everything the assistant's tools returned, and nothing else: cited clauses with their
  sub-clauses, search snippets with their title and page, the teacher's own case, and the question. A judge that
  gives no verdict is retried once and then counted as *not scored*, not as 0. A timeout is that question's error,
  503 is retried, and "I do not know" counts as abstaining (`f44b65c`, `379b78a`, `3ffac49`).
- **Sahaya instructions tightened:** every sentence of a policy answer must be supported by the text `archive_search`
  returned; name the clause as printed and the page; add no background or advice the text doesn't state. The
  "Transfer Board decides" reminder is used only when the teacher asks about an outcome. Grounding went from 0.48 to
  0.78 (`3ffac49`).
- **Guard missed health details** (medical recall 0.05: Gemma called the request medical but listed only names and
  NIC numbers). Fix: health details get their own schema field, filled first; the prompt's examples are deliberately
  not words from the held-out set. Medical recall is now 0.98 (`281e8d5`).
- **Compiler score:** 25 of the 27 "extra" rules were `procedural` records (clauses with no constraint), which the
  gold set mostly doesn't label. A second score over enforceable rules was added; the overall score is unchanged
  (`c48c548`).
- `run_all.py` now collects the guard and intake results too (`eb9f3d2`). README Known limits name the two missed
  targets and the measured response times (`cd1aaaf`).
- **Post-deploy smoke test: 64/65.** The Sinhala voice note's first school was offered to the teacher for
  confirmation instead of being auto-resolved: speech-to-text wrote "Vidyasekara Vidyalaya" without "primary", which
  put VIDYAKARA M.V. 1.2 points behind VIDYASEKHARA P.S. The check was aligned to the product's contract: a school is
  either resolved or offered first for confirmation; a confidently wrong school still fails (`4dee7b2`). Rerun:
  18/18, both schools resolved.

Everything up to `4dee7b2` is pushed to `main`.

---

## 5. Getting set up

### 5.1 Local (no cloud needed)

```bash
make venv                     # .venv with Python 3.12, the API package and test deps
make test                     # API suite, stub AI: expect 481 passed, 12 skipped
cd agents && THULA_PROJECT=p1 GOOGLE_CLOUD_PROJECT=p1 ../.venv/bin/python -m pytest -q tests && cd ..   # 39 passed
cd web && npm ci && npm run typecheck && npm run lint && npm test && cd ..
make validate                 # terraform fmt + validate, offline
make local                    # API on :8080 in Docker, in-memory store, stubbed AI
make local-web                # API + web
```

In stub mode, nothing calls a model. The assistant answers from the clause index and says so; letters use templates.

### 5.2 Cloud access (read this before asking for access)

The project sits in an organization that allows **only its own domain** in IAM (`iam.allowedPolicyMemberDomains`).
A personal Gmail account cannot be granted a role on this project. Options, for the project lead to decide:

1. **Recommended:** accounts for you in the organization's own domain, granted project roles **through Terraform**.
   There is no Terraform variable for human team members yet. Adding one (for example `team_members` mapping to
   `roles/editor`, or narrower roles, in `iam.tf`) is a small change. Do it in Terraform, not the console.
2. The organization exception (`allow_external_members = true` in `infra/bootstrap/terraform.tfvars`, applied with
   `make bootstrap`, needs Org Policy Administrator). It was deliberately turned off; don't turn it on casually.

Once you have access:

```bash
gcloud auth login
gcloud auth application-default login            # Terraform and the client libraries use this
gcloud config set project thula-averlem
# without ADC, Terraform also works with: export GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token)  (1 h)
```

`infra/terraform.tfvars` and `infra/bootstrap/terraform.tfvars` are **gitignored** (they hold the billing account
and the owner's email). Get them from the project lead privately; never commit them. Current main-stack values:
`components = { web, guard, pipeline, agents, firebase, search all true }`, `public_access = false`,
`iap_members = [owner only]`, `budget_usd = 300`.

---

## 6. How to work on it

### 6.1 Branches and commits

- Branch from `main`, open a pull request, and merge after review and tests. Don't push to `main` directly without
  agreeing with the team.
- Commit messages say what changed, why, and what was measured. Look at `git log` for the style: problem, cause,
  fix, evidence.
- **No co-author trailers.** Tests for every behaviour change, in `api/tests` or `agents/tests`.

### 6.2 Tests (run before every commit)

`make test`, the agents tests, the web checks and `make validate` (5.1). If you change a BigQuery table or view,
run `python3 scripts/gen_bq_schema.py` and commit the generated `infra/bq_schemas` / `infra/bq_views`; the drift
test (`api/tests/test_bq_schema_sync.py`) fails otherwise.

### 6.3 Deploying (Terraform only)

```bash
make plan        # read the plan: what is replaced, what is updated
make deploy      # terraform apply with infra/terraform.tfvars
```

What you must know:

- **Images are built from your working tree.** `infra/builds.tf` hashes each image's source paths
  (`scripts/src-hash.sh`); a changed hash rebuilds that image with Cloud Build *from your local files*, uncommitted
  edits included. The Agent Engine source is archived from local `agents/` (`scripts/agents-archive.sh`). Therefore:
  deploy only from a clean, up-to-date `main`, and only one person at a time.
- **Which change rebuilds what:** `api` image: `api/thula`, `api/pyproject.toml`, the Dockerfile, `data/rulebooks`,
  `data/raw/moe2024`, `data/raw/circulars`, `data/circulars`, `data/glossary`, `data/derived`. `web`: `web/`.
  `pipeline`: `pipeline/` plus `api/thula/{__init__,config,store,ai}.py` and `api/thula/intake`. `guard`:
  `guard/{Dockerfile,requirements.txt,app.py,entrypoint.sh}` plus `api/thula/__init__.py`,
  `api/thula/config.py` and `api/thula/intake/{__init__,redact}.py`. Agent Engine: `agents/`.
- **Cloud Build in asia-south1 runs one build at a time.** The guard image (Gemma weights) takes 11–20 minutes and
  blocks the others. A deploy that touches `api/thula/config.py` rebuilds the guard too.
- An Agent Engine update takes about 2.5 minutes; Cloud Run updates about 30 s.
- Uploads from Cloud Build exclude tfvars and `.env` files (`scripts/gcloudignore`, since `9b8710d`).
  **Before that commit, earlier build uploads included `terraform.tfvars`** (private bucket
  `thula-averlem_asia-south1_cloudbuild`). Whether to delete those old archives is the project lead's call.
- **If an apply is interrupted** (the network dropped once): see "If an apply is interrupted" in `infra/README.md`.
  `errored.tfstate`, `terraform force-unlock` with the lock object's *generation*, and `terraform state push`.
- A deleted Vertex AI Search data store's id stays held for hours; to recreate sooner, use a new id.
- After deploying: `make seed` if data must be reset; then verify (6.4).

### 6.4 Verifying the live system

```bash
python3 scripts/live_smoke.py --project thula-averlem            # ~65 checks, every role, ~10 min
python3 scripts/live_smoke.py --project thula-averlem --uploads  # + photo form and Sinhala voice note through the pipeline
python3 scripts/live_smoke.py --project thula-averlem --only teacher,principal   # a subset
bash scripts/access-check.sh thula-averlem                       # security checks, all must PASS
```

The smoke test changes demo state: it solves and approves a "live-smoke" plan, releases the demo teacher's letters,
and so on. The nightly reset clears it, and so does `make seed`. Some calls are slow (6.5); a check fails at 120 s.

### 6.5 Measured response times (so you're not surprised)

| What | Measured on the deployment (9 Dec) |
|---|---|
| Assistant turn on Agent Engine | 10–26 s |
| Ministry policy sandbox query | up to 119 s in a smoke run (close to the smoke test's 120 s limit) |
| Text intake (`/intake/text`) | up to 103 s in a smoke run while Gemini 3.8 Flash was congested |
| Privacy guard (Gemma, CPU) | median 23 s, max 38 s per text (80-row eval); the first request after idle is much slower (model load) |
| Photo / voice upload to draft | 50–130 s end to end; 27 s inside the pipeline in the last run |
| Full district plan solve | ~3–4 s |

Gemini 3.8 Flash is at times congested; the fallback handles it, and the evaluations record which model answered.

---

## 7. Running the live evaluations

### 7.1 What exists

| Eval | Script | Live mode needs |
|---|---|---|
| Plan quality | `eval/plan/run.py --seeds 5 --full` | nothing (OR-Tools, synthetic data, $0) |
| Clause retrieval | `eval/retrieval/run.py` | Gemini Embedding + Document AI (OCR of the circular) |
| Request understanding | `eval/intake/run.py --n 60` | Gemini |
| Policy Compiler (en) | `eval/compiler/run.py --engine documentai` | Document AI + Gemini, `THULA_MODE=cloud` |
| Letters | `eval/letters/run.py --rephrase` | Gemini + Cloud Translation |
| Privacy guard | `eval/guard/run.py --mode rules|guard|gemini [--data …heldout_guard_v1.jsonl]` | `guard`: the Cloud Run guard; `gemini`: Gemini |
| Assistant grounding | `eval/assistant_grounding/run.py --api-url <API> --header … [--rescore]` | the deployed API + Agent Engine + the Vertex AI evaluation service |
| Collect + BigQuery | `eval/run_all.py --collect-only --bigquery` | BigQuery |

`pip install -r eval/requirements.txt` into `.venv` for the grounding evaluation.

### 7.2 Environment for live runs

The live runs need the same settings the API runs with. Copy them from the deployed service (they are names and
ids, not secrets):

```bash
eval "$(gcloud run services describe thula-api --region asia-south1 --project thula-averlem --format=json | python3 -c '
import json, shlex, sys
for e in json.load(sys.stdin)["spec"]["template"]["spec"]["containers"][0].get("env", []):
    if "value" in e:
        print("export %s=%s" % (e["name"], shlex.quote(e["value"])))')"
export GOOGLE_CLOUD_PROJECT=thula-averlem THULA_PROJECT=thula-averlem THULA_AI_MODE=live PYTHONPATH=api

THULA_MODE=local .venv/bin/python eval/intake/run.py --n 60
THULA_MODE=local .venv/bin/python eval/retrieval/run.py
THULA_MODE=cloud .venv/bin/python eval/compiler/run.py --engine documentai
THULA_MODE=local .venv/bin/python eval/letters/run.py --rephrase
THULA_MODE=local .venv/bin/python eval/guard/run.py --mode gemini --data guard/train/data/heldout_guard_v1.jsonl
```

With `gcloud auth application-default login` done, the client libraries authenticate themselves. (Without ADC,
the project lead's session used a small wrapper that hands `gcloud auth print-access-token` to `google.auth.default`;
ADC is simpler.)

**Gemma guard (cloud):** the eval calls `<guard-url>/redact`, and the guard is private. Give it a local, authenticated
address:

```bash
gcloud components install cloud-run-proxy      # once
gcloud run services proxy thula-guard --region asia-south1 --project thula-averlem --port 8081
THULA_MODE=local .venv/bin/python eval/guard/run.py --mode guard --guard-url http://localhost:8081 \
    --data guard/train/data/heldout_guard_v1.jsonl
```

Note: Cloud Run reserves `/healthz` on `run.app` URLs (Google's front end answers 404), so test with `/redact`.
The first request after idle is slow (the model loads); the eval's guard calls allow 300 s.

**Assistant grounding:** needs the API URL, your identity token for Cloud Run IAM and a demo teacher's Firebase
token. `scripts/live_smoke.py` already has the code (`cloud_personas`):

```bash
eval "$(python3 - <<'PY'
import sys, types, shlex
sys.path.insert(0, "scripts"); import live_smoke as ls
api, p = ls.cloud_personas(types.SimpleNamespace(project="thula-averlem", api_url=None, api_key=None, web_url=None), ["teacher"])
h = p["teacher"]["headers"]
print(f"API={shlex.quote(api)}; H1={shlex.quote('Authorization: '+h['Authorization'])}; H2={shlex.quote('X-Firebase-Auth: '+h['X-Firebase-Auth'])}")
PY
)"
.venv/bin/python eval/assistant_grounding/run.py --api-url "$API" --header "$H1" --header "$H2"
.venv/bin/python eval/assistant_grounding/run.py --rescore      # judge again only (no assistant calls)
```

Then `THULA_MODE=cloud .venv/bin/python eval/run_all.py --collect-only --bigquery` writes `eval/results/summary.json`
and one row per component into `thula.eval_runs`.

### 7.3 Rules for evaluation work

- Never put test-set content into prompts (the guard prompt's examples were checked against the held-out set).
- Never change a gold set to fit a result. If a scorer is wrong, fix the scorer, test it, and say so.
- If you add a metric, keep the old one alongside it (as with the compiler's enforceable-rules score).
- Write `models_used` / `answered_by` in every result that calls a model.
- A stub run never overwrites a live result you intend to quote (stub files are labelled; check `mode`).

### 7.4 Rough cost of one run (keep these to a minimum)

Each of these is cents up to about half a dollar. Intake (60 Gemini calls); retrieval (embeddings + a few OCR pages);
compiler (a few long Gemini calls + 6 OCR pages); letters (24 Gemini calls + translations, within Translation's free
tier); Gemini guard baseline (80 calls); Gemma guard (about 30 minutes of a 4 vCPU / 16 GiB Cloud Run instance);
grounding (34 assistant turns on Agent Engine + about 28 judge calls). A guard image rebuild is 11–20 minutes of Cloud
Build. Tonight's whole stage 6, with reruns, was estimated at a few dollars; check the billing page for the real
figure.

---

## 8. Results (live, 9 Dec 2026)

Full table with notes: `eval/README.md` → "Results (live, 9 Dec 2026)". Raw files: `eval/results/*.json`,
`eval/guard/results/`, `eval/intake/results/`. BigQuery: `thula.eval_runs` (run `run-20261209183013`, 11 components).

| Eval | Measured | Target (spec §8) | Status |
|---|---|---|---|
| Clause retrieval | hit@5 **1.00**, MRR 0.977 (22 English questions) | ≥ 0.90 in top 5 | met |
| Request understanding | field F1 **0.986** (60 synthetic; all answered by 3.8 Flash) | ≥ 0.90 | met |
| Policy Compiler (en) | enforceable rules P **0.80** / R **0.67**; all records P 0.28 / R 0.71; quotes verified 100% | (none set) | report as is |
| Letters | **24/24** delivered letters pass the Auditor; Gemini phrasing kept 20, rejected 4 ("assured") | 100% before release | met |
| Auditor recall | **180/180** injected faults caught | 100% | met |
| Privacy guard, Gemma | redaction recall **0.86**, reason accuracy 0.91; NIC/phone/email 1.00, medical 0.98, address 0.85, **names 0.74**; all 80 rows answered by Gemma; median 23 s | PII recall ≥ 0.98, category ≥ 0.90 | **missed** |
| Privacy guard, rules only | 0.28 | | the fallback |
| Privacy guard, Gemini zero-shot | 1.00 (guard's earlier prompt; 60 answers by 3.8, 20 by 3.5) | | comparison only |
| Assistant grounding | **0.78** (23 scored; 5 got no judge verdict after a retry) | ≥ 0.90 | **missed** |
| Plan (5 seeds, synthetic) | critical fill 0.979 vs baseline 0.951; critical vacancies 60.4 vs 141.6; granted 1,196 vs 797; top-3 rate 0.546 vs 0.379; released 10+ years 368 vs 317; all stages optimal 5/5 | | see misses |

### 8.1 Misses and weak spots (they stay in the docs)

- **Grounding 0.78 < 0.90.** The judge's unsupported sentences are mostly framing and advice the circular does not
  state. Answers often give a page rather than a clause number (`cites_gold_clause_rate` 0.25).
- **Guard 0.86 < 0.98, names 0.74.** A name the guard misses stays in the text that extraction sends to Gemini.
  Earlier run (in git history): 0.69 overall, medical 0.05.
- **Plan commute:** Thula's movers travel further, mean 3.04 km against 2.64 km for the baseline (straight-line
  distances; road distances were never loaded).
- **Sinhala–Tamil medium fill gap:** 0.023 against 0.022 for the baseline.
- **Sinhala/Tamil compilation** (`eval/results/compiler_si_ta_live.json`) was measured *before* the Document AI column
  fix. Tamil OCR is the weakest (table cell order wrong).
- **40 Sinhala/Tamil retrieval questions** await native review and were not scored.
- **Sinhala and Tamil interface strings and glossary terms are machine-drafted** (`needs_native_review`).

### 8.2 How the guard is evaluated

Two sets in `guard/train/data`. `synthetic_guard_v1.jsonl` (200 rows) is templated from the same lexicons as the
rule layer, so the rules score 1.0 on it: **circular, don't quote it for the rules**. `heldout_guard_v1.jsonl` (80
rows, en/si/ta/code-mixed) uses names, conditions and addresses the rule layer does not cover, and is the honest set.
Metrics: recall per label (gold span ≥ 50% covered by a prediction of the same label), precision, "redaction recall
any label" (the privacy number), reason accuracy.

### 8.3 How grounding is evaluated

34 questions (`data/eval/assistant_grounding_questions.json`: 28 answerable from circular 20/2007, 6 not; status
`draft_team_review`, so **a team member must read them before the number is quoted**). Each goes through the deployed
`POST /assistant/sahaya/query` as the demo teacher. The Vertex AI evaluation service's prebuilt `GROUNDING` metric
(binary per answer) judges it, with Gemini 3.5 Flash as the judge, against the context described in section 4
(Stage 6). Local checks: citations present, gold clause cited, citations valid, abstention on unanswerable questions.

### 8.4 Clause segmentation after the OCR fix (against the English reference, 37 clauses)

| Language | Without fix | With fix |
|---|---|---|
| English | 6 missing | exact |
| Sinhala | 8 missing, 6 wrong | 2 missing, 2 wrong |
| Tamil | 9 missing, 2 wrong | 6 missing, 4 wrong |

---

## 9. Decisions and why

### 9.1 Project lead's decisions

| Decision | Detail |
|---|---|
| Everything in Terraform, recreatable | Two applies; works without an organization; no manual console steps except the optional IAP external-users step |
| Nothing public | `public_access = false`; web behind IAP; API IAM-only; buckets locked |
| Judges get no accounts | The demo video shows sign-in and IAM instead (`docs/demo-security-scene.md`, `access-check.sh`) |
| No user research claims | The team did no surveys or interviews; spec §9 research brackets are removed or reworded, never invented. Evidence = automated tests + live evaluations |
| Administrative Service scale demo | A small synthetic version (`docs/scale-demo.md`, `data/rulebooks/slas-demo.json`): 6 hand-written illustrative rules, 59 synthetic officers, same schema and solver |
| Sinhala/Tamil circulars | Run through Document AI for real (not hand-typed) |
| AI Studio / Antigravity README section | Only after the project lead confirms real use (a prompt prototyped in AI Studio, one real change via Antigravity, with evidence). Not written yet |
| Cloud only, mind credits | No local models; keep credit for Stage 8 |
| No co-author lines; push only when agreed | |

### 9.2 Technical decisions

| Decision | Why |
|---|---|
| LP-first staged solver (GLOP + optimal-face restriction, CP-SAT fallback) | CP-SAT stages did not prove optimality at district size (138 s); LP stages are exact here (network structure stays integral) and take ~3.8 s. Pitfall: in `pywraplp`, read values/reduced costs/duals **before** changing any bound or constraint, or they are invalidated. Iterate people in sorted order (set order changed ties across processes) |
| Deterministic EntryRouter | The page's assistant runs directly; LLM routing only for open chat. Fewer model calls, no wrong hand-offs |
| API has no ADK; cloud assistants only on Agent Engine | Smaller API image; one agent graph; sessions owned by uid+role |
| `X-Firebase-Auth` header for the user token | `Authorization` is taken by IAP / Cloud Run IAM |
| Web = nginx + API sidecar | One origin behind IAP, no CORS |
| BigQuery schema generated from code | Terraform owns DDL, the API only loads rows; drift test keeps them in sync |
| Gemma thinking off, warm-up at start | Thinking on = 90–110 s per request, always timed out |
| Guard health details in their own field | Small model with one mixed list skipped them |
| Fallback model + circuit breaker | Model congestion is not fixed by retrying the same model |
| Busy notice / 503 instead of empty answers | Users and the API must see an outage as an outage |
| Memory Bank: case facts only, id = hash | No sensitive details in memory; no duplicates |
| Letters: Gemini phrasing only if it passes the audit | A teacher always gets a faithful letter |
| Evaluations record the answering model | The fallback makes the config insufficient as evidence |
| Resolver never confidently wrong | When two schools are close, it asks the teacher |

---

## 10. Open items and things to review (prioritised)

### 10.1 Please review first (correctness of claims)

1. **README and eval/README still say "OR-Tools CP-SAT"** for the planner (`README.md` "How it works" item 2 and the
   repository table; `eval/README.md` plan section). The engine is LP-first (GLOP) with CP-SAT as fallback. Fix the
   wording.
2. **Privacy claim scope.** The guard runs on intake (text, photo, voice, uploads). Messages typed to Sahaya in chat go
   to Gemini through Model Armor, **not** through the Gemma guard. Check that the README, the privacy page
   (`web/app/privacy`), `docs/security.md` and the submission never imply the guard covers chat.
3. **Grounding question set** is marked `draft_team_review`. A team member must read the 34 questions and their gold
   clauses before 0.78 is quoted.
4. **Every claim in README / docs / web strings** against what is deployed and measured (honesty rule). The earlier
   spec audit asked to remove: AI Studio, File Search, vacancy forecast, survey/interview numbers. A grep found none
   left in README/docs; check the web strings (`web/lib/i18n`) and the spec-derived text too.
5. **Distances are straight-line** everywhere. Make sure no text says road distance.

### 10.2 Possible improvements (only if time and credit allow; measure before and after)

- Guard name recall (0.74): one prompt/schema iteration costs a guard rebuild (11–20 min) + a 30-minute cloud eval.
- Grounding: answers citing a clause number instead of only a page would raise both grounding and
  `cites_gold_clause_rate`. Prompt change → Agent Engine redeploy (~2.5 min) → grounding rerun (~11–16 min).
- Re-measure Sinhala/Tamil compilation after the OCR fix (needs a small script; `eval/compiler/run.py` is English
  only).
- The resolver could use the type word in the original Sinhala/Tamil text ("ප්‍රාථමික" = primary) to separate close
  candidates (the VIDYASEKHARA P.S. vs VIDYAKARA M.V. case).

### 10.3 Housekeeping (project lead decides)

- Delete the old Cloud Build source archives that contained `terraform.tfvars` (private bucket).
- How teammates get cloud access (5.2).
- Check actual spend on the billing page.

---

## 11. Stage 8 (remaining): submission

1. **Spec audit**: every requirement in `THULA_GDG.pdf` against what is built and measured; README "What works today"
   literally true.
2. **`docs/submission.md`**: the form answers (12 fields). Tick only Google products the demo really uses. Include
   measured results and the two missed targets.
3. **`docs/architecture.png`**: drawn from the Terraform so it matches what is deployed.
4. **Demo script** (video ≤ 3:00): use the steady live paths: uploads (photo + Sinhala voice), the Agent Engine
   assistant, a letter and its audit, the plan with why-not, the security scene (IAP, role denials, audit log). Avoid
   the slow policy sandbox live. The project lead records the video.
5. **README AI Studio / Antigravity section**: only with confirmed real use.
6. **Final verification** (project lead with Claude): tests, deploy, smoke test, access check, then push and submit.

Google products actually used by the deployment (verify before ticking): Gemini on Vertex AI (3.8 Flash, 3.5 Flash
fallback, Embedding, TTS, Live), Gemma 4 (on Cloud Run), Vertex AI Agent Engine (Sessions, Memory Bank), Agent
Development Kit, Vertex AI Search, Vertex AI evaluation service (grounding), Model Armor, Document AI, Speech-to-Text
(Chirp), Cloud Translation (glossary), Cloud Run, Eventarc, Cloud Build, Artifact Registry, Firestore, BigQuery,
Cloud Storage, Secret Manager, Cloud Scheduler, Identity-Aware Proxy, Firebase (Identity Platform, App Check,
Hosting only in public mode), reCAPTCHA Enterprise, Maps (JS + Routes key provisioned; check which is really used),
Cloud Monitoring, Terraform (Google provider).

---

## 12. Gotchas (all hit during the build)

- `gemini-3.8-flash` 404s in asia-south1: Gemini calls go to the `global` endpoint.
- `gemini-embedding-2` merges a list of texts into one vector: embed one text per call.
- Gemini rule schema: Vertex rejected a 15-way `anyOf`; the schema is flattened.
- Vertex AI evaluation service: default judge `gemini-2.5-flash` returns 404; name the judge as a full resource name
  (`projects/<p>/locations/global/publishers/google/models/gemini-3.5-flash`).
- Vertex AI Search: a deleted data store id is held for hours; `use_native_text` default dropped by the provider.
- Agent Engine: needs `--gemini_enterprise_app_name` and the full `agentengine://` URI; `aiplatform.user` no longer
  carries session/memory permissions (`sessionUser`, `memoryUser` granted explicitly).
- Gemma 4 with thinking on: 90–110 s per request on CPU.
- Document AI reads margin columns as separate blocks (fixed by `join_split_rows`).
- Cloud Run reserves `/healthz` on `run.app` URLs.
- Cloud Build asia-south1: one build at a time.
- GCS Terraform backend: the lock id is the lock object's generation.
- The organization only allows its own domain in IAM.
- Firebase must be added once in the console by an account that accepted Firebase's terms, then imported.
- macOS `tar` adds extended attributes: the agents archive uses `--no-xattrs`.
- zsh: `"$VAR:query"` is a history modifier; quote carefully or use Python for URLs with colons.

---

## 13. For your AI coding agent (paste this as its first instruction)

```
You are working on Thula (repo root). Before any change, read HANDOFF.md fully, then README.md, infra/README.md,
eval/README.md and docs/security.md. Hard rules:
- All Google Cloud resources are created/changed only through Terraform in infra/ (or infra/bootstrap/). Never create
  cloud resources with gcloud or the console. Scripted steps run from Terraform (terraform_data + scripts/).
- Never make anything public (no allUsers, no public buckets). Never commit *.tfvars, .env, keys or emails.
- Only synthetic people in data, tests and prompts. Real MoE school names are fine.
- Every number you write in docs must come from a run you did or an existing result file; say how it was measured.
  Never quote stub results. Never change a gold/test set to fit a result. Never put test-set content in prompts.
- No Co-Authored-By or other co-author trailers in commits.
- Do not run models locally (no Ollama/Gemma on this machine); use the deployed services.
- Spend as little cloud credit as possible: no min instances, no GPUs, no repeated evaluation runs without reason.
- Do not run `terraform apply` unless the human tells you to; images build from the local working tree.
- Before saying something works: run `make test`, the agents tests
  (cd agents && THULA_PROJECT=p1 GOOGLE_CLOUD_PROJECT=p1 ../.venv/bin/python -m pytest -q tests), web checks and
  `make validate`; after a deploy also `python3 scripts/live_smoke.py --project thula-averlem` and
  `bash scripts/access-check.sh thula-averlem`. Report failures with their output.
- Commit messages: what changed, why, and the evidence. Work on a branch; do not push unless told to.
```

---

## 14. Command cheat sheet

```bash
make test                                                    # API tests (stub)
make validate                                                # Terraform offline checks
make plan && make deploy                                     # deploy (one person, clean main)
make seed                                                    # reset demo data now
python3 scripts/live_smoke.py --project thula-averlem [--uploads] [--only teacher,board]
bash scripts/access-check.sh thula-averlem
gcloud run services proxy thula-web --region asia-south1 --project thula-averlem      # open the app privately
gcloud secrets versions access latest --secret=demo-accounts --project thula-averlem  # demo sign-ins
python3 scripts/gen_bq_schema.py [--check]                   # after changing BigQuery tables/views
THULA_MODE=cloud .venv/bin/python eval/run_all.py --collect-only --bigquery           # results -> BigQuery
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="thula-api"' \
    --project thula-averlem --freshness=30m --limit 50       # API logs
```
