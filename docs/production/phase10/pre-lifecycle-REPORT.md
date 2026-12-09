# Phase 10 implementation report

Date: 2026-12-09. **Public beta is BLOCKED, not production-ready.** Safe work is complete for this pre-approval pass. The account lifecycle requires the new schema decision consolidated in [APPROVAL_PROPOSAL.md](APPROVAL_PROPOSAL.md). No new migration was written to Alembic discovery or applied; no dependency was installed.

## Implemented

- Explicit development/testing/production environments. Controlled email is testing-only; production rejects offline demo/nonmatching CORS and deliberately refuses startup until the lifecycle implementation and real delivery configuration exist. Existing SaaS authentication, secure-cookie/origin checks and loopback-local separation remain.
- Provider-independent email message/protocol and bounded, thread-safe in-memory outbox. Sensitive address/action URL fields have no printable dataclass representation. This is a tested boundary, not functional verification/recovery delivery.
- Fixed PostgreSQL engine construction: connect_timeout and statement_timeout are now direct driver connect_args rather than an invalid nested connect_args object. Added bounded five-connection/no-overflow pool, checkout timeout and recycle. Verified arguments with a unit test; actual PostgreSQL remains blocked.
- Readiness executes SELECT 1 and checks the SaaS schema, returning sanitized 503 on failure.
- Pure ASGI request telemetry generates correlation IDs, logs route templates/status/duration, sanitizes unexpected failures, and never serializes request bodies, headers, actual query/path values or exception messages. Added quota/capacity, provider outcome and durable operation-settlement events; transport logging suppressed. Legacy diagnostics remain separate sanitized text.
- Separate beta Dockerfiles/Compose/Nginx configuration: non-root, private API, read-only roots, bounded tmpfs/PIDs/CPU/RAM, same-origin assets/API, request/proxy limits, no raw access logs, health/readiness and persistent data volume. Compose syntax passed; runtime is unverified. Existing development Compose remains unchanged. No images pulled/built.
- External-AI consent now explicitly describes sending the question plus bounded redacted evidence, imperfect redaction, provider retention terms, local alternative and per-question scope. No workspace/PDF redesign.
- Reproducible isolated fixture-capacity script, actual machine-readable measurements, operator/deployment/cost/privacy/terms/acceptance documents. No billing, paid resources or live provider integration.

## Verification

| Check | Result |
| --- | --- |
| Focused production + SaaS tests | 51 passed, five dependency warnings, 38.83 seconds |
| Complete backend suite once after final backend changes | 340 passed, five existing dependency warnings, 60.32 seconds |
| Ruff app/tests/migrations/scripts | PASS |
| Prettier / TypeScript | PASS after formatting the disclosure |
| Vite production build | PASS, 1,580 modules; JS 360.94 kB /108.47 kB gzip; CSS 66.15 kB /15.08 kB gzip |
| Isolated migration tests | Existing approved 0002 fresh/copy preservation tests passed within suite; no 0003 applied |
| Compose syntax | PASS, --env-file explicit placeholder example, config --quiet exit 0 |
| Docker runtime | BLOCKED: daemon pipe absent; config file access warning; no retry/elevation/build |
| PostgreSQL | BLOCKED: bounded local TCP probe timed out; no database execution |
| Browser | Login page observed on isolated server. User physical Escape stopped computer use during handle entry. No subsequent UI interaction; other flows NOT VERIFIED |
| Preservation | Both original DB checksums/IDs unchanged; eight saved analyses and all 41 inventoried research/Phase 9 files unchanged |

Backend log: `backend/.test-tmp/phase10-final-pytest.log`. Nine new parametrized tests are in `backend/tests/test_production_foundation.py`: production/test email gates, bounded/non-printable outbox, PostgreSQL argument construction, correlation/error/request-data sanitization and actual-readiness failure handling. These supplement, not replace, the 42 Phase 9 SaaS cases.

## Capacity findings

Bounded in-process SQLite fixture bursts completed at 1/5/10/20 users. At 20: history P95 422.9ms, source 480.6ms, lexical Q&A 1482.1ms, usage 446.2ms. Authentication: 3 accepted/17 bounded 429; analysis: 12 completed/8 capacity 503 across the burst. No unexpected 5xx. 32/32 mock vectors indexed per cohort. Whole harness peak working set 231.5MiB; process CPU 51.11s over 31.32s wall, including account setup/cleanup. No real model loaded. This is not evidence that 20 production users or real inference are supported. See [CAPACITY.md](CAPACITY.md) and [capacity-results.json](capacity-results.json).

Recommend a small invitation pilot only after blockers clear; proposed five-active-user operational cap, unchanged global admission, lower Free-beta quotas and external AI off. Recommendations are not automatically applied or promoted into capacity guarantees.

## Pending approval / remaining blockers

The exact proposal adds users email/verification/credential-version/deletion marker, one hashed single-use action-token table, and nullable/anonymizable usage ownership. It defines verified signup, reset/change session revocation, durable account deletion and minimal UI with a test outbox. Approval is requested only for implementation and isolated migration testing; originals, live email, external services and deployment remain excluded.

Other blockers: real email provider/sender/reputation, complete browser/security review, actual PostgreSQL/container/TLS/proxy tests, pinned image review, real ONNX/full-size/sustained load, tested backup/restore and deletion reapplication, operational retention/cleanup, reviewed operator privacy/terms and incident response. No automatic source TTL or account deletion is claimed. No current dollar/month cost or live answer-accuracy result is invented.

## Files changed this pass

- Backend: `backend/app/core/config.py`, new `backend/app/core/observability.py`, `backend/app/database.py`, `backend/app/main.py`, `backend/app/saas/auth.py`, new `backend/app/saas/email_delivery.py`, `backend/app/saas/usage.py`, `backend/app/services/rag.py`.
- Tests/script: new `backend/tests/test_production_foundation.py`, `backend/scripts/phase10_capacity.py`.
- Packaging: new `backend/Dockerfile.beta`, `backend/.dockerignore`, `frontend/Dockerfile.beta`, `frontend/nginx.beta.conf`, `frontend/.dockerignore`, `deploy/beta/compose.yaml`.
- Frontend: `frontend/src/App.tsx` consent only, generated `frontend/tsconfig.tsbuildinfo`.
- This documentation directory and temporary isolated fixtures/logs under `backend/.test-tmp/`. Existing dirty/untracked work retained. Phase 6/7/8 research and Phase 9 docs untouched. No staging/commits/pushes/resets/cleaning.

## Reproduce / operate

[DEPLOYMENT.md](DEPLOYMENT.md): exact PowerShell local SaaS/frontend startup, Docker rehearsal and isolated PostgreSQL commands. [OPERATIONS.md](OPERATIONS.md): logs, readiness, backups, restore and troubleshooting. [COST_MODEL.md](COST_MODEL.md): cost drivers/unknowns, beta quota proposal and email options. [LAUNCH_CHECKLIST.md](LAUNCH_CHECKLIST.md): explicit release statuses and outstanding manual acceptance. Privacy/terms drafts require qualified review and actual operator/hosting/jurisdiction values before publication.
