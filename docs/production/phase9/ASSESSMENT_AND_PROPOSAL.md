# Phase 9: secure multi-user SaaS foundation ? approval proposal

Date: 2026-12-09. Status: **assessment and design prepared; authentication/ownership implementation awaits approval**. This document is not a claim that the current application is safe for public multi-user operation.

## Findings and minimum implementation plan

The existing application is a local single-user workspace. No authentication or session middleware exists. `analysis_runs.owner` stores the GitHub repository owner, not the signed-in user. `list_analyses` reads global history; `get_analysis` loads solely by analysis ID. Every existing resource endpoint calls this unscoped loader. UUID secrecy, CORS and TrustedHost middleware do not establish authorization. No delete endpoint or attributable usage/quota ledger exists. Indexing has one local worker/file lease but no user fairness or usage accounting. GitHub transport and archive security are useful controls to retain, not substitutes for authorization.

| Stage | Concrete change | Approval/status |
|---|---|---|
| 1 | Approve password/session architecture and two pinned packages | Required before installation |
| 2 | Add accounts, sessions, operation ledger, quota counters and nullable analysis ownership/deletion marker | Proposed; no migration applied |
| 3 | Central authenticated user + ownership loader, scoped history and all mutating operations | Blocked on approved account/schema design |
| 4 | Atomic admission, bounded per-user/global work and durable usage settlement | Proposed; no runtime enforcement added |
| 5 | Minimal login/register/menu/usage UI in the existing shell | Proposed; no frontend changes |
| 6 | Isolated upgrade, two-user adversarial tests, full suite once after final changes, browser check | Not run; implementation gate |

No runtime authentication switch, placeholder login page or partial ownership filter was added: partial enforcement would leave unprotected routes and create a misleading SaaS security boundary. The safe independent change in this pass is a reproducible offline memory probe. No core dependency upgrades, original database writes or external AI requests occurred.

## Authentication decision requested

Recommend **local password accounts with Argon2id and database-backed opaque sessions** for this phase. Registration uses an ASCII normalized handle (3?32 characters), not an unverified email address. This needs no live external identity provider. GitHub login is a suitable public-product follow-up; account recovery and verification requirements must be resolved before public password-account launch.

Proposed package additions (not installed):

```
argon2-cffi==25.1.0
argon2-cffi-bindings==25.1.0
```

Use the high-level `argon2.PasswordHasher`; the second pin fixes its compiled binding dependency. Installed CFFI 2.1.1 and pycparser 3.11 should remain unchanged. After approval, inspect a binary-only resolver dry run and artifact hashes before installation; stop if it proposes other upgrades, lacks a compatible wheel or finds a security advisory requiring a different approved version. Published metadata advertises Python 3.13 support; installation/ABI compatibility is not yet tested. No JWT library, Authlib, Redis or authentication SaaS is needed for this proposed step. No custom password hash, cipher or token-signing algorithm.

Use Argon2id through the library, starting with its documented 64 MiB / time-cost 3 / parallelism 4 profile, subject to measured hash latency and a global two-hash limit. Password length 15?128 characters, UTF-8 byte bound before hashing, no silent truncation or Unicode normalization; allow password managers and paste. Rehash on successful login when policy changes. Unknown handles use a library-generated dummy hash and the same generic login failure. Rate-limit before hashing, including registration. Never log request bodies, password hashes or account-lookup-specific login errors. Registration handle availability remains observable unless a separate verification channel is introduced; document this rather than pretending username enumeration is eliminated.

Create a new 256-bit random opaque session token on successful registration/login using the standard library CSPRNG. Store only its SHA-256 digest, user FK, CSRF token digest and UTC creation/last-seen/absolute-expiry timestamps. This is hashing high-entropy tokens, not hashing passwords. Send the session only in `__Host-repoguard_session`, Secure, HttpOnly, Path=/, no Domain, SameSite=Lax, under same-origin HTTPS. No browser localStorage bearer token and no token in URLs. Revoke the old session on login/session replacement; logout is authenticated POST and deletes the session. Absolute expiry 12 hours and idle expiry 30 minutes enforced on the server; disabled accounts revoke sessions. Limit sessions per account. Store last-seen in throttled writes while always checking actual server expiry.

For authenticated unsafe methods require a random per-session CSRF token: a separate Secure host-only readable CSRF cookie, its digest in the session row, and an `X-CSRF-Token` header checked using constant-time comparison. Login/register accept JSON only and require exact trusted Origin; check Fetch Metadata when present. Authenticated unsafe operations additionally require Origin and the session-bound CSRF check. Do not rely on SameSite alone. Reject missing/null/untrusted Origin for these browser endpoints. Tests must cover login CSRF, logout CSRF and forged same-site subdomain requests. Production cookie restrictions cannot be turned off by request input. Explicit loopback-only development cookie configuration must never be accepted by SaaS deployment settings.

