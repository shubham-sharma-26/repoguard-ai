# Phase 9 implementation acceptance tests ? NOT RUN

This is a test specification for the approval-gated implementation, not an experimental result. Use temporary new SQLAlchemy databases and copied legacy files only. Never point tests at either original database, a live OAuth app or an external AI service. Ordinary tests use lightweight mocked password/provider/index adapters; separately exercise a small number of actual Argon2 hash/verify calls after the package is approved. No downloaded repository code executes.

## Authentication/session cases

- Register two independent handles A and B, with independently hashed passwords. No plaintext password in stored account records, exceptions, JSON responses or captured logs. Verify library hash prefix/rehash behavior, max input bounds and invalid handles.
- Successful login sets a fresh session cookie; DB stores only its digest. Cookie Secure/HttpOnly/Path=/, no Domain, correct SameSite. CSRF cookie is host-only/Secure and deliberately readable. Never return the session token in JSON or URLs.
- Wrong password and unknown user produce equivalent generic 401; library dummy verification follows admission limits. Registration/login hash concurrency cap, IP/account throttling and bounded limiter storage.
- Expired absolute deadline and idle session return 401. Client-supplied times, plan IDs/user IDs and forged forwarded IP headers cannot alter authorization/rate limits.
- Login rotates/revokes previous cookie; logout revokes server session and clears both cookies. Replaying logged-out tokens fails. Disabled users lose access. Concurrent sessions respect policy.
- Reject unsafe requests with missing/wrong CSRF token, missing/null/foreign Origin or incompatible content type, including login/logout CSRF. Safe GET never mutates ownership, quota or account state.
- Production startup rejects insecure cookie config, missing schema/unsupported local bypass and untrusted public host settings. Local-only legacy mode is not reachable through a hosted anonymous fallback.

## Ownership: parameterize every resource route

Seed A-owned analysis, B-owned analysis and eight copied unclaimed legacy records. Authenticate using real controlled session cookies, not client `user_id` headers. For each protected operation assert anonymous 401; correct owner succeeds; other user/unknown/legacy/deleted IDs return the same 404; failed access makes no provider/model, source decode, job cancel or usage change.

Routes: history, analysis creation/detail, files, source preview, findings, intelligence-report (including architecture/change impact), report.md, report.json, Q&A, index start/status/cancel, new deletion and operation/usage status. Test legacy and demo ID handling separately; only a deliberately public immutable demo can be anonymous and must never run a paid provider.

- History filters in SQL before limit/order; A never sees B or legacy data, including when B has the newest N rows.
- Body/query/header account IDs cannot assign ownership. GitHub owner name has no security role.
- Export links require the same session and enforce no-store; no bearer tokens in links.
- Q&A/retrieval cannot select B vectors even for identical repository URL/commit/chunk text. Existing snapshot citation validation and named-definition evidence checks still hold.
- A cannot observe/cancel/restart B indexing. Busy responses do not disclose B snapshot identity. Model/dimension/corpus and file path constraints remain intact.

## Quotas, concurrency and accounting

Use concurrent database connections (not only serial unit calls) and a barrier to attempt admissions at exactly the last available quota. Assert at most the allowed count commits and all other reservations roll back. Repeat with SQLite; PostgreSQL only when available. No production compatibility claim from compilation or SQLite alone.

- Same idempotency key/user/kind starts work once, including concurrent retry; same key for a different user cannot replay another user's operation. Reuse with different intent never launches new work.
- All required counter rows update atomically; no partial reservation after admission failure. Negative balances, double completion and duplicate refunds are rejected. UTC boundary comes from the server.
- Distinguish admitted analysis attempts from completed analyses and failed/timeout outcomes. Store no URL credentials or repository contents in the ledger.
- Actual provider metadata tokens are recorded; absent tokens remain NULL, including transport timeouts. Attempted provider and final generation provider differ on fallback and are both accurately represented.
- No provider invocation for local-only generation/disabled external processing; external generation quota reserves before any SDK call. Timeout with unknown provider outcome does not automatically retry/refund.
- Embedding resume encodes only missing compatible chunks. Durable batch committed before SQL settlement is reconciled exactly once after crash. Failed/unpersisted encoding is not represented as completed vectors. Corrupt-cache repair must not double-count previously settled successful chunk identities; explicit repair/recompute attempts remain distinguishable.
- Enforce global/per-user analysis/Q&A/indexing/hash capacities. Denials have predictable codes/Retry-After. Cancellation holds the native slot through its in-flight batch; repeated timeout does not create extra worker threads.
- Test restart reconciliation and pending deletion with controlled process termination. Never assume a stale timestamp proves native work has stopped.
- Source text and prompts, raw passwords/session/CSRF tokens/API keys and full provider exceptions never appear in usage JSON or captured logs. Work receipts permit only bounded opaque cache/operation IDs.

## Deletion and retention

- B cannot delete A; A can tombstone its own record. Tombstone immediately denies all loads/exports/Q&A/new indexing, even if cleanup is pending.
- Cancel/fence an in-flight encoder; after a completed delete, no late batch recreates the sidecar. Pending deletion remains 202 if native work has not stopped, never false success.
- Purge owned payload/source, all recorded model index batches and applicable pgvector rows. Verify neighboring user/source/model data remains byte-for-byte intact. Resolve every removal path inside the configured application index root before recursive operations.
- Retry cleanup idempotently after interruption. Keep minimal source-free usage with resource FK cleared. No sensitive content retained in a purported audit event.
- Restored backups reapply deletion fences before service; document backup expiry and the difference between active-store deletion and backup erasure.

## Migration and legacy preservation

- New empty isolated DB: upgrade 0001 then proposed 0002; inspect constraints/indexes and foreign-key enforcement.
- Copy original using SQLite read-only source backup; original hashes never change. Verify full schema equivalence before any stamp. Drift case must stop rather than blindly stamp.
- After isolated upgrade: eight original IDs, source payload hashes and GitHub owner fields unchanged; every legacy user_id NULL, no auto-user creation/assignment. New authenticated rows have the correct non-NULL owner.
- SaaS loader excludes NULL owners; local historical access remains confined to explicit local operation. Future import requires separate approval and named recipient/record preview.
- Startup with absent/wrong Alembic revision fails closed in SaaS mode. Do not silently create or mutate production tables at request time.

## Frontend/browser and final pass

- Register/login A, open A history and index controls, verify progress and CSRF submission; logout, login B and verify no A cached source/report/chat/history returns.
- Delay an A request until after B login; its late response must be discarded. Refresh/expiry, direct links, authenticated exports, quota denial and pending deletion messaging.
- Show true local/external provider and quota status, no fake pricing/Team features. Existing premium design, repository views and report layout remain.
- One bounded browser-host check; if unstable/unavailable, record BLOCKED and keep API results separate. Do not repeatedly probe or interact with unrelated user windows.
- After final implementation changes run the full backend suite once, Ruff app/tests/migrations/scripts, TypeScript, Prettier and production build. Capture exact counts and limitations. No additional live Gemini/OAuth/provider requests.
