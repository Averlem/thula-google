# Thula: fair, explainable teacher placement

**Team Averlem**. AI Kasthiram (DevFest Sri Lanka 2026), Track 1:
Government Digitalisation.

Every year Sri Lankan provincial schools lose teachers to transfers while hardship schools stay empty. Teachers
apply online, then wait years for a replacement while Transfer Boards place them by hand from circulars in three
languages. Thula turns the transfer circular into checked rules, places teachers and new recruits with an exact
optimiser, and gives every teacher a letter in Sinhala, Tamil or English that says what was decided and which clause
decided it.

**AI proposes; the Transfer Board decides.** Nothing is applied until an officer approves it, and every decision
(requests, rules, plans, overrides, letter releases) is written to an append-only audit log.

> All people in this repository are synthetic. Schools are the real 2024 Ministry of Education list for
> Nuwara Eliya (543 provincial schools); teachers, requests and recruits are generated (`api/thula/synth.py`).
> No real personal data is stored anywhere. The design follows Sri Lanka's PDPA (in force 1 January 2027).

## What it does

| Who | What they get |
|---|---|
| Teacher | Apply by chat, form, photo of a paper form or voice note (si/ta/en). After OCR or speech-to-text, personal data is redacted (rules plus a Gemma guard) before Gemini sees the text. Follow the request, read the decision letter, hear it read aloud, ask "why not my first choice?" |
| Principal | Confirm requests from their own school; see staffing by subject and medium. |
| Transfer Board | Rulebook studio (rules drafted from the circular, each with a verified quote and page), run the plan, see replacement chains, why-not answers, appeal simulation, logged overrides, approve and release letters. |
| Ministry | Policy lab: try a rule change in a sandbox (e.g. a 30 km limit; distance limits exist only as policy-lab scenarios, and distances are straight-line) and compare outcomes; fairness audit; Ask Thula (questions in plain language, answered with checked read-only SQL). |
| Public | Aggregate results per school. No names. |

## How it works

1. **Policy Compiler.** OCR the circular (Document AI), split it into clauses, draft rules with Gemini
   structured output, and check each rule's quote against the cited clause (verbatim after normalising, or at least
   97% similar); a rule whose quote fails is flagged needs_interpretation and needs an officer's note. Rules
   validate against `api/thula/rules/rule.schema.json` and carry their own test cases. An officer approves each
   rule; approval is refused if the rule's tests fail.
2. **Planner.** OR-Tools, lexicographic: place recruits → fill classrooms (weighted by criticality) →
   release teachers (by priority) → respect preferences and commute. Each stage is locked before the next. Each
   stage is solved as a linear program (GLOP): the constraints form a network flow, so the LP optimum is integral
   and therefore a proven optimum; if a stage ever comes back fractional, it is solved exactly with CP-SAT.
   Replacement chains show who replaced whom. A seniority-first baseline is computed for comparison.
3. **Explainer.** "Why not?" re-solves with the teacher forced into the school and reports the cost: which
   classrooms would empty, who would lose their transfer. Or it names the rule that ruled the move out.
4. **Letters.** Composed from plan facts only, then checked by an auditor that compares every claim (school,
   rank, dates, clause numbers) back to those facts before release.
5. **Agents.** 11 ADK agents with per-agent tool allowlists and role routing, deployed on Vertex AI Agent Engine;
   Model Armor screens prompts and replies.

See `docs/api.md` for the API contract, `infra/README.md` for deployment and `eval/README.md` for evaluation.

## Architecture

![Thula architecture on Google Cloud](docs/architecture.png)

Source: `docs/architecture.dot` (Graphviz). Every box is created by the Terraform in `infra/`.

## Run it locally (no cloud account needed)

```bash
make venv     # Python 3.12 virtualenv with the API and test dependencies
make test     # the whole suite, models stubbed, no network
make local    # API on :8080 (in-memory store, stubbed AI)
cd web && npm install && npm run dev   # web app on :3000, pick a demo role from the switcher
```

In stub mode, nothing calls a model. The assistant answers from the clause index only and says so; letters use
templates. Set `THULA_AI_MODE=live` with Google Cloud credentials to use Gemini.

## Deploy (everything is Terraform)

```bash
make bootstrap   # project, billing link, state bucket
make deploy      # APIs, IAM, Firestore, BigQuery, AI services, image builds, Cloud Run, Firebase, Agent Engine
```