Proposed auth API: POST `/api/auth/register`, POST `/api/auth/login`, POST `/api/auth/logout`, GET `/api/auth/me`; no client-supplied plan or ownership ID. Responses exclude hashes/session tokens. Return generic 401 for invalid/expired sessions, 403 for CSRF, 409 for unavailable handle and 429 for throttling. Authenticated user includes handle and effective plan; usage has its own scoped endpoint. `Cache-Control: no-store` on auth and all user data responses, including exports.

GitHub OAuth evaluation: later authorization-code flow with PKCE/state, a reviewed maintained OAuth client and server-side token exchange. No `repo` permission for sign-in. Stable GitHub numeric subject, not mutable username/email, becomes an external identity mapping. Never auto-link accounts using unverified email/name. Discard provider tokens after identity retrieval when ongoing GitHub API access is unnecessary; do not put provider tokens in browser storage. A separate dependency/application-registration proposal is required before implementation. Private repository ingestion stays rejected regardless of sign-in provider.

## Schema and migration proposal

Review `schema.proposed.sql`. It is intentionally outside Alembic discovery and has not been executed.

Four new tables:

- `users`: account ID, normalized handle, Argon2 hash, active status, server-controlled plan code, creation time.
- `auth_sessions`: digested opaque token/CSRF token, account FK and expiry/activity timestamps.
- `usage_operations`: user/resource identity, kind, idempotency digest, lifecycle, provider/model, actual optional tokens, completed/reserved units, timings and sanitized error category. Never prompts/source.
- `quota_counters`: scope/metric/UTC period, consumed and reserved units, unique scope key. No unnecessary price/subscription tables.

Add `analysis_runs.user_id` (nullable FK; NULL means unclaimed legacy), `deleted_at` and `(user_id, analyzed_at)` index. Keep `owner` and existing payloads unchanged. New API-created analyses always use the authenticated account ID supplied by the server. Plan entitlements live in validated versioned operator configuration; `users.plan_code` selects them. `team` is reserved/disabled, no team entity or collaboration yet. Users cannot promote themselves.

Recommended Alembic revision: `0002_saas_foundation`, down-revision `0001_analysis_runs`, only after approval. Use SQLite-compatible types and migration batching where required. Enable SQLite foreign keys on every application/test connection; use restrictive user deletion semantics and explicit account-retention decisions. New-table constraints and scoped indexes must be reviewed on both dialects. No runtime `create_all()` to replace production migrations: SaaS startup verifies the expected Alembic revision and fails closed if missing. Existing auto-create local behavior may remain only in an explicit local mode, never as a SaaS bypass.

The original database has eight records and **no `alembic_version` table**. Do not blindly run `upgrade head` against its pre-existing tables or stamp it based only on a table name. Before stamping any isolated copy, compare exact columns, nullability, indexes and constraints against revision 0001. If drift exists, stop and prepare an explicit reconciliation. Only a schema-equivalent copied database can be stamped 0001 then upgraded. Dry-run SQL compilation alone does not prove migration preservation.

Approval scope requested: write the migration and apply it only to newly created isolated databases and copied legacy snapshots; never apply it to either original database. Verify all eight IDs and payload hashes, row counts and repository-owner values; all eight `user_id` values must remain NULL. Test a fresh empty upgrade too, foreign-key enforcement and duplicate/invalid account constraints. SQLite tests do not establish PostgreSQL compatibility. Original database migration/claiming remains a separate explicit approval.

Legacy access: local mode continues using the untouched original local workspace; SaaS mode excludes `user_id IS NULL` from history and returns 404 for legacy IDs. No claim-by-ID API. Future explicit operator-assisted import verifies the intended recipient, previews exact IDs and transfers or copies only the named records transactionally with an audit record; operator backup and user approval precede it. Do not assign all legacy history to the first registered account. The safer initial public deployment uses a fresh dedicated database with no legacy import.

## Authorization boundaries

Use a synchronous FastAPI dependency for session lookup and a central `require_owned_analysis(current_user, analysis_id)` storage query with `WHERE id=:id AND user_id=:authenticated_id AND deleted_at IS NULL`. Authenticate before expensive JSON decoding/profile construction. Every service receives this authorized snapshot, not an arbitrary client ID. No public endpoint may call the old unscoped loader in SaaS mode. Return indistinguishable 404 for another user's, legacy, deleted or nonexistent record. No ownership decisions from request bodies, GitHub owner names, headers or frontend state.

