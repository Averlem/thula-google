# Submission answers (AI Kasthiram 2026, Track 1)

Paste-ready text for each field of the team portal. Plain text: the portal does not render formatting. Character
counts are checked by `python3 scripts/submission_check.py` against each field's limit.

Every statement here is true of the deployed system (project `thula-averlem`) or measured. Numbers are from the live
evaluations in `eval/README.md`; update them if a re-measure changes them.

**Before submitting, confirm and then remove every `[confirm: ...]`:**

1. Live voice (Gemini Live API through Firebase AI Logic) works in the browser on the deployed app. If not, remove it
   from "How you use Google AI" and "What works today", and do not tick Gemini Live API.
2. "AI tools used to build it": keep only tools the team really used (Google AI Studio and Antigravity only with real
   use).
3. Problem statistics: checked against their sources on 10 Dec 2026 (figures that could not be found were removed).

## Project name (limit 100)

```text
Thula
```

## One-line pitch (limit 300)

```text
Thula helps Sri Lanka's education officials place and transfer teachers fairly: it fills critical vacancies first, frees teachers stuck for years, and explains every decision to each teacher in Sinhala, Tamil or English.
```

## The problem and who it affects (limit 1500)

```text
Sri Lanka had 40,185 unfilled teacher posts at the end of 2025 (Ministry data released under RTI), and the government plans to recruit about 30,000 teachers by early 2027. Transfers are stuck behind the shortage: a school cannot release a teacher without a replacement, and the Ceylon Teachers' Union says some teachers have stayed 12 or 13 years in one school.
Teachers now apply online (the Ministry's national school portal; NEMIS in the provinces), but placement is still done by hand: every move must respect subject, medium, national vs provincial employer, the Transfer Board's 30 km limit and service-period rules spread across circulars in three languages.
The rules are changing too. On 25-26 Nov 2026 the Ministerial Consultative Committee on Education asked the Board to reconsider the 30 km cap for remote schools and sought the Attorney General's advice on transfers between national and provincial schools; the Northern Province is drafting a new policy for 2027. Each change has to be re-applied by hand across thousands of teachers.
Who it affects: teachers waiting for a transfer, students in schools short of teachers in key subjects such as Maths, Science and English, and the officers who decide.
Sources: The Morning (RTI data, Sep 2026), The Island and EconomyNext (recruitment), Newswire and Parliament of Sri Lanka (25-26 Nov 2026), Daily Mirror and nstt.moe.gov.lk (online applications).
```

## Impact in your track (limit 1000)

```text
Teachers apply and ask in Sinhala, Tamil or English, by text, a photo of the paper form or a voice note, with no printed copies or office trips, and get a letter that explains the decision, cites the rule and says how to appeal. Boards get a cited, auditable draft plan in seconds instead of hand-built lists, and critical classrooms are filled first.
Measured on Nuwara Eliya (real 2024 MoE list of 543 schools, about 9,000 synthetic teachers per seed, 5 seeds) against a seniority-first model of current practice: critical posts filled 97.9% vs 95.1%; critical vacancies 60 vs 142; transfer requests granted 1,196 vs 797; teachers released after 10+ years 368 vs 317; every stage proven optimal; full plan in about 3 s.
Adoptable: it supports the existing Transfer Boards (AI proposes, the Board decides) and is built for the data protection law in force from 1 Jan 2027.
```

## What you built (limit 2000)

