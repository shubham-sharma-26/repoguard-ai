# Public beta launch checklist ? final Phase 10 lifecycle

**Release decision: BLOCKED.** Automated checks do not establish production deployment or browser readiness.

| Criterion | Status | Evidence / remaining action |
| --- | --- | --- |
| Backend regression suite | PASS | 365 passed, five existing dependency warnings, 87.35s; final lifecycle log |
| Lifecycle token/session/race/deletion tests | PASS | 25 new cases, included in full suite; invalid/expired/replay/concurrent consumption, reset/login races, cancellation and restart |
| Ruff / Prettier / TypeScript / build | PASS | Final-source checks completed; 1,581 modules, JS 371.20kB /110.95kB gzip |
| 0003 SQLite fresh/copied/populated upgrade | PASS | Isolated databases only; legacy records unchanged/unassigned, usage parent links preserved |
| Failed-migration rollback / FK enforcement | PASS | Explicit transaction and controlled DDL failure test |
| Cross-user source/vector/deletion isolation | PASS | Second user's records and indexed vectors survive account deletion |
| Original DBs/eight analyses/research | PASS | lifecycle-preservation.json; original hashes/IDs and 45 union-manifest files unchanged |
| Testing email adapter / token secrecy | PASS | No live delivery, no public outbox endpoint, no token in response/log tests |
| Unverified resource admission | PASS | Backend route and transactional usage checks |
| Production fail-closed behavior | PASS | Startup requires configured authenticated SMTP plus SaaS/HTTPS/cookie/origin checks; see ../SMTP_EMAIL.md |
| Production email/sender delivery | IMPLEMENTED / LIVE UNVERIFIED | SMTP adapter and tests added; provider credentials, verified sender/domain and actual inbox acceptance still required |
| Lifecycle UI/manual browser acceptance | NOT VERIFIED | Headless Playwright absent; no desktop interaction this continuation |
| PostgreSQL runtime/migrations/concurrent quotas | BLOCKED | Prior bounded probe unavailable; no repeated infrastructure audit |
| Docker runtime/model packaging | BLOCKED | Prior daemon unavailable; syntax-only evidence unchanged |
| HTTPS/proxy/cookies/CSRF staging | NOT VERIFIED | Actual deployment checks still required |
| Sustained real-model/full-repository capacity | NOT VERIFIED | Previous fixture measurements unchanged, not production capacity proof |
| Pending account cleanup | PASS | Startup/explicit maintenance recovery tested; no scheduler or forced native termination |
| Backup restore/deletion reapplication | NOT VERIFIED | Operating procedure drafted, restore drill not executed |
| Retention/operator identity/privacy/terms | BLOCKED | Reviewed periods, jurisdiction, operator and enforced procedures required |
| External AI/email/OAuth/public deployment in this pass | PASS | None performed; no new dependencies or original migrations |
| Capacity/research preservation | PASS | No experiments rerun or outputs overwritten |

## Concise manual browser acceptance (isolated test accounts/database only)

1. Register two disposable accounts; check generic duplicate acknowledgements and login/logout/expiry. Both start unverified. Analysis, source, Q&A and indexing must remain inaccessible until verification.
2. Using the controlled in-memory test adapter through an operator test harness (never a public outbox endpoint), open verification/reset fragment links. Verify the fragment is cleared immediately, no token enters query strings/storage/console, and expired/used/invalid links show a useful error.
3. Verify each account; refresh status and confirm separate histories. Try direct foreign detail/source/export/index/delete URLs: access must fail. Switching/logging out must not reveal stale account results.
4. Request recovery for known and unknown addresses; confirm identical acknowledgement. Reset once, reject replay, verify every old session is invalid and only the new password signs in. Change password from settings with current-password confirmation; all sessions must end.
5. Delete one account using password and exact typed confirmation during indexing. Access must end immediately; show pending cleanup honestly. Run startup/maintenance after work stops, confirm source/vectors/account removed and second account unaffected. Backup deletion remains an operator process.
6. Check mobile/desktop widths, keyboard focus trap/restore in settings, labels, password paste, loading/disabled states and success/errors. Inspect console/network without recording secrets. Index start/progress/cancel/resume and quota handling remain required focused workspace checks; no full UI/PDF audit.

Use no real passwords, external mail/AI or original history. Do not bypass TLS/auth controls. Headless browser checks can be added later only with an approved available tool/dependency; no installation was performed here.
