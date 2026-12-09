# Evaluation

Every AI step and the placement engine has an evaluation here. `python eval/run_all.py` runs each
`eval/<name>/run.py` and collects `eval/results/*.json` into `eval/results/summary.json`. In cloud mode, `--bigquery`
appends the results to `thula.eval_runs`, which the dashboards read.

## Honesty rule

The project doc (§8) sets **targets**. The submission reports **measured** values, misses included, with how they
were measured. If an evaluation did not run, its sentence is deleted from the submission, not estimated.
Anything computed on synthetic data says so: the plan evaluation uses the real MoE 2024 school list, but every
teacher, recruit and request is synthetic.

## Plan quality (`eval/plan`)

`python eval/plan/run.py --seeds 5 --full` compares three arms on the same calibrated Nuwara Eliya data, the same
rulebook (NTTP 20/2007 gold labels, treated as approved) and the same critical-post set:

- **before**: nobody moves and recruits are not yet placed.
- **baseline**: a model of current practice (`thula/solver/baseline.py`). Seniority order, highest-ranked
  preference with a vacancy, and only if the teacher's place can be refilled from the recruit pool; recruits are
  then placed by merit into the largest vacancies.
- **thula**: the staged CP-SAT plan, solved per (subject, medium, level) group. This is an exact decomposition:
  moves never change the group, and no constraint links groups unless coverage floors are set.

| Metric | Meaning |
|---|---|
| vacancies | unfilled places after the plan (sum over posts of max(0, required - staffed)) |
| critical_vacancies / critical_fill_rate | the same for the top quarter of posts by criticality weight (A/L, hardship schools, shortage subjects) |
| weighted_shortfall | sum of criticality x unfilled places (the stage-1 objective, in unscaled units) |
| granted | transfer requests granted |
| released_10plus | granted teachers who had 10+ years at their station |
| top3_rate | share of applicants placed in one of their top three choices |
| first_choice | applicants given their first choice |
| mean_commute_km_movers | mean home-to-school distance of teachers who moved (straight line unless road distances are loaded) |
| recruits_placed | recruits given a post (the first-appointment and no-excess rules can leave some unplaced) |
| surplus_teachers | teachers above cadre after the plan |
| medium_gap_si_ta | Sinhala-medium fill rate minus Tamil-medium fill rate |

Timing covers the per-group solve per stage, the single full-model solve (`--full`, first seed) and "why not?"
answers on 20 randomly chosen applicants whose request was not granted.

## Assistant grounding (`eval/assistant_grounding`)

Target (project doc §8): **assistant grounding ≥ 0.90**, scored by the Vertex AI Gen AI evaluation service.

Questions: `data/eval/assistant_grounding_questions.json`, 28 teacher questions on circular 20/2007 (English) with
the clauses that answer them, and 6 questions the circular does not answer (the right answer says so). They are
drafts (`status: draft_team_review`): a team member reads each one before a number is quoted.

Each question goes to the assistant route the web app uses, `POST /assistant/sahaya/query` (role teacher), and the
reply is checked:

| Field | Meaning |
|---|---|
| grounding_mean | mean Vertex `GROUNDING` score over the answerable questions; context = the text of the clauses the answer cites (from the circular), or the snippets its search tool returned when it names no clause; an answer with neither scores 0. Live only. |
| meets_target | grounding_mean ≥ 0.90 |
| cites_gold_clause_rate | the citations shown with the answer, or its text, include a clause that answers the question |
| answer_names_gold_clause_rate | the answer text itself names such a clause ("clause 3.2") |
| citations_valid_rate | every cited clause exists in circular 20/2007 |
| abstention_rate_unanswerable | on the unanswerable questions, the answer says the circular does not cover it |
| wrongly_abstained | answerable questions the assistant declined |

**Stub mode** (`THULA_MODE=local THULA_AI_MODE=stub .venv/bin/python eval/assistant_grounding/run.py`, also what
`run_all.py` runs locally): the route answers by retrieval only (the clause index, no model), grounding is not
scored and the file says `STUB`. It proves the harness, not Sahaya. Never quote it.

**Live**, against the deployment (what the demo really runs: Agent Engine, Sahaya, Vertex AI Search):

```bash
.venv/bin/pip install -r eval/requirements.txt              # google-cloud-aiplatform[evaluation]>=2.2,<3
.venv/bin/python eval/assistant_grounding/run.py --check-sdk   # resolves the GROUNDING metric; no API call
gcloud auth application-default login                       # the evaluation service uses ADC (roles/aiplatform.user)
gcloud run services proxy thula-web --region asia-south1 --project <project_id>   # other terminal: localhost:8080
export THULA_EVAL_FIREBASE_TOKEN=<Firebase ID token of a demo teacher account>   # sent as X-Firebase-Auth
GOOGLE_CLOUD_PROJECT=<project_id> THULA_AI_MODE=live \
  .venv/bin/python eval/assistant_grounding/run.py --api-url http://localhost:8080/api
```

The token is the `idToken` from Identity Toolkit `accounts:signInWithPassword` (web API key, a teacher account from
the `demo-accounts` secret). Extra headers go in `--header 'Name: value'` (for example an App Check token if
`THULA_APPCHECK=enforce`). The evaluation service runs in `us-central1` unless `--location` or
`THULA_EVAL_LOCATION` says otherwise. One judge call per answerable question (28).

Without `--api-url` and with `THULA_AI_MODE=live`, the run uses the in-process route with the local ADK runner and
Gemini; its tools call an API at `THULA_API_URL` (default http://localhost:8080, e.g. `make local`, whose search is
the stub clause index). Use it to debug; the reported number comes from the deployment.

Output: `eval/results/assistant_grounding.json` (`summary` plus per-question rows with answer, citations, context
and the judge's score and explanation). If any answer came from the offline path, the file carries a warning and
the number is not reportable.

## Other evaluations

These are owned by other parts of the build (compiler, retrieval, OCR, speech, privacy guard, request
understanding, assistant answers, letters). Each writes `eval/results/<name>.json`, and `run_all.py` picks it up
automatically.