```text
Thula is an end-to-end web app (installable PWA, Sinhala/Tamil/English) with five role views behind Google sign-in.
1. Teacher: Sahaya, a chat assistant that answers policy questions citing the circular's clause and page, takes a transfer request by chat, typed form, photo of the paper form or voice note (form, photo and voice requests are redacted before Gemini reads them), shows the request status, reads the decision letter aloud and answers "why not my first choice?".
2. Principal: confirms requests from their school and confirms or flags staffing needs online, replacing printed copies.
3. Transfer Board console:
- Rulebook studio: each rule shows its quoted clause and page, and an officer approves it. Gemini drafts the rules from the circular (en/si/ta, via the compiler API) and each quote is checked against the page text.
- Plan: one click builds a district placement with Google OR-Tools: place recruits, fill critical posts, release long-waiting teachers through replacement chains (a recruit fills A's post, A moves to B's school, B goes home), then respect preferences and commute. Why-not, appeal simulation, logged overrides, approval and letter release; an append-only audit log.
4. Ministry: policy lab (try a rule change such as a distance limit in a sandbox and compare vacancies, transfers and fairness), fairness audit, and Ask Thula, which answers questions in plain language with checked read-only SQL over BigQuery.
5. Public page: per-school results, aggregate only.
Every teacher gets a letter in their language: where, why (rules cited), what would have changed it, and how to appeal. A deterministic auditor checks every claim against the plan, with back-translation for Sinhala and Tamil, before release; a letter that fails is not released.
The same rule schema and solver also place a small synthetic Administrative Service round, to show the method is not specific to teachers.
```

## How you use Google AI (limit 1500)

```text
Gemini 3.8 Flash on Vertex AI, with Gemini 3.5 Flash as automatic fallback when 3.8 is out of capacity: compiles the circular into typed JSON rules with verified quotes, extracts transfer requests, powers the agents and Ask Thula. No API keys: service accounts and IAM.
ADK: 11 agents with per-agent tool allowlists; the OR-Tools solver is a tool, so no LLM decides a placement.
Vertex AI Agent Engine hosts the agents, with Sessions and Memory Bank (case facts only).
Gemini Live API through Firebase AI Logic: live voice with Sahaya. [confirm: live voice tested]
Vertex AI Search: search over the scanned circulars, cited by clause and page.
Document AI: OCR of the circulars (en/si/ta) and of photographed request forms.
Speech-to-Text (Chirp) for voice notes; Gemini TTS reads letters aloud.
Cloud Translation with a glossary: back-translation check of Sinhala and Tamil letters.
Gemma 4 on Cloud Run, inside our project: redacts personal data from requests before Gemini sees them.
Gemini Embedding: clause retrieval and school-name matching.
Model Armor screens chat and request text.
Vertex AI Gen AI evaluation service: grounding of Sahaya's answers.
Measured: retrieval top-5 100% (22 questions); request field F1 0.986 (60); enforceable rules P 0.80 / R 0.67; letters 24/24 pass the auditor; grounding 0.78 and Gemma redaction recall 0.86, both below our targets and reported.
```

## Architecture (limit 1500)

```text
Interface: Next.js PWA (si/ta/en) served by Cloud Run behind Identity-Aware Proxy; inside, Identity Platform sign-in with role claims (teacher, principal, board, ministry, admin) and App Check (reCAPTCHA Enterprise, monitor mode); Google Maps JS API.
API: FastAPI on Cloud Run (a sidecar of the web service, so one origin) with the OR-Tools engine (each stage an LP solved with GLOP, CP-SAT fallback), letters, rulebook versioning and scenarios.
Agents: ADK agents on Vertex AI Agent Engine (Sessions, Memory Bank), calling the API as tools; Gemini Live API for voice through Firebase AI Logic.
Intake pipeline: upload to Cloud Storage, Eventarc, Cloud Run pipeline: Document AI OCR or Speech-to-Text, Model Armor, rule redaction plus the Gemma 4 guard (its own Cloud Run service), Gemini extraction, school matching, a draft the teacher confirms.
Data: Firestore (cases, versioned rulebooks, plans, clause vectors from Gemini Embedding, append-only audit log); BigQuery (plan results, fairness, evaluation runs; authorised read-only views for Ask Thula); Vertex AI Search data store; Cloud Storage with 30-day deletion of uploads.
Ops: Terraform creates every resource (two applies recreate the system); Cloud Build builds the images, and a Cloud Build config runs the tests and Terraform checks; Secret Manager; five service accounts with scoped roles, no keys; nothing public; budget alerts; nightly demo reset with Cloud Scheduler.
```

## What makes it different (limit 1000)

