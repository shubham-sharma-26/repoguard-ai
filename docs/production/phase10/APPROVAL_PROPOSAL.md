# Phase 10 lifecycle approval record

Status: APPROVED by the user and implemented/tested only on isolated databases/copies. This record supersedes the pre-implementation proposal; see REPORT.md for final results. No original migration, live email/provider connection, dependency installation or deployment was authorized/performed.

Approved scope: email verification, recovery/reset, authenticated password change, account deletion and source/vector cleanup, revision 0003_account_lifecycle, and minimal frontend workflows using existing dependencies and testing-only delivery.

Implemented schema: nullable users.email_normalized (unique), email_verified_at, credential_version with nonnegative default zero, deletion_requested_at; account_action_tokens with hashed token primary key, user cascade FK, purpose, email_at_issue, credential version, creation/expiry, unique user/purpose and expiry index; nullable usage user FK with SET NULL. SQLite table reconstruction retains parent links with foreign keys enabled; isolated populated upgrade/rollback tests passed. Forward-only downgrade policy remains.

The pending delivery address is stored on the action row rather than reserving a unique user email at signup. Successful verification assigns the unique account email. This avoids address squatting and signup/login enumeration differences. Email normalization uses a constrained lowercase ASCII subset without provider-specific rewriting.

Tokens use 32 random bytes, hashed-only persistence, explicit 24h verification/15m reset expiry, purpose/version checks and transactionally single use. Trusted configured origin generates fragment links. Reset/change revoke all sessions; sensitive actions require password confirmation and CSRF. Deletion durably disables the user, fences admission/persistence, cancels async work, waits for native work and removes owned active data, with startup/maintenance recovery and source-free usage de-identification.

Separate launch decisions remain: real email provider/sender, production configuration/security/browser/runtime verification, backup deletion and retention policy, operator identity/legal review and explicit deployment approval. Testing outbox remains in memory with no public read endpoint. No new approval is needed for the completed scope.
