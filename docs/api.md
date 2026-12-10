# Thula API contract (v0)

Base URL: Cloud Run `thula-api` (cloud) or `http://localhost:8080` (local). JSON everywhere. All ids are strings.

## Auth

- **Cloud:** the signed-in user's Firebase ID token in `X-Firebase-Auth: Bearer <token>` (preferred: `Authorization` belongs to Identity-Aware Proxy or Cloud Run IAM in front), or `Authorization: Bearer <token>`. Custom claims: `role` (one of `teacher | principal | board | ministry | admin`) and optionally `teacher_id` or `school_id`. Browser requests also send `X-Firebase-AppCheck`; the API verifies it on every Firebase-user request (`THULA_APPCHECK`: off, monitor (default in cloud: log and allow), enforce). Service accounts (Cloud Scheduler, agents) send a Google OIDC token in `Authorization`.
- **Local:** `X-Demo-Role: board` and, optionally, `X-Demo-Teacher: T00042` / `X-Demo-School: S5001`.
- No header means the public role.

The public role can call only `/public/*` and `/health`.

## Owners

Each router lives in `api/thula/api/routes_<name>.py`. The orchestrator includes every router in `app.py`.

| Router | Owner | Prefix |
|---|---|---|
| routes_core | orchestrator | `/health`, `/district`, `/schools`, `/teachers`, `/plans`, `/scenarios`, `/public`, `/admin`, `/requests` |
| routes_rules | orchestrator | `/rulebooks` |
| routes_compiler | compiler worker | `/circulars`, `/compiler`, `/search` |
| routes_letters | letters worker | `/letters` |
| routes_intake | pipeline worker | `/intake` |
| routes_ask | agents worker | `/ask`, `/fairness` |

## Core endpoints (orchestrator)

```
GET  /health                                   -> {ok, mode, ai_live}
GET  /district                                 -> {district, zones[], schools:[{id,name,zone,school_class,lat,lon,students}], totals}
GET  /schools/{id}                             -> school + posts:[{post_id,subject,medium,level,required,staffed}]
POST /schools/{id}/staffing-confirmation       -> principal (own school): {status:"confirmed"|"flagged", note (required to flag)} -> record (audit logged)
GET  /schools/{id}/staffing-confirmation       -> principal (own school) / board: record, or {school_id, status:"pending"}
GET  /staffing-confirmations                   -> board: [{school_id,status,note,by,at,posts:[{post_id,required,staffed}],vacancies}]
GET  /teachers/{id}                            -> teacher (teacher role: only self) incl. request
POST /requests                                 -> create/replace a teacher's request {teacher_id, preferred_schools[<=5], reason, evidence_ok, source:"chat|voice|scan|form", language}
GET  /requests?status=&school_id=              -> list (principal: own school)
POST /requests/{teacher_id}/confirm            -> principal confirms {note}
POST /plans                                    -> {rulebook_id?, scenario?} -> runs the staged solver (sync, ~4 s for the district) -> PlanSummary
GET  /plans                                    -> PlanSummary[]
GET  /plans/{plan_id}                          -> PlanSummary
GET  /plans/{plan_id}/items?school_id=&person_id=&moved=true -> PlanItem[]
GET  /plans/{plan_id}/chains?min_released=1    -> Chain[]
GET  /plans/{plan_id}/why-not/{teacher_id}?school_id= -> WhyNot
POST /plans/{plan_id}/appeals/simulate         -> {teacher_id, school_id} -> KnockOn
POST /plans/{plan_id}/approve                  -> board: {note} -> PlanSummary (status approved; audit logged)
POST /plans/{plan_id}/override                 -> board: {person_id, post_id, reason} -> PlanSummary (logged)
POST /scenarios                                -> ministry/board: {base_plan_id, label, overrides:{policy field: value}, scenario:{Scenario fields}} -> ScenarioResult
GET  /scenarios/{id}                           -> ScenarioResult
GET  /public/results?zone=                     -> aggregate per school: {school_id,name,zone,vacancies_before,vacancies_after,placed_in,moved_out} (no personal data)
POST /admin/reset-demo                         -> re-seed synthetic data (Cloud Scheduler, nightly)
```

### Rulebooks

Rules are stored flat in `rules`, with the key `{rulebook_id}:{rule_id}:v{version}`.