```text
Today, transfer applications are online but placement is done by hand from scattered circulars; chatbots answer questions but can't allocate; allocation models abroad don't read local policy or explain decisions in Sinhala or Tamil.
Thula is new in four ways:
1. A policy compiler turns circulars into cited, human-approved, versioned rules, so the plan follows the policy text.
2. Replacement chains treat recruits and transfers as one problem: one recruit can free several teachers stuck for years.
3. Every teacher gets an audited explanation in their own language, with a computed 'what would change it' and an appeal route.
4. A policy sandbox lets officials test rule changes with numbers before adopting them.
We found no Sri Lankan system that does this. Swapping the rulebook places other public servants: a demo places a synthetic Administrative Service round with the same solver.
```

## What works today (limit 1000)

```text
Deployed on Google Cloud and working end to end on Nuwara Eliya (real MoE 2024 schools, synthetic teachers): rule drafting from the 2007 circular (en/si/ta) with quote checks, run by the compiler API; officer approval; placement with chains and baseline comparison; why-not and appeal simulation; letters in si/ta/en with auditor and read-aloud; photo and voice-note requests through OCR, speech-to-text and the Gemma guard; Sahaya with cited answers on Agent Engine; policy lab; Ask Thula; Terraform deploy. A live smoke test passes every role's checks. [confirm: live voice]
Not real or not done: teacher data is synthetic; no Ministry portal integration; the app is private (no public link); Sinhala and Tamil interface text awaits native review; distances are straight-line.
Below target: Sahaya grounding 0.78 (target 0.90); Gemma redaction recall 0.86 (target 0.98).
```

## Risks and safeguards (limit 1000)

```text
Wrong rules: every rule cites its clause, quotes are checked against the page, officers approve, versions are kept.
Wrong or unfair placements: the solver, not the LLM, allocates; same input gives the same plan; gender is used only to audit outcomes, never in the objective; Boards decide and overrides are logged.
Wrong explanations: a deterministic auditor checks each claim against the plan, plus back-translation; failing letters are not released.
Privacy: synthetic people only; rules plus Gemma redact personal data from requests inside our project before Gemini; uploads deleted after 30 days; role-based access; nothing public.
Attacks: Model Armor screens prompts; tools are allowlisted per agent; Ask Thula runs checked read-only SQL scoped to one plan; memory stores case facts only; rate limits.
Limits: teacher data is synthetic; written rules may differ from practice; the guard does not cover chat; Tamil OCR and translations need reviewers.
```

## What's next (limit 1000)

```text
1. Pilot with one education zone for the 2027 cycle.
2. Import real HR data under a data-sharing agreement and connect to the national transfer portal.
3. Raise the two missed targets: Gemma's name recall and Sahaya's grounding.
4. Doctors' annual transfers with the Ministry of Health, then other public services.
5. A Gemma-only on-premise mode for strict data residency, and SMS or phone access for teachers without smartphones.
```

## AI tools used to build it (limit 1000)

```text
Claude Code (Anthropic): Terraform, solver, agents, evaluation code and documentation drafts, reviewed and tested by us.
OpenAI Codex: code review and changes on team branches, reviewed and tested by us. [confirm]
Gemini TTS: the synthetic Sinhala voice-note sample used in tests.
[confirm: Google AI Studio, Google Antigravity, only if really used]
All generated code and text was reviewed and tested by the team.
```

## Google AI products to tick on the form

Tick only what the deployed demo uses:

| Product | Tick | Evidence |
|---|---|---|
| Vertex AI | yes | Gemini, Agent Engine, Search, evaluation service |
| Gemma | yes | `thula-guard` on Cloud Run (Gemma 4 e4b) |
| Agent Development Kit (ADK) | yes | `agents/` |
| Vertex AI Agent Engine | yes | the deployed reasoning engine |
| Vertex AI Search | yes | data store `thula-circular-archive` |
| Document AI | yes | OCR processor |
| Gemini API | yes, if the form means Gemini models generally | Gemini on Vertex AI |
| Gemini Live API | only if live voice is confirmed | `web/components/VoiceSession.tsx` |
| Google AI Studio | only with real use | |
| Imagen, Veo | no | not used |
