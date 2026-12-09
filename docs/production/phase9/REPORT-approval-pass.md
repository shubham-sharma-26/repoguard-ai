# Phase 9 approval-pass report

**Public multi-user SaaS is not implemented or ready for deployment.** The focused assessment is complete; a material dependency/authentication/schema approval is required before implementing the security boundary.

## Implemented and tested

- Added `backend/scripts/measure_index_memory.py`, a bounded offline Windows process-memory probe. Actual run: existing pinned BGE ONNX model, batch four, 32 one-line trusted JS chunks; 32/32 vectors complete, 0.866 s indexing after 2.284 s model load. Sampled working-set peak 223.7 MiB; private-byte peak 550.2 MiB. Process-wide figures with 14 samples, not a SaaS capacity estimate. No database, repository code execution, network provider call or model download.
- Ruff across application, tests, migrations and scripts: PASS. New script compilation: PASS.
- Preservation: both original SQLite checksums and all original IDs unchanged; eight backend saved analyses preserved. All 29 pre-existing research/benchmark artifacts hashed for this pass remain unchanged.

## Proposed, not applied

See [assessment and concrete implementation proposal](ASSESSMENT_AND_PROPOSAL.md), [schema proposal](schema.proposed.sql), [inactive plan caps](entitlements.proposed.json) and [implementation acceptance tests](TEST_PLAN.md).

- Argon2id password accounts using `argon2-cffi==25.1.0` and pinned bindings `argon2-cffi-bindings==25.1.0`; no core package upgrades. Python 3.13 support is published but installation compatibility has not been tested. No dependency installed.
- Revocable opaque database sessions, Secure/HttpOnly host cookies, server expiry and CSRF controls. GitHub sign-in is future work requiring a separate OAuth/client proposal; no external service or credentials required now.
- Four new tables (users, auth_sessions, usage_operations, quota_counters); nullable account ownership and deletion marker on existing analysis records. No migration written into Alembic discovery or applied anywhere. `schema.proposed.sql` is review-only.
- One backend ownership predicate for every snapshot operation and scoped history; owner ID always from the authenticated session. Existing GitHub `owner` remains unchanged.
- Atomic quota reservations, idempotent source-free operation accounting, true provider/token metadata, bounded per-user/global admission and deletion fencing/cleanup.
- Minimal existing-shell auth/menu/quota integration; no UI changes made yet.

## Blockers and limits

1. User approval required by Phase 9 Task 1 before installing dependencies or applying database migrations, including isolated migration tests. Recommended scope: implement the proposed design and migrate/test only new isolated databases and copies, never originals.
2. Authentication, two-user isolation, quota, usage, deletion, session security and frontend auth tests: NOT IMPLEMENTED / NOT VERIFIED. Existing local anonymous behavior remains; current application must not be published as multi-user SaaS.
3. Legacy original database has no Alembic version table. Exact schema equivalence must be verified before stamping an isolated copy. No automatic assignment to new accounts, no original stamp/upgrade/claim authorized.
4. Docker daemon probe failed: engine pipe unavailable. PostgreSQL and Docker deployment behavior NOT VERIFIED. No repeated infrastructure probes.
5. Full backend suite and frontend checks are deferred to the approved implementation's final changes; not repeated as a general baseline audit in this approval pass. No new auth/index browser UI exists to verify yet; Phase 8 browser verification remains outstanding.
6. Native inference remains cooperatively cancellable between batches; hard termination/process isolation not implemented. No public concurrency capacity, long-excerpt memory guarantee, complete prompt-injection protection, account recovery, private repository support or billing claimed.
7. Public deployment still requires secure hosting, schema/auth readiness, cookie/CSRF tests, durable storage, model/config packaging, external-processing consent and retention/recovery decisions. Existing Docker image omits the Ruff policy pyproject file, which must be packaged before release.

## Files changed this pass

Only one new engineering utility and the requested documentation directory:

- `backend/scripts/measure_index_memory.py`
- `docs/production/phase9/REPORT.md`
- `docs/production/phase9/ASSESSMENT_AND_PROPOSAL.md`
- `docs/production/phase9/schema.proposed.sql`
- `docs/production/phase9/entitlements.proposed.json`
- `docs/production/phase9/TEST_PLAN.md`
- `docs/production/phase9/memory-measurement.json`
- `docs/production/phase9/preservation-before.json`
- `docs/production/phase9/preservation-verification.json`

Generated vectors are isolated under `backend/.test-tmp/phase9-memory-1`, outside Git source scope. Existing modified/untracked files, source behavior, .env, original databases and research results were preserved. No source-code authentication or ownership fixes were applied piecemeal.

## Reproduction / startup

Exact current local-only startup, memory measurement, lint and post-implementation verification commands are in [the proposal](ASSESSMENT_AND_PROPOSAL.md#commands). No public SaaS startup or migration command is represented as ready. Do not expose the current anonymous local API to the Internet.

## Approval requested

Approve the two pinned packages, password/opaque-session architecture, and the proposed schema implementation with migration testing limited to isolated/new database copies. Original database migrations, legacy claiming, public deployment, external AI/OAuth calls, payments and private repository access remain outside that approval scope.