Details, region choices and cost notes are in `infra/README.md`. Default region is `asia-south1`; services
not offered there run in the nearest supported location, and each exception is listed in `infra/regions.tf`
(Text-to-Speech, for reading letters aloud, uses Google's global endpoint).

## Access and security

Nothing is public by default: the web app runs behind Identity-Aware Proxy, so only listed Google accounts reach it.
For judging, the deployment at https://thula-web-qvx22fw2sq-el.a.run.app runs with `public_access = true`: anyone can
open it, and it serves synthetic data only. Inside, each person signs in with a demo account whose role (teacher, principal, board, ministry, admin) comes from
server-set claims, and the API checks that role on every request. The standalone API service has no public
invoker: only the pipeline and agents service accounts (and the project's owners) may call it. Details, limits and a read-only check (`scripts/access-check.sh <project_id>`) are in
[docs/security.md](docs/security.md) and [infra/README.md](infra/README.md#access). Demo logins:
`gcloud secrets versions access latest --secret=demo-accounts --project <project_id>`.

## Repository

| Path | Contents |
|---|---|
| `api/thula/solver` | staged LP model (GLOP, CP-SAT fallback), eligibility, chains, baseline, counterfactuals, metrics |
| `api/thula/rules` | rule schema, rulebook compiler to solver policy |
| `api/thula/compiler`, `retrieval` | OCR, clause segmentation, rule drafting, clause index, archive search |
| `api/thula/intake` | redaction, extraction, school lookup, intake pipeline |
| `api/thula/letters` | composition, auditor, glossary, text-to-speech |
| `api/thula/analytics` | BigQuery export, Ask Thula, fairness audit |
| `api/thula/service`, `api` | plan and rulebook services, FastAPI routes |
| `agents/` | ADK agents for Agent Engine |
| `guard/`, `pipeline/` | Gemma privacy guard service; Eventarc intake pipeline |
| `web/` | Next.js PWA, five role views, si/ta/en |
| `ingest/`, `data/` | MoE school lists, OSM geocoding review, calibration, circular 20/2007 |
| `infra/`, `scripts/` | Terraform and the helper scripts it runs |
| `eval/` | evaluation harness and results |

## Data sources

- Schools, students and teacher totals: Ministry of Education, School Census 2024 tables (`data/raw/moe2024`).
- School locations: 72 of 543 schools matched to OpenStreetMap (© OpenStreetMap contributors, ODbL,
  https://www.openstreetmap.org/copyright); the rest are placed at their division's centroid and labelled so.
- Circular: National Teacher Transfer Policy, circular 20/2007 (Ministry of Education), in English, Sinhala and Tamil.
- Every assumption behind the synthetic teachers is listed in `data/ASSUMPTIONS.md`.

## Known limits

- Sinhala and Tamil interface strings and glossary terms were machine-drafted and are marked
  `needs_native_review`.
- Circular 20/2007 has no distance rule; distance limits exist only as policy-lab scenarios.
- Results on synthetic teachers show how the method behaves; they are not a claim about real districts.
- Two measured targets are missed (`eval/README.md`, live, 10 Dec 2026): assistant grounding 0.79 against 0.90
  (answers cite the right clause 96% of the time), and the Gemma privacy guard's redaction recall 0.94 against 0.98
  (names 0.91; health details 0.96).
- It is not fast. Measured on the deployment: an assistant turn 10–26 s on Agent Engine; the privacy guard about
  23 s per text on CPU; a photo or voice upload 50–130 s from upload to draft request. Gemini 3.8 Flash is at
  times congested (median 67 s one evening); calls then go to Gemini 3.5 Flash, and evaluations record which
  model answered.

## AI tools used to build it

- Claude Code (Anthropic): Terraform, solver, agents, evaluation code and documentation drafts.
- OpenAI Codex: reviews and changes on team branches.
- Google AI Studio: prototyping and testing prompts against Gemini.
- Google Antigravity (with Gemini): agentic coding on parts of the app.
- Gemini TTS: the synthetic Sinhala voice-note sample in `data/samples`.
- Claude Code and OpenAI Codex agents running in parallel: first drafts of the unit tests (about 1,250); each was
  checked, fixed where wrong, and the three bugs they exposed were fixed and verified by the team.

Work was done on branches and checked with automated tests and live checks; all generated code and text was
reviewed by the team.

## License

Proprietary: Team Averlem Proprietary Software Licence (competition and authorised team collaboration), see
[LICENSE](LICENSE). Copyright © 2026 Team Averlem. All rights reserved. Third-party components keep their own
licences (for example the OpenStreetMap data, ODbL).