| Operation | Backend rule |
|---|---|
| Create analysis | Auth + CSRF + atomic admission; bind server account before persist |
| History | SQL filter authenticated user before ORDER/LIMIT; no post-filtered global list |
| Detail, files, file-content, findings | Owned snapshot before path/range validation |
| Intelligence report, architecture/change-impact evidence | Owned snapshot before canonical builder; existing citation checks retained |
| Markdown/JSON links and exports | Same owned loader; cookie auth works with anchors, no URL bearer tokens; no-store |
| Q&A | Owned snapshot before vector lookup, retrieval, generation or usage attribution |
| Index start/status/cancel | Owned snapshot first; one user cannot cancel another job; scoped operation metadata |
| Delete | Auth + CSRF + ownership + deletion fence; other-user IDs return 404 |
| Usage/operation status | Current user only; no client account selector |
| Offline demo | Only an explicit public immutable sample; local generation, no chargeable provider access or write/index operations |
| Health/readiness | Minimal public operational status; administrative docs/metrics protected or disabled |

The sidecar identity already includes snapshot ID/commit/model. Keep those checks, add the authorized principal to new job metadata and validate it at every control boundary. Metadata alone is not authorization. Scope pgvector through the owned snapshot before querying, retain snapshot/model filters, and never share raw cached user results by repository URL. No cross-user source/vector reuse in this phase.

## Admission, quotas and usage accounting

`entitlements.proposed.json` is a non-loaded review artifact with Free/Pro caps and Team disabled. Values are initial configurable safeguards, not measured capacity or prices. External generation is globally disabled by default until an operator enables it; no provider calls are authorized for verification. Retain existing 30 MB archive response bound, 25 MB accepted source, 2,500 files, 500 KB/file, 2,000 chunks, 16 KiB request body, 1,000-character question, source citation validation, redirect/DNS/IP/TLS/archive controls and trusted scanner configuration. Retain public-only metadata rejection.

Initial single-ASGI-worker deployment: global two analysis operations, one local index job, four Q&A requests, two password hashes; one expensive operation per category per account. Bounded executors offload blocking parsing/scanners/database work from the asynchronous request loop. No unbounded queue: 429 per-user quota/rate limit, 503 global capacity with Retry-After, 409 same-resource conflict. Existing indexing busy responses may stay 409 with a clear typed error. Lock availability must not leak another user's snapshot or identity. Short-window account and IP throttles apply before expensive work; use trusted peer IP only, no arbitrary forwarded header. Bounded expiring in-process buckets suffice only for the explicit single-worker deployment; edge throttling and multi-process coordination are public scale-up requirements.

Atomic accounting proposal:

1. Begin a transaction; insert a user/kind/idempotency operation with a uniqueness constraint. Duplicate keys do not start work or consume quota twice. Never accept a user ID in that key as ownership.
2. Initialize counter rows with dialect-supported UPSERT, then conditional UPDATE requiring `consumed + reserved + requested <= entitlement`. Check rowcount, in a stable order across all required metrics; rollback the whole transaction if any limit fails. SQLite BEGIN IMMEDIATE and a short busy timeout; PostgreSQL row locks/conditional updates. No COUNT-then-INSERT race.
3. Commit reservation before starting network/model work. Mark running; record attempted provider immediately before invocation. Keep unknown tokens NULL.
4. Settle in one transaction using a conditional lifecycle transition, so completion/failure/refund cannot happen twice. Attempts count once when admitted; successful completion is a distinct recorded outcome. Release unspent completion-based reservations on failure/cancel, while the attempt/rate budget remains consumed. Reserved and consumed quantities must never become negative.
5. Transport timeout after a paid call can leave `outcome_unknown`: record the attempt, retain appropriate budget, do not blindly retry/refund or label local fallback as provider success. Client retries with the same key return operation status/conflict, never launch another call. No persisted answer/prompt just to replay a response; if the result cannot be safely reconstructed, require an explicit new request/key rather than fabricate a replay.

Operation kinds distinguish analysis attempt/completion, local Q&A request, external generation attempt, embedding batch and deletion. Link suboperations with an opaque server operation ID in a bounded structured field if needed during implementation; no prompt text/fingerprint is necessary for idempotency: a duplicate key never means execute a different prompt. Reuse of a completed key can return only recorded status, not silently process a new body. Actual generation input/output tokens must come from SDK/provider response metadata. Current providers return only text and discard usage metadata, so add an internal generation-result envelope while retaining the existing public Answer fields and mocked string-provider compatibility. Attempted and actual providers, fallback, model, error category and duration are separate fields; NULL is not zero. No infrastructure dollar estimates or invented tokenizer counts.

