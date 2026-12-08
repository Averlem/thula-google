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

## Other evaluations

These are owned by other parts of the build (compiler, retrieval, OCR, speech, privacy guard, request
understanding, assistant answers, letters). Each writes `eval/results/<name>.json`, and `run_all.py` picks it up
automatically.
