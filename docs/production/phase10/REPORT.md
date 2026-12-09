# Phase 10 ? completed account lifecycle

**Implementation and automated verification: PASS. Public deployment: BLOCKED.** The approved lifecycle continuation is complete. This finalization reused completed verification and did not repeat capacity experiments or focused tests. Earlier pre-approval results are preserved in `pre-lifecycle-REPORT.md` and `pre-lifecycle-verification.json`.

## Completed functionality

- Email verification, generic recovery/resend acknowledgements, password reset, authenticated password change and explicit account deletion.
- Cryptographically random 32-byte action tokens, SHA-256 digests only, 24-hour verification/15-minute reset expiry, purpose/credential-version checks and transactionally enforced single use. Concurrent token submissions have one winner. Trusted APP_ORIGIN builds fragment-based action URLs; frontend removes the fragment and keeps tokens only in component state. No token-returning API or live email delivery.
- Password reset and change revoke all sessions and action tokens; sign-in is required again. Password changes deliberately revoke the current session too. Current-password confirmation, CSRF and transaction-time session/credential rechecks protect email enrolment, password changes and deletion. A login verified before a concurrent reset cannot create a stale session afterward.
- Unverified SaaS accounts cannot access repository resources or admit expensive work. Existing email-less accounts can enrol using password confirmation. Pending addresses belong to verification actions (`email_at_issue`), with unique account email assigned only after successful verification. This prevents signup from reserving someone else's email or exposing its existence via a follow-up login. Conflicting verification fails without altering the existing owner.
- Bounded request/hash admission, per-IP/hashed-identifier rate limits and durable shared mail budgets: 100 requests globally and five per address per UTC day, known or unknown. Generic exhausted-budget responses avoid an address-existence oracle. These controls reduce abuse; they do not prove constant-time enumeration resistance or prevent distributed denial of service. No production email adapter is connected.
- Account deletion requires current password and exact `DELETE <handle>` confirmation. It disables the account, revokes all sessions/tokens, tombstones owned analyses and cancels async core/index work. Persistence/admission fences reject disabled/deleted owners. Native work remains cooperative; cleanup waits rather than allowing data recreation.
- Cleanup removes owned source/chunks/vector caches and validated PostgreSQL vector rows where applicable, without touching the second user's resources. It discovers failed pre-receipt index metadata, clears matching active-cache metadata, removes per-user quota counters and identifiers, and de-identifies retained usage by clearing user/analysis/parent links, work receipts and replacing idempotency hashes. Aggregate operation facts remain. PostgreSQL execution is not verified.
- Durable deletion markers resume cleanup on startup or explicit maintenance under the existing singleton process lease. Expired action tokens/mail budget rows are pruned during maintenance. No distributed worker, scheduled retention service or forced native-thread termination was added.
- Minimal existing-theme interfaces: email signup/enrolment/verification, forgot/reset password, settings/password change and typed deletion confirmation. Loading, success and invalid/expired-link messages are present. Workspace/report design remains unchanged. UI is compiled, not browser-verified.

## Migration 0003

`0003_account_lifecycle` adds email/verification/credential-version/deletion fields, `account_action_tokens` including pending delivery address, and nullable SET NULL usage ownership. SQLite reconstruction preserves usage parent links with foreign keys enabled. Explicit transaction start makes DDL rollback testable; controlled migration failure rolls back. Populated 0002 upgrade, fresh initialization, copied legacy analyses, FK checks and rollback tests passed. Legacy accounts stay unverified; historical analyses stay unassigned. Only isolated databases/copies were migrated. Production still fails closed because a real approved delivery adapter is missing.

## Final verification

| Check | Actual result |
| --- | --- |
| Full backend suite once after final backend changes | **365 passed, five existing dependency warnings, 87.35 seconds** |
| Ruff app/tests/migrations/scripts | PASS after final source changes |
| Prettier frontend source | PASS |
| TypeScript | PASS |
| Vite production build | PASS: 1,581 modules; JS 371.20 kB / 110.95 kB gzip; CSS 66.96 kB / 15.25 kB gzip |
| New lifecycle test cases | 25 including parametrization; included in full suite |
| Migration/rollback/restart and cross-user cleanup | PASS, controlled isolated SQLite fixtures |
| Original DBs/eight analyses/research | PASS, final hashes/IDs; 45 union-manifest files unchanged |
| Browser | NOT VERIFIED for lifecycle; Playwright unavailable in existing Python/frontend dependencies; no dependency installed or desktop interaction attempted in this continuation |
| PostgreSQL/Docker/production HTTPS/email | BLOCKED or NOT VERIFIED; prior blockers unchanged, no repeated probes |

Backend log: `backend/.test-tmp/phase10-lifecycle-final-pytest.log`. Final verification/build timestamps follow the last relevant source changes; these completed checks were reused on resume. The five warnings are existing Starlette/Bandit/Python AST deprecations. Preservation evidence: [lifecycle-preservation.json](lifecycle-preservation.json). Both original SQLite files remain byte-for-byte unchanged, without Alembic tracking, with all eight saved analyses intact. Prior research, Phase 9 artifacts and capacity outputs were not changed. No dependencies, credentials, .env files, live providers, original migrations, public resources or Git mutations were introduced.

## Tests and files

New `backend/tests/test_account_lifecycle.py` covers invalid/expired/replayed/wrong-purpose/version tokens, concurrent reset/verification, reset/login race, session revocation, enumeration/budgets, enrolment, current password/CSRF, account deletion during core/index work, second-user vectors, restart cleanup, migration conservation and transactional DDL rollback. Existing SaaS fixtures now explicitly mark resource-test accounts verified; legacy-copy expectations use 0003.

New: `backend/app/saas/lifecycle.py`, `backend/migrations/versions/0003_account_lifecycle.py`, `frontend/src/account.tsx`, lifecycle test file. Updated: `backend/app/saas/{auth,api,models,usage,jobs,indexing}.py`, `backend/app/database.py`, `backend/app/main.py`, `backend/migrations/env.py`, `backend/scripts/prepare_saas_database.py`, `backend/tests/test_saas.py`, `frontend/src/{auth.tsx,auth.css,types.ts}`, generated TypeScript build metadata and these Phase 10 docs. Earlier dirty/untracked changes remain preserved; this list is the lifecycle continuation, not the whole worktree.

## Remaining launch blockers

1. Approved production email adapter, sender/domain validation, deliverability/abuse testing and secure operator configuration. Test outbox cannot be selected outside testing; production cannot boot by silently skipping verification.
2. Manual lifecycle/account-switching/indexing/mobile/keyboard/console acceptance; actual secure staging TLS/cookie/CSRF/proxy verification.
3. Real PostgreSQL migrations/concurrency/restore and Docker runtime validation; production image/model packaging, image security review and trusted-proxy rate policy.
4. Real-model/full-repository sustained capacity and interference tests; previous mock fixture measurements remain unchanged and are not production capacity evidence.
5. Reviewed operator identity, privacy/terms/jurisdiction, exact source/usage/log/backup retention, deletion-aware restores, scheduling/monitoring for pending cleanup and incident response. Native inference can delay cleanup until completion/restart. Account deletion does not erase backup copies immediately.

No additional approval is required for the completed lifecycle scope. No public readiness claim is made. See [DEPLOYMENT.md](DEPLOYMENT.md), [OPERATIONS.md](OPERATIONS.md) and [LAUNCH_CHECKLIST.md](LAUNCH_CHECKLIST.md) for commands and manual acceptance.