Embedding admission reserves only missing compatible chunks. Batch operation identity includes authenticated account, snapshot/model and deterministic batch identity. Persist batch results first with operation ID, then settle SQL; a crash between them reconciles the validated durable batch and settles once. File+SQL writes are not an atomic transaction. Never charge an already durable completed batch again on resume. Failure before persistence can require new compute later; record it as an interrupted/failed attempt, not a duplicate successful batch. Both attempt throttles and completion quotas are needed to bound failed/repeated CPU work. Operator/restart reconciliation must distinguish live jobs from interrupted jobs; do not expire leases and start overlapping native inference.

Use whole-analysis soft wall-time and per-stage HTTP/scanner limits, plus a cooperative explicit index deadline. The existing native inference cannot be forcibly cancelled; one in-flight batch may exceed the deadline. Keep its worker slot held until it exits; do not spawn replacements on timeout. No strict CPU/wall-time guarantee is claimed. Hard inference deadlines need separately approved process isolation, not Redis/Celery. Initial launch remains a single process with a persistent local sidecar and no autoscaling until admission/recovery behavior is verified.

## Deletion and privacy

No deletion exists today. Proposed owner-only DELETE first tombstones the analysis transactionally so all reads, exports, Q&A and new indexing immediately deny access; record a user-attributed delete operation. Cancel/fence active work and wait for its in-flight batch. Purge sidecar jobs across recorded model identities using verified application-owned paths, remove PostgreSQL vectors and physically delete the source-bearing analysis payload. Retain only minimal user-attributed usage without source/prompts and set its resource FK NULL on purge. Return 202 while cleanup is pending, not false immediate completion. Resume pending cleanup safely after restart; a hung native call leaves deletion pending and is an operator blocker. New worker writes must check the tombstone/deletion generation, and cleanup cannot race an encoder recreating files.

Define active-store deletion and backup retention separately. Recommend encrypted backups with a documented short expiry and restoring tombstones before serving any restore; no claim of immediate erasure from historical backups. Final retention duration and user-account deletion policy require approval before public deployment. Logs omit query/body/source/session content and sanitize provider errors. Avoid reverse-proxy access logs containing OAuth query codes or sensitive parameters. Database snapshots currently contain full retained source and vectors in plaintext JSON/application-readable storage; encryption at rest, restrictive file permissions, TLS, secret management and backup access controls are deployment requirements.

RAG already labels retrieved repository text as untrusted data, redacts selected secret patterns, bounds source context, validates snapshot citations and checks structured claims. These do not prove entailment or defeat prompt injection. No tool execution is authorized by retrieved content; keep generators without tools or authority to query unrelated snapshots. Current context limits primarily bound selected text; enforce a separate bound on the entire serialized provider request, including derived observations/findings, and configurable output caps without increasing existing 700/900 limits. Redaction is heuristic; source may still contain undetected sensitive text. Show local vs external processing and provider identity before chargeable execution, with explicit user consent to external processing; never automatically enable remote calls on signup. Private ingestion remains rejected even when a server GitHub token is configured.

## Minimal frontend integration proposed

Existing React shell and relative `/api` client remain. Add small login/register routes, a user context/bootstrap (`/auth/me`), handle/plan menu, logout and quota indicators. Use same-origin cookies; only the CSRF value is read by JS. No auth token in local/session storage or URLs. Route guards improve UX but backend ownership remains mandatory. Show clear 401/403/429/capacity messages without discarding useful local errors.

On logout, expiry or account change, unmount user workspace state, clear history/source previews/reports/Q&A, cancel fetches/index polling and discard late responses using an auth-generation key. A late request from user A must not populate user B's screen. Keep login-required export errors understandable. No explorer/chat/report redesign, fake pricing or Team activation. Local legacy UI stays explicitly distinct from the SaaS profile; public deployment has no anonymous legacy-mode fallback.

## Deployment assessment

SQLite remains valid for an initial single-process controlled deployment with enabled foreign keys, short write transactions, atomic quotas, persistent disk and backups. PostgreSQL is preferred before multi-instance operation, but not mandatory for developing this foundation. pgvector remains optional. A local file lease is not a distributed lock; ephemeral serverless filesystems and multi-host autoscaling are unsupported for the current index design.

