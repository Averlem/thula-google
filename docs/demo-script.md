# Demo video script (at most 3:00)

Record real runs of the deployed app only. Captions on. Voice-over in English; Sinhala and Tamil on screen. Upload
to YouTube (unlisted) or Google Drive, viewable by anyone with the link.

Some live steps take longer than their scene (measured 9 Dec: an assistant turn 10-26 s, an upload 50-130 s, a
policy-lab run up to about 2 minutes). Record them in full and cut the wait in editing, with a small on-screen
caption **"waiting time cut"** wherever a cut hides a wait. Never speed up or stage a result.

## Before recording (off screen)

1. Fresh demo data: `make seed` (then wait about 2 minutes).
2. Warm the slow services so the first shot is not a cold start: open the app, ask Sahaya one question, and upload
   any file once (this wakes the pipeline and the Gemma guard).
3. Demo sign-ins: `gcloud secrets versions access latest --secret=demo-accounts --project thula-averlem`. Never show
   this output or a password on screen.
4. Files at hand: `data/samples/transfer-request-form-en.jpg` (photographed paper form) and
   `data/samples/voice-request-si.wav` (Sinhala voice note). Both are for teacher T00042; expected draft: reason
   medical, schools S5539 then S5009.
5. Browser at 1280 px wide, zoom 100%, a clean profile that is in `iap_members`; a second, incognito window for the
   security shot.
6. Terminal ready for the last two shots: `scripts/access-check.sh thula-averlem` and
   `.venv/bin/python data/demo/slas/generate.py --plan`.

## Shot list

| Time | Scene | On screen (all real) | Voice-over |
|---|---|---|---|
| 0:00-0:12 | Problem | Title card with the headline numbers from the submission's problem field (sources listed there), over the Nuwara Eliya school map. | "Forty thousand unfilled teaching posts. Thirty thousand new teachers to place. Teachers stuck in one school for twelve years or more." |
| 0:12-0:45 | Teacher (Sahaya) | Sign in as the teacher. Ask Sahaya, in Sinhala or Tamil: "Can I get a transfer after 11 years?" The answer cites the circular's clause and page. Then **upload the Sinhala voice note** (or the photo of the paper form): the processing steps (screen, read, redact, extract, resolve) tick off and the draft appears with reason and schools filled in. The teacher confirms. | "Teachers ask in their own language and get answers that cite the circular. They apply by photographing the paper form, or with a voice note. Most personal details are redacted by Gemma inside our project before Gemini reads the request." |
| 0:45-1:05 | Rules in | Board, **Rulebook studio**: the circular's rules, each with its quoted clause, page and verified quote; open one to show its source. | "Gemini drafts rules from the circular. Every rule quotes its clause, the quote is checked against the page, and an officer approves it." |
| 1:05-1:35 | Plan | **Run the plan** (a few seconds; cut if it waits). Results against the seniority baseline; the map; one replacement chain. | "Critical classrooms first, then teachers released through replacement chains: a recruit fills one post, which frees a teacher, who frees another." |
| 1:35-1:55 | Letter | Board approves the plan; **Decision letters**: prepare the demo teacher's letter, show the Auditor's result, release. Switch to the teacher: read the letter in Sinhala (the language of the voice-note request) and in English, press read aloud, then "why not my first choice?". | "Every decision is explained in the teacher's language, and checked claim by claim before anyone sees it." |
| 1:55-2:15 | Policy lab | Ministry: a distance-limit scenario (for example 40 km) compared side by side with the current plan. Cut the wait. | "Officials test a policy change on the numbers before adopting it." |
| 2:15-2:30 | Ask Thula | "Which Tamil-medium posts are still empty in this zone?" The table and the SQL that ran. | "Officers ask in plain language; Thula answers from the data with read-only queries it shows." |
| 2:30-2:45 | Secure by design | Incognito window: Google sign-in instead of the app. Board **Audit log** tab with the actions just taken. Terminal: `scripts/access-check.sh` ending in "All checks passed". (Full version: `docs/demo-security-scene.md`.) | "Nothing is public. Every action is logged, and a script rechecks sign-in, IAM, buckets and keys." |
| 2:45-2:52 | Scale | Terminal: the Administrative Service demo plan (`generate.py --plan`). Caption: "illustrative rules, synthetic officers". | "Swap the rulebook and the same engine places other public servants." |
| 2:52-3:00 | Trust | The live results table, including the two missed targets; the architecture diagram (`docs/architecture.png`); "AI proposes. The Board decides." | "Measured honestly, built on Gemini and Google Cloud." |

## Rules for the recording

- Only synthetic people and the demo accounts. No real names, phone numbers or NIC numbers on screen.
- Do not show the `demo-accounts` secret, tokens, or the billing page.
- Numbers on the trust card must match `eval/README.md` on the day of recording.
- If a live step fails during recording, record it again; never replace it with a mock-up.
