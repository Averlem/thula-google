# Evaluation

Every AI step and the placement engine has an evaluation here. `python eval/run_all.py` runs each
`eval/<name>/run.py` and collects `eval/results/*.json` into `eval/results/summary.json`. In cloud mode, `--bigquery`
also appends the results to the BigQuery table `thula.eval_runs`.

## Honesty rule

The project doc (§8) sets **targets**. The submission reports **measured** values, misses included, with how they
were measured. If an evaluation did not run, its sentence is deleted from the submission, not estimated.
Anything computed on synthetic data says so: the plan evaluation uses the real MoE 2024 school list, but every
teacher, recruit and request is synthetic.

## Results (live, 10 Dec 2026)

Measured on the deployment in project `thula-averlem` (Gemini 3.8 Flash with Gemini 3.5 Flash as fallback, Gemma 4
e4b on Cloud Run, Document AI, Vertex AI Search, Agent Engine), after the team's 10 Dec changes were deployed
(`terraform plan` clean afterwards). Rows not re-measured on 10 Dec keep their 9 Dec result, because the code they
measure did not change. Every row is also in BigQuery `thula.eval_runs`. All people in every set are synthetic.
"Answered by" is counted per call, because the fallback model answers when the primary is out of capacity.

| Eval | Measured | Target (§8) | Data and notes |
|---|---|---|---|
| Clause retrieval (9 Dec) | hit@5 **1.00**, MRR 0.977 | ≥ 0.90 in top 5 | 22 English questions, Gemini Embedding. 40 Sinhala/Tamil questions await native review and were not scored |
| Request understanding | field F1 **0.972** (schools 0.948, reason 1.00, years 0.967) | ≥ 0.90 | 60 synthetic requests with real school names. 31 answered by 3.8 Flash, 29 by 3.5 Flash (3.8 was congested). No school resolved confidently wrong; unresolved ones are offered to the teacher. 9 Dec: 0.986, all by 3.8 Flash |
| Privacy guard, Gemma 4 e4b | redaction recall **0.94**; reason accuracy 0.90 | PII recall ≥ 0.98, category ≥ 0.90 | **Misses the redaction target.** Held-out set (80 rows, en/si/ta/mixed), all 80 answered by Gemma. NIC, phone, email 1.00; **names 0.91** (precision 1.00); address 0.90; medical 0.96. Median 27 s per request. 9 Dec: 0.86, names 0.74 (before names got their own schema field) |
| Privacy guard, rules only (9 Dec) | redaction recall 0.28 | | Same set. The fallback when Gemma does not answer |
| Privacy guard, Gemini zero-shot (9 Dec) | redaction recall 1.00 | | Same set, guard's earlier prompt; 60 answers by 3.8 Flash, 20 by 3.5 Flash. A comparison, not the product's path |
| Policy Compiler (en) | enforceable rules P **0.83**, R **0.83**; all compiled P 0.32, R 0.86 | | Circular 20/2007, Document AI OCR, all answers by 3.8 Flash. Quotes verified 100%. Missed: over-55 (3.4 (i): drafted without the age) and subject match (3.4 (v)). 9 Dec: P 0.80, R 0.67 |
| Letters | **24/24** delivered letters pass the Auditor; Gemini phrasing kept in 24, rejected in 0 | 100% before release | 8 synthetic cases × 3 languages. A phrasing that fails the audit is replaced by the template. 9 Dec: 4 phrasings rejected ("assured"); the phrasing prompt now forbids outcome promises |
| Auditor recall | **180/180** injected faults caught | 100% | Wrong school, number, rule id, quote, promise, tampered claim, extra school |
| Assistant grounding | **0.79**; cites the gold clause 96%, citations valid 96% | ≥ 0.90 | **Misses the target.** 28 answerable questions (set reviewed by the team) through the deployed assistant, judged by Vertex AI's GROUNDING metric (judge Gemini 3.5 Flash). 24 scored; 4 got no verdict from the judge after a retry. 9 Dec: 0.78, gold clause cited 25% (search results now carry clause numbers) |
| Plan quality | see below | | Real MoE school list, synthetic teachers, 5 seeds |

System checks on the same deployment (10 Dec): live smoke test **65/65** (every role, Agent Engine, photo and
Sinhala voice-note uploads through the intake pipeline); `scripts/access-check.sh` **24/24**.

What the misses mean:

- **Guard (0.94).** A personal detail the guard misses stays in the text that request extraction sends to Gemini.
  Names went from 0.74 to 0.91 and health details from 0.05 to 0.96 once each got its own schema field; the
  earlier runs are in git history.
- **Grounding (0.79).** Answers now cite the right clause almost always (96%); the judge's unsupported sentences
  are mostly framing the circular does not state.
- **Plan.** The solver fixes the best classroom-fill and teacher-release outcomes before it weighs commute, so
  Thula's movers travel further: mean 3.04 km against 2.64 km for the baseline (straight-line). It has no
  objective for the Sinhala–Tamil medium fill gap: 2.28 points against 2.16 (`eval/plan/submission-note.md`).
- **Sinhala and Tamil compilation** (`compiler_si_ta_live.json`) was measured before the Document AI column fix.
  With the fix, Sinhala clause structure matches English except 2 sub-clauses; Tamil still misses 6. Tamil is
  the weakest language for OCR.

## Plan quality (`eval/plan`)

`python eval/plan/run.py --seeds 5 --full` compares three arms on the same calibrated Nuwara Eliya data, the same
rulebook (NTTP 20/2007 gold labels, treated as approved) and the same critical-post set:

- **before**: nobody moves and recruits are not yet placed.
- **baseline**: a model of current practice (`thula/solver/baseline.py`). Seniority order, highest-ranked
  preference with a vacancy, and only if the teacher's place can be refilled from the recruit pool; recruits are
  then placed by merit into the largest vacancies.
- **thula**: the staged plan (each stage an LP solved with GLOP, CP-SAT if a stage is fractional), solved per
  (subject, medium, level) group. This is an exact decomposition: moves never change the group, and no constraint
  links groups unless coverage floors are set.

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