```
GET  /rulebooks                                -> [{rulebook_id,title,version,status,counts_by_status}]
GET  /rulebooks/{rid}                          -> rulebook + rules (latest version of each rule_id)
POST /rulebooks/{rid}/rules                    -> add draft rules [rule...] (schema-validated; 422 with errors)
PUT  /rulebooks/{rid}/rules/{rule_id}          -> edit -> new version (status draft), old one superseded
POST /rulebooks/{rid}/rules/{rule_id}/approve  -> board {note} -> status approved, approved_by, approved_at (audit)
POST /rulebooks/{rid}/rules/{rule_id}/reject   -> board {note}
GET  /rulebooks/{rid}/rules/{rule_id}/tests    -> run embedded rule tests
```

## Shapes

```
PlanSummary  {plan_id, created_at, status: draft|approved, district, rulebook_id, rulebook_version, scenario_id,
              stages:[{name,sense,value,optimal,wall_s}], metrics:{before, baseline, thula}  // metrics from thula.solver.metrics.plan_metrics
              counts:{applicants, granted, recruits_placed, chains, chains_releasing}}
PlanItem     {plan_id, person_id, kind: teacher|recruit, from_post, to_post, from_school, to_school, moved, granted,
              rank, chain_id, priority, ruled_out:[{school_id, rank, rule_id, reason}]}
Chain        {plan_id, chain_id, kind: recruit_chain|open_start|cycle, teachers_released, people_placed,
              links:[{person_id, kind, from_school, to_school, from_post, to_post, replaces}]}
WhyNot       {answer: granted|ruled_out|blocked_capacity|cost|no_request|not_requested, school_id, rank,
              rule_id?, reason?, first_worse_stage?, newly_empty_posts?, teachers_losing_transfer?}
KnockOn      WhyNot fields + {others_moved:[person_id]}
```

## Letter facts

`thula.service.plans.letter_facts(plan_id, person_id) -> LetterFacts`. This is the only input the Explainer may use. The Auditor checks every claim in a letter against it.

```
LetterFacts {
  plan_id, plan_status, person_id, kind: teacher|recruit, language_pref,
  outcome: granted|not_granted|stay_no_request|placed_recruit|unplaced_recruit,
  current_school:{id,name,zone}|null, new_school:{id,name,zone}|null, subject, medium, level,
  granted_rank: int|null, preferences:[{rank, school_id, school_name}],
  deciding_rules:[{rule_id, title, clause, quote, document}],      // rules that ruled out or shaped the outcome
  why_not_first:  WhyNot|null,                                      // for not_granted / lower-rank outcomes
  chain:{chain_id, position, length, teachers_released}|null,
  appeal:{deadline_days: 15, route: "Appeal Board via the zonal office", rule_ref: "NTTP 20/2007 2.5, 4.1 (appeals 1-15 October)"}
}
```

## Routing, agent identity and agent tool endpoints

- Every route is also served under `/api/...`. In the default deployment nginx in `thula-web` forwards `/api/` with the
  full path to the API sidecar on 127.0.0.1:8081, behind Identity-Aware Proxy (one origin). Firebase Hosting forwards
  `/api/**` the same way only when `public_access = true`.
- The agents service account (`thula-agents@`) may send `X-Thula-Role`, `X-Thula-Teacher`, `X-Thula-School` to act
  with the signed-in end user's rights; the headers are ignored from any other caller, and `admin`/`service` are refused.
- Endpoints added for the ADK agent tools:

| Method | Path | Roles | Body / query | Returns |
|---|---|---|---|---|
| POST | /compiler/validate | board, ministry | `{rule}` | `{valid, errors[]}` |
| POST | /compiler/quote-check | board, ministry | `{rulebook_id, rule_id}` | `{checked, verified, score, page, quote, against}` |
| POST | /intake/ocr | owner teacher, principal (own school), board | `{uri: gs://<uploads>/uploads/<teacher>/..., language}` | `{text (redacted), pii_found}` |
| POST | /intake/stt | same | same | same |
| POST | /intake/guard | signed in | `{text, language}` | `{redacted_text, reason_category, pii_found, guard}` |
| GET | /letters/glossary | public | `?term=&lang=` | `{found, key, en, <lang>, review}` or `{found:false, suggestions}` |
| POST | /letters/back-translate | board | `{text, language: si\|ta}` | `{language, english}` |

- `/fairness/{plan_id}` and `/ask` read plans through `thula.service.plans.plan_bundle`.
