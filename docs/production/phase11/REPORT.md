# Phase 11 — zero-budget deployment blocker resolution

2026-12-10. **Verdict: BLOCKED for public beta.** Safely implementable code and
packaging work is complete. No deployment, real email, live database connection,
external AI request, paid signup, commit or push was performed. Provider/account
eligibility, PostgreSQL runtime and aggregate Linux capacity still need approved
operator acceptance. This is not production-readiness certification.

## State inspected

HEAD remains `5187fb8`. The working tree already contained the prior SMTP work,
frontend `App.tsx` edits and generated TypeScript state. They were not assumed
committed. Phase 9/10 reports, deployment profiles, startup/schema checks, revisions
0001–0003, ownership/quotas, frontend routing and the email lifecycle were reviewed.
No actual Render deployment-error log was provided or found in the inspected
deployment tree; no particular cloud timeout is presented as an observed failure.

## Confirmed blockers and fixes

| Finding | Evidence / disposition |
| --- | --- |
| SMTP cannot serve the target free host | Confirmed platform restriction, not a reproduced deployment failure: Render Free blocks 25/465/587. Implemented fixed-endpoint HTTPS Brevo delivery. [Render SMTP rules](https://render.com/articles/can-i-send-email-over-smtp-from-render) |
| Existing containers separate static web/API and bind development ports locally | Confirmed from Docker/Compose files. Added a root-context multistage image serving compiled React and FastAPI on one origin and platform PORT. |
| Semantic index files/weights do not survive free ephemeral storage | Confirmed code/filesystem dependency. Free profile disables inference/indexing and advertises this honestly; lexical Q&A and SQL snapshot evidence remain. |
| New SaaS DB requires migrations before requests | Confirmed startup schema requirement. Controlled opt-in startup runs existing revisions transactionally under a direct PostgreSQL session lock; no free shell/pre-deploy feature needed. |
| Registration was unrestricted | Added closed-by-default exact email admission, ten-account transactional cap and restricted free-only quota policy. Verification, CSRF, sessions and ownership remain enforced. |
| Prior replacement revoked the old link before sending | Replaced with post-acceptance locked compare-and-swap. Definite and ambiguous failures retain the old valid link; concurrent consumption/replacement cannot resurrect it. No schema change/queue/retry. |
| Defaults exceeded a conservative free-host envelope | Smaller archive/source/file/scanner limits, one analysis, one hash operation, bounded connection/thread/request capacity and no ML SDK/weights in the lightweight image. Actual free-host headroom remains unverified. |

## Email decision

Brevo is the selected implementation candidate: Free includes transactional sends
and no card is required. Independent sender verification and temporary rewriting
of free-mailbox From addresses are documented. This supports a possible no-domain
route; it does not guarantee account approval or recipient delivery. Resend's
default domain is restricted to the owner's inbox and was not selected. Exact
sources, constraints and no-cost setup are in [EMAIL_PROVIDER_SETUP.md](EMAIL_PROVIDER_SETUP.md).

The adapter reuses HTTPX, verifies TLS, rejects redirects/environment proxies,
uses a fixed destination, caps responses at 16 KiB and applies a total timeout.
Only allowlisted failure categories are logged. There is no paid fallback. Tokens
remain hashed, expiring and single-use; trusted APP_ORIGIN supplies all links.

## Verification actually performed

| Check | Result |
| --- | --- |
| Focused email/cloud/SMTP/lifecycle/foundation run | **128 passed**, one dependency warning, 41.31s; mocked transports and isolated SQLite only |
| Follow-up cloud/transport/fixture run after additional admission coverage | **91 passed**, five existing dependency warnings, 16.76s; includes DNS/TLS transport regressions and restart persistence fixture |
| Final full backend suite | **460 passed**, five existing dependency deprecation warnings, 89.35s |
| Ruff app/tests/new measurement script | PASS |
| TypeScript and Vite production build | PASS; 1,581 modules; JS 371.64 kB / 111.10 kB gzip |
| Prettier changed frontend files | PASS (`auth.tsx`, `account.tsx`, `types.ts`, existing index controls) |
| Prettier entire `src` | Existing `App.tsx` formatting warning; intentionally preserved its pre-phase content/hash |
| `git diff --check` | PASS |
| Windows near-limit offline memory probe | 150 files / 960,830 accepted bytes; process peak **145.1 MiB**, 11.05s; excludes scanner-child peaks and Linux CPU/cgroup effects |
| Docker runtime | NOT VERIFIED: daemon pipe absent; no container was started |
| Live Neon migrations/quotas/restarts | NOT VERIFIED; no approved live DB connection made |
| Live email/HTTPS cloud/browser acceptance | NOT VERIFIED; no external sends/deployment/desktop automation |

The memory probe emitted a local optional SARIF plugin warning (`sarif_om` absent);
JSON scanner regression tests passed. No optional SARIF dependency was installed.
The probe is repeatable with `backend/scripts/phase11_memory.py` and a new output
path. It does not prove that a 0.1-CPU / 512-MB container is safe. See
[FREE_TIER_LIMITS.md](FREE_TIER_LIMITS.md).

## Preservation

`preservation-before.json` / `preservation-after.json` verify identical hashes for
34 baseline files: both original SQLite files, the pre-phase `App.tsx`, existing
research artifacts and migration files. Original analysis counts remain root DB
zero / backend DB **eight**. No revision was edited or added; original databases
were opened read-only only for count verification. Local `.env` credentials were
not printed or modified. Generated TypeScript build information was refreshed by
the build and was already dirty at the start.

## Changed files in this phase

- New runtime modules: `backend/app/cloud.py`, `cloud_start.py`, `spa.py`.
- Existing runtime changes: `backend/app/core/config.py`, `database.py`, `main.py`,
  `saas/api.py`, `auth.py`, `email_delivery.py`, `jobs.py`, `lifecycle.py`, `usage.py`,
  `services/analyzer.py`.
- Packaging: `.dockerignore`, `backend/requirements-free.txt`,
  `deploy/render-free/Dockerfile`, `render.yaml`, `cloud.env.example`, `.env.example`.
- Frontend: `frontend/src/auth.tsx`, `types.ts`; generated `tsconfig.tsbuildinfo`.
  Earlier SMTP changes to `account.tsx` remain; `App.tsx` was not changed by Phase 11.
- Verification: `backend/tests/test_phase11_email.py`, `test_cloud_profile.py`,
  `backend/scripts/phase11_memory.py`, phase11 JSON evidence.
- Documentation: `README.md`, `docs/production/SMTP_EMAIL.md`, and all five Phase 11
  deliverables. Prior Phase 10/SMTP changes remain uncommitted in the working tree.

## Remaining gates and potential risks

1. Actual Brevo approval/no-cost sender eligibility and delivery to invited users
   must be demonstrated. If payment or domain purchase is required, stop.
2. The Linux image must build/run and satisfy aggregate 512-MB memory/0.1-CPU
   latency limits. Scanner subprocesses/native work may outlive HTTP deadlines;
   shutdown/restart interruption needs observation. Do not purchase upgrades.
3. Verify real PostgreSQL fresh migration, rollback, direct-session work locks,
   concurrent quotas, sleep/wake and restart persistence. SQLite and mocked lease
   tests do not establish these behaviors against Neon.
4. Check real Render Host/proxy behavior, secure cookies/CSRF, SPA refreshes and
   no sensitive logs. Ignoring forwarding headers is conservative and can share
   IP throttling across beta users. Generic acknowledgements are preserved;
   strict response-timing side-channel resistance has not been established.
5. Free-tier eligibility, outbound-traffic suspension, allowance exhaustion,
   retention/history growth and backup/deletion recovery remain operational risks.
   Privacy/terms/operator/support details must be resolved before real users.

The exact user actions are in [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md). Keep
registration closed; follow [ACCEPTANCE_CHECKLIST.md](ACCEPTANCE_CHECKLIST.md) using
disposable data after explicit approval. Only after all gates pass should the
operator admit the initial 5–10 addresses. Current verdict remains **BLOCKED**.
