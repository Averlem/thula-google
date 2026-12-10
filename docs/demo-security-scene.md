# Demo video scene: secure login and IAM (about 30 seconds)

Shows only what the deployed app does today (see `docs/security.md`). The board page has an **Audit log** tab (added 10 Dec);
the shot below can use it instead of the API call (`GET /api/audit`, board only). Everything else is on screen
in the normal UI or in Chrome DevTools.

## Before recording (off screen)

1. `gcloud secrets versions access latest --secret=demo-accounts --project <project_id>` and keep the teacher,
   principal and board emails and passwords at hand. Never show this output or a password on screen.
   Emails have the form `<persona>@demo.<project_id>.firebaseapp.com`; by default the teacher account is
   `T00042` and the principal account is for school `S5114` (`infra/variables.tf`, `demo_personas`).
2. Web URL: `terraform -chdir=infra output -raw web_url`.
3. Two browser profiles: one Google account that is in `iap_members`, and either an incognito window or a Google
   account that is not.
4. In a terminal, have `scripts/access-check.sh <project_id>` ready to run.

## Shot list

| Time | Shot | Action | What the viewer sees | Voice-over |
|---|---|---|---|---|
| 0-5 s | (a) Outsider | Open the web URL in an incognito window. If you have a second Google account outside the access list, sign in with it. | Google sign-in page instead of the app. With a non-member account: Google's access-denied page (the wording depends on the account; IAP shows "You don't have access" for accounts in the organization, Google's OAuth screen blocks accounts outside it). | "Nothing is public. Identity-Aware Proxy lets in only listed Google accounts." |
| 5-12 s | (b) Teacher | Member profile: open the app, **Sign in** with the teacher demo account, open **My status**. | The teacher's own record (T00042). | "Inside, everyone signs in. The role comes from the server, not the browser." |
| 12-16 s | (b) Another teacher | DevTools, Network: right-click the `/api/teachers/T00042` request (listed as `T00042`), **Copy as fetch**, paste in Console, change the id to `T00043`, run. | Network row: status 403, response `{"detail":"teachers can only see their own record"}`. | "Another teacher's record: refused by the API." |
| 16-22 s | (c) Principal | Sign out, sign in as the principal demo account (school S5114), press **Confirm staffing needs**. Then Copy as fetch on the `/api/schools/S5114` request (listed as `S5114`), change the path to `teachers/T00042`, run. | Staffing confirmed; then 403 `{"detail":"principals can only see their own school's teachers"}` (T00042 belongs to another school). | "A principal sees only their own school." |
| 22-26 s | (d) Board audit log | Sign out, sign in as the board demo account. Copy as fetch on any `/api/` request, change the path to `audit?limit=5`, run, open Response. | JSON entries newest first, including `confirmed_staffing` by `principal:<uid>` for `school:S5114` from the previous shot. | "Every action is written to an append-only audit log the board can read." |
| 26-30 s | (e) Terminal | Run `scripts/access-check.sh <project_id>`. | PASS lines: IAP redirect on web and `/api/health`, 403 on the API, no public IAM bindings, public access prevention on buckets, no service-account keys, IAP on, self sign-up off; "All checks passed". | "And a read-only script rechecks the outer layers: sign-in, IAM, buckets and keys." |

## Notes for honesty

- Read requests and refused (403) requests are not written to the audit log; only actions are (submissions,
  confirmations, plan approval, overrides, rule decisions, letter release and so on). Shot (d) therefore shows the
  principal's staffing confirmation from shot (c), not the refused requests. Refused requests are visible in the
  Cloud Run request logs.
- Shot (e) only shows "All checks passed" if it really did; if any line says FAIL, show it and fix it before
  recording, do not cut it out.
- If the teacher id `T00043` or school data changed after a reseed, pick any other teacher id; the refusal does not
  depend on which one.
- Demo accounts are shared logins (one per role), so the audit log shows the account's uid, not a person.
