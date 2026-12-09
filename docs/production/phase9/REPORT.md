# Phase 9 — SaaS foundation implementation

2026-12-09. The approved foundation is implemented and automated checks pass. Public deployment remains blocked by the operational and product requirements below. No public deployment was performed.

## Verification

| Check | Status | Actual result |
| --- | --- | --- |
| Complete backend suite after final source changes | PASS | 331 passed, five dependency deprecation warnings, 55.85 seconds |
| New SaaS regression coverage | PASS | 42 test cases including parametrizations, included in the full run |
| Ruff application/tests/migrations/scripts | PASS | All checks passed |
| Prettier and TypeScript | PASS | Frontend source formatted; `tsc -b` passed |
| Frontend production build | PASS | Vite, 1,580 modules; JS 360.80 kB / 108.40 kB gzip; CSS 66.15 kB / 15.08 kB gzip |
| Two-user isolation, session lifecycle, CSRF, quotas and deletion | PASS | Controlled API/database tests, mocked providers |
| Fresh/copy migration | PASS | Isolated databases only; eight copied legacy payloads preserved and unassigned |
| Original data and research | PASS | Both original database hashes, IDs and migration states unchanged; all 29 recorded research/benchmark hashes unchanged |
| Browser | PARTIAL | Chromium login screen observed; user Escape stopped further interaction |
| PostgreSQL, Docker and production HTTPS | NOT VERIFIED | No deployment or repeated infrastructure probes |

Backend log: `backend/.test-tmp/phase9-final-pytest.log`. The five warnings concern existing Starlette, Bandit and Python AST dependencies; no warning was suppressed. Browser registration/login/logout, indexing, mobile usability and console checks were not completed. The observed screen preceded a final scoped button/password-hint presentation correction; automated frontend checks passed afterward, but that correction was not visually rechecked.

Preservation evidence: [implementation-preservation.json](implementation-preservation.json). Originals were not stamped or migrated; their original schema remains intact. Nullable ownership applies only to new/migrated isolated SaaS databases. The previous report is archived as [REPORT-approval-pass.md](REPORT-approval-pass.md). Assessment, proposed SQL/entitlements and original test plan are historical approval artifacts. The previous memory experiment was not repeated and is not a measurement of this implementation's capacity.

## Authentication

Approved packages installed: `argon2-cffi==25.1.0` and `argon2-cffi-bindings==25.1.0`; no unrelated upgrades. Argon2id uses 64 MiB memory, three iterations, parallelism four. At most two concurrent password operations, without an unbounded queue.

Sessions and CSRF tokens use cryptographically random 32-byte secrets; only SHA-256 digests are stored. Production session cookies use `__Host-`, Secure, HttpOnly, Path `/`, no Domain, SameSite=Lax. A separate readable, session-bound CSRF cookie must match the request header; unsafe requests enforce exact Origin and fetch metadata. Login/registration are protected too. Tokens never enter URLs, localStorage or usage logs.

Defaults: server-enforced 12-hour absolute and 30-minute idle expiry. Login rotates the current session; logout and disabled-user handling revoke sessions; session count is bounded. Registration returns the same generic 202 for new/existing handles and does not automatically log in. Login uses generic errors and a dummy hash for unknown handles. Bounded IP/handle request limits reduce enumeration and brute force; they do not replace edge abuse protection.

No email, OAuth or payment service was introduced. Initial accounts use handles, not email addresses. Future external identities can map to stable user IDs; GitHub OAuth is not presented as implemented.

## Ownership and database

Four tables: `users`, `auth_sessions`, `usage_operations`, `quota_counters`. Existing `analysis_runs` gains nullable account `user_id`, deletion marker and ownership index. Existing GitHub repository `owner` retains its meaning.

Server-authenticated ownership scopes SQL history before limits and every snapshot loader. Protected operations include analysis creation/detail, files/source, findings, Q&A, intelligence report, Markdown/JSON exports, indexing start/status/cancel and deletion. Change impact and citation navigation consume the same authorized snapshot/source data. Foreign and unassigned legacy records return 404. Anonymous SaaS requests return 401. Health/readiness and authentication bootstrap remain deliberately public.

Revision `0002_saas_foundation` is forward-only to avoid destructive account-data rollback. The preparation utility refuses existing targets and both original database paths. For an untracked legacy copy, it checks schema equivalence against 0001 before stamping the copy and upgrading. Drift stops the operation. Legacy records stay unassigned; transfer requires a separate approved identity/ownership policy.

SaaS startup requires a dedicated migrated database. Production rejects local anonymous mode, insecure cookies and non-HTTPS origin. Local mode remains explicitly labelled, loopback-only and rejects forwarded/proxied requests. It does not create SaaS tables or change the original schema; it refuses account databases.

## Quotas, usage and bounded execution

Versioned entitlements live in `backend/app/saas/entitlements.json`. Free and Pro are entitlement definitions, with no billing/self-service paid activation. Team is disabled/reserved.

| Daily UTC entitlement | Free | Pro |
| --- | --- | --- |
| Analysis attempts | 3 | 15 |
| Questions | 20 | 100 |
| Generation attempts | 5 | 25 |
| New indexed chunks | 1,000 | 5,000 |
| Index attempts | 5 | 25 |
| Stored analyses (not daily) | 5 | 50 |

Per-user active analysis, Q&A and indexing limits are one each; global limits are two, four and one respectively. Global generation attempts: 100/day. Operators may supply a validated bounded policy file.