Docker executable exists, but a single daemon probe failed because the engine pipe was unavailable; PostgreSQL/Docker have not been run or verified. Existing Docker build copies app/migrations but not the trusted Ruff pyproject configuration; packaging this policy is a release prerequisite. Its current compose file is a local-development example, not public secret management. No existing credentials were changed. Production needs TLS at a trusted reverse proxy, exact public host/origin configuration, secure cookies, no-store user data, a non-root runtime, persistent database/sidecar volumes, installed integrity-checked model assets, dependency/image review and tested restore/deletion procedures. Forwarded headers must be trusted only from the actual proxy. Authentication and schema readiness must fail closed. Do not publish the current unauthenticated application.

## Verification and results in this approval pass

Implemented: only `backend/scripts/measure_index_memory.py`, a bounded no-network Windows instrumentation utility, plus this review package. It does not connect to a database or download models. Original application/frontend/authentication behavior is unchanged.

Measured with the existing pinned BGE ONNX model and 32 one-line trusted JS chunks, batch four:

- Model load: 2.284 seconds; separate indexing: 0.866 seconds; 32/32 complete.
- Baseline working set: 45.9 MiB; after load: 220.7 MiB.
- Sampled peak working set: 223.7 MiB; sampled peak private bytes: 550.2 MiB.
- Windows process-wide counters sampled every 50 ms, 14 samples; lifetime peak is separately recorded. Short fixtures and one process do not establish public concurrency capacity or a hard memory bound.
- Raw results: `memory-measurement.json`. This adds a Phase 9 measurement; Phase 8's missing memory measurements and previous research results are not rewritten.

Ruff on app/tests/migrations/scripts: run and record at the end of this pass. No auth, migration, two-user, quota, deletion or browser-security test has run because those features await approval. Full backend suite and frontend TypeScript/Prettier/build are deferred until approved final application changes rather than repeating a baseline audit now. Current baseline remains Phase 8's reported 288 full-suite tests before its final guard plus 10 focused scanner tests. No new browser interfaces exist to smoke-test in this approval pass; Phase 8 browser verification remains outstanding.

## Exact implementation verification plan after approval

`TEST_PLAN.md` enumerates cases and required evidence; none are marked passed pre-implementation. Apply proposed migration only to new isolated databases and read-only backups copied into test workspace. Never use the original database URL in integration tests. Record database/research hashes before and after, preserve all eight legacy records, and require two independent test users across every resource route. Mock all providers and external identity exchange. No live Gemini requests.

Full backend suite once after final source changes; Ruff app/tests/migrations/scripts; TypeScript, Prettier and production build; one bounded browser-host attempt for new auth/index controls; no repeated unavailable service probes. PostgreSQL tests are BLOCKED until a daemon/test database is available and explicitly selected.

## Commands

From repository root, the implemented measurement can be reproduced without schema/dependency changes (use unique output/work names):

```powershell
$runName = Get-Date -Format 'yyyyMMdd-HHmmss'
.\.venv\Scripts\python.exe backend/scripts/measure_index_memory.py --output "docs/production/phase9/memory-$runName.json" --work "backend/.test-tmp/phase9-memory-$runName"
.\.venv\Scripts\python.exe -m ruff check backend/app backend/tests backend/migrations backend/scripts
```

Existing **local-only, unauthenticated** startup remains:

```powershell
$env:RAG_PROVIDER = 'local'
$env:EMBEDDING_PROVIDER = 'local'
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Second terminal at repository root:

```powershell
Set-Location frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5174
```

After approved implementation, backend verification runs from `backend`:

```powershell
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m ruff check app tests migrations scripts
```

Frontend verification from `frontend`:

```powershell
npx.cmd prettier --check src
npx.cmd tsc -b
npm.cmd run build
```

No SaaS startup/migration command is represented as working before implementation. No install, stamp, upgrade or original-data claim command is authorized by this document.

## Approval requested

Approve (1) the two pinned Argon2 packages without other upgrades, (2) password accounts + opaque secure sessions with future GitHub OAuth, and (3) the proposed four-table/ownership Alembic change, applied only to isolated copies/new test databases. This approval would permit implementation and isolated testing, not original database migration, public deployment, external AI calls or external authentication services.

Source references consulted for the proposal:

- [Argon2-cffi 25.1.0: high-level API and Python 3.13 support](https://pypi.org/project/argon2-cffi/25.1.0/).
- [Argon2-cffi-bindings 25.1.0: published platform/Python wheels](https://pypi.org/project/argon2-cffi-bindings/25.1.0/).
- [OWASP session management: cookie protections, server expiry and CSRF defense in depth](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).
- [GitHub authorization-code flow and GitHub App comparison](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps).
