# Scale demo: a second service on the same engine

**What it shows.** The rule schema, rule compiler and placement solver built for teachers also place officers of a
second, different service, a Sri Lanka Administrative Service (SLAS) style annual transfer round. No code in
`api/thula/solver` or `api/thula/rules` was changed for it. The only new things are a rulebook file, a data file and
its generator, and a test.

**What it does not show.** The rules are **hand-written and illustrative**. They are not compiled from, and do not
quote, any real SLAS circular or Ministry of Public Administration transfer procedure. The officers and stations are
**synthetic**. The plan tells you nothing about real SLAS transfers. It only shows that the engine needs no code
changes to plan for another service.

## Files

| File | What |
|---|---|
| `data/rulebooks/slas-demo.json` | 6 illustrative rules in the normal rule schema (`api/thula/rules/rule.schema.json`) |
| `data/demo/slas/generate.py` | deterministic generator (seed 20261209), plus `--check` and `--plan` |
| `data/demo/slas/slas-demo.data.json` | its output: 20 stations, 40 posts (60 places), 59 officers (28 applying), 2 new entrants |
| `api/tests/test_slas_scale.py` | end-to-end test through the app's own service path |

## The rules (all illustrative, numbers are placeholders)

| rule_id | kind | effect |
|---|---|---|
| `SLASDEMO-same-role-language` | eligibility_match | move only to a post of the same role and working language |
| `SLASDEMO-min-service-3y` | min_service_before_transfer | 3 years at the current station |
| `SLASDEMO-min-service-hardship-2y` | min_service_before_transfer | 2 years at a difficult / very difficult station |
| `SLASDEMO-reason-priority` | reason_priority | stage-2 points for reason (medical needs evidence) and years waited |
| `SLASDEMO-hardship-credit` | hardship_credit | stage-2 points per year at hardship stations, capped at 8 years |
| `SLASDEMO-first-appointment` | first_appointment_school_class | new entrants go to non-popular, difficult or very difficult stations |

The schema requires a source citation on every rule. Each rule has an explicit placeholder instead:
`document: "None (illustrative, no source circular)"`, `clause: "illustrative"`,
`quote: "Illustrative, no source circular."`, and `page: 1`. The schema needs a page number of at least 1, but
there is no source page. There is no `circular_no`. Every title starts with `[Illustrative]`, every
`interpretation_note` says so, and the rulebook carries `"origin": "hand-written-illustrative"`. The rules enter as
drafts. The test approves them through the normal approval flow (`rulebooks.approve`: schema validation and the
rules' own tests) under an actor called `demo-officer (scale demo)`.

## Field mapping (teacher shape -> SLAS meaning)

The data uses the exact shape `thula.synth.generate` produces, so `seed_demo(store, data=...)` loads it unchanged.

| Engine field | SLAS demo meaning |
|---|---|
| school | station (a synthetic divisional secretariat, e.g. `ST-A1`) |
| zone | district (4 invented: `District A (synthetic)` ... `D`) |
| school_class | station hardship class (same 5 values; one station of each class per district) |
| subject | post role: `divisional_secretary` (1 place per station), `assistant_divisional_secretary` (2) |
| medium | working language: `si` (districts A to C), `ta` (district D) |
| level | not used: the constant `na`, so it never splits or blocks anything |
| teacher | officer (`O001` ...), ids only: no names, `audit` empty |
| recruit | new entrant (`N001` ...), placed in the entry role |
| students / students_served | 0 (no equivalent; every post gets the same base weight) |

Coordinates are synthetic points used only for distances. Station names are generated labels, not real places.

## Run it

```
cd api && THULA_MODE=local THULA_AI_MODE=stub ../.venv/bin/python -m pytest -q tests/test_slas_scale.py
THULA_MODE=local THULA_AI_MODE=stub .venv/bin/python data/demo/slas/generate.py --plan   # one-screen summary
.venv/bin/python data/demo/slas/generate.py --check                                     # fixture == generator
```

The path is the app's own: `seed_demo(data=...)`, then `rulebooks.add_rules` and `approve`, then
`plans.create_plan(rulebook_id="slas-demo")` (the function behind `POST /plans`) with the default scenario, which
calls `solve_decomposed`. Nothing is monkeypatched.

The test checks the following:

- All four stages are proven optimal, and every new entrant is placed.
- The plan's rulebook snapshot holds only `slas-demo` rules. The teachers' NTTP rulebook is in the same store and
  untouched.
- Every rule holds in the result:
  - Every move keeps role and language.
  - Every mover goes to a station they asked for.
  - Every mover meets the minimum service for the class of the station they leave.
  - New entrants go only to stations of the allowed classes.
  - Every applicant's stage-2 priority equals the rulebook formula, recomputed independently.
  - Every refused preference cites an `SLASDEMO-` rule.
- The fixture is byte-identical to the generator output.
- The demo imports only existing service and store functions, and assigns to no module attributes.

Measured on 9 Dec 2026 (local run, stub AI):

- 28 applicants. 13 transfers granted against 3 for the seniority baseline.
- 2 new entrants placed. 23 preferences refused: 14 under the 3-year rule, 9 under the 2-year hardship rule.
- 4 groups, 92 variables. Every stage was solved by the LP path and is proven optimal.
- Solver wall time 0.01 s. The whole test file runs in under 0.5 s.

## Proof that no engine code changed

The commit that adds this demo touches nothing under `api/thula/solver` or `api/thula/rules`:

```
git show --stat <commit> -- api/thula/solver api/thula/rules    # empty
```

`test_no_new_engine_code` adds two checks. The demo's imports are limited to existing service, store and rule
functions, and there is no SLAS-specific module anywhere under `api/thula`.

## Limits

- The rules are illustrative and the officers synthetic, as stated above. A real SLAS rulebook would come from the
  real procedure through the Policy Compiler and the Board's approval. Nothing here was compiled from a real document.
- The demo is small (60 places). The engine's speed claims come from the calibrated teacher district (`eval/plan`),
  not from this demo.
- The SLAS rules have to fit the existing rule kinds. Any rule that needs a new kind would need engine work, and so
  would the schema's fixed enums (5 school classes, `si`/`ta`/`en`, primary/secondary/al levels). Rules about seniority
  grades or promotion-linked postings are not expressible today.
- Only the engine and the rulebook path are service-neutral. The UI wording, the letters (which cite NTTP 20/2007 and
  the teachers' appeal route) and the metric names (`medium_gap_si_ta`, "classrooms") are still teacher-specific.
  Letters were not generated for this demo.