SQLite immediate transactions and conditional counters prevent concurrent quota bypass. PostgreSQL-oriented locks exist but were not verified on a live PostgreSQL server. Unique per-user operation keys prevent duplicate accounting/re-execution when retries reuse the same key; duplicate requests inspect usage/history rather than replaying stored prompts/responses.

Durable records distinguish attempts, reservations, completion, failure, cancellation and fallback. No source or prompt content is stored in usage. Actual provider/model/token metadata is recorded only when returned; unknown tokens stay null. Late provider completion is distinguished from an answer actually delivered after local fallback. No costs are fabricated.

Core analysis uses a bounded two-thread executor off the main asynchronous loop. Hashing, Q&A, indexing and native inference have bounded admission. HTTP timeout/cancellation does not prematurely release a still-running native slot. Existing SSRF, transport, archive, extraction and context bounds remain; new request/deadline limits provide predictable rejection.

Index batches persist operation receipts, allowing validated snapshot/model/owner recovery without charging a completed batch twice. Unused reservations are released on failure. A process lease prevents concurrent SaaS instances in the supported single-instance topology; it is not a multi-host guarantee. Native indexing cancellation remains cooperative between batches.

## Frontend and privacy

Added a same-origin auth boundary, premium login/registration forms, authenticated menu, logout, actual usage/reservation indicators, owned history, deletion and pending-cleanup retry. Requests use cookies/CSRF/idempotency keys. Authentication changes abort old requests and prevent stale account data rendering. Existing workspace/report design is retained.

External AI defaults off, and SaaS requires both operator enablement and explicit per-question consent. No live provider requests were made. SaaS ingestion ignores legacy GitHub tokens and uses public anonymous metadata, preventing inherited private-repository permissions. Private ingestion remains unsupported.

Repository content remains untrusted. Snapshot/citation/claim validation is retained; it does not prove semantic entailment or solve prompt injection. Retrieved content cannot grant ownership or tool permissions.

Deletion tombstones immediately, hiding reads, cancels indexing and purges stored source/vectors when safe. Active work can return 202 pending cleanup; an explicit account-menu retry completes cleanup afterward. Source-free usage remains with nullable analysis reference. Automatic garbage collection, backup erasure and account deletion are not implemented.

## Regression coverage

`backend/tests/test_saas.py`: 42 cases covering two-user protected endpoints, no legacy access, server-derived ownership, hashes/cookie flags/session rotation/revocation/expiry/disabled accounts, generic authentication failures, CSRF, six-thread quota contention, idempotent settlement, analysis/native deadlines, index partial receipts/repair/resume/cancel/recovery/model-owner isolation, pending deletion, provider/fallback/late token receipts, local demo compatibility, no inherited private GitHub token, migration drift rejection, foreign keys and preservation of eight copied analyses. Providers and embedding models use controlled fixtures or mocks.

## Files changed in this implementation

Git status also includes preserved work from previous phases; it is not the Phase 9 change list.

- New `backend/app/saas/`: `__init__.py`, `api.py`, `auth.py`, `bounded.py`, `context.py`, `entitlements.json`, `indexing.py`, `jobs.py`, `models.py`, `usage.py`.
- Backend integration: `backend/app/core/config.py`, `backend/app/database.py`, `backend/app/main.py`, `backend/app/schemas.py`, `backend/app/services/analyzer.py`, `backend/app/services/rag.py`, `backend/app/services/local_embeddings.py`, `backend/app/services/semantic_indexing.py`.
- Migration/packaging: `backend/migrations/env.py`, new `backend/migrations/versions/0002_saas_foundation.py`, new `backend/scripts/prepare_saas_database.py`, `backend/requirements.txt`, `backend/Dockerfile`, `.gitignore`.
- Tests: new `backend/tests/test_saas.py`.
- Frontend: new `frontend/src/auth.tsx`, `frontend/src/auth.css`; updated `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/types.ts`, generated `frontend/tsconfig.tsbuildinfo`.
- Documentation: this report, `OPERATIONS.md`, `implementation-preservation.json`, `verification.json`, archived approval-pass report.
- Temporary controlled fixtures/databases/logs are under `backend/.test-tmp/`, not deployment assets. No models downloaded, files staged or commits created.

## Public deployment blockers

1. Complete browser auth/account-switching, indexing, deletion, quota, keyboard/mobile and console verification. Escape ended this pass; these workflows are not visually verified.
2. Decide verified recovery/password reset, email verification and account deletion before public account use. No email is collected/sent. Paid activation, OAuth and team collaboration remain future work.
3. Dedicated migrated database/private durable source-vector storage, ACL/encryption, backups/restore, retention and deletion policies. Original data must not be publicly served or assigned automatically.
4. HTTPS, HSTS, correct trusted-proxy handling, firewall and connection/header/body/read limits plus edge abuse controls. Use one process/instance. Multi-host quotas/recovery require reviewed distributed coordination.
5. PostgreSQL/pgvector, container execution, production cookies/TLS, load/capacity and long-excerpt memory behavior remain unverified. Test duration and the older memory probe are not capacity evidence.
6. Native work can outlive cancellation; shutdown waits for it. A hung call may occupy admission and pending deletion until controlled process recovery. Hard termination/process isolation is not implemented.
7. Anonymous GitHub API capacity is limited; a public-only credential strategy requires separate review. No live ingestion was repeated this phase.
8. Independent security/abuse testing and recovery exercises remain necessary. No complete prompt-injection or DoS prevention is claimed.

Exact startup, isolated migration, verification and indexing commands: [OPERATIONS.md](OPERATIONS.md). No additional approval is needed for the completed scope. Public deployment, original-data transfer, external services and further dependencies remain outside this approval.
