# Phase 11 — operator acceptance

Public beta remains **BLOCKED** until the unchecked launch gates are completed.
Mocked tests establish code behavior, not provider approval, Linux capacity or
successful PostgreSQL operation. Do not enter real credentials in chat or logs.

- [x] Existing SMTP/test adapters preserved; fixed-endpoint HTTPS adapter prepared.
- [x] Closed-by-default beta admission, secure profile and same-origin packaging.
- [x] Existing migrations only; protected local DBs/research preservation baseline.
- [x] Focused mocked transport, lifecycle, routing/configuration and isolation tests.
- [ ] Explicit approval to publish reviewed changes and create the public service.
- [ ] Brevo Free account active; independently verified sender permitted without
      payment/domain purchase; transactional approval confirmed.
- [ ] Delivery to a disposable invited recipient other than the provider login
      inbox; From rewriting, spam placement and fragment link behavior checked.
- [ ] Dedicated Neon Free database, direct URL, verified TLS and actual pool behavior.
- [ ] Fresh PostgreSQL migrations 0001 → 0003, restart idempotence and controlled
      failed-migration rollback verified against disposable PostgreSQL data.
- [ ] Linux container build/runtime, non-root UID, PORT, shutdown, health and readiness.
- [ ] Register disposable allowed user; denied/unlisted and closed signups do not
      create accounts. Verification required before any repository resource.
- [ ] Verify single-use/expiry; log in/out; confirm cookie flags, CSRF/origin and
      Host rejection. Spoofed forwarding headers must not change caller identity.
- [ ] Analyze a small public repo within limits; verify pinned commit, source,
      findings/coverage, lexical Q&A citations and Markdown/JSON/print exports.
- [ ] Semantic indexing displays disabled; no model load/download or AI request.
- [ ] Reset/change password; old password and old sessions stop working; link replay
      fails. Simulate delivery failure and verify the prior valid link survives.
- [ ] Two-user source/export/usage ownership isolation and concurrent quota checks
      against the actual PostgreSQL backend.
- [ ] Restart/sleep/wake: accounts, sessions, usage, snapshot evidence and regenerated
      reports survive; ephemeral data is not required. No SQLite fallback/file writes.
- [ ] Delete account during work, restart and confirm cleanup, second-user isolation
      and no orphan source evidence. Carry out private backup/restore/deletion drill.
- [ ] Actual aggregate RAM/CPU/latency measured near limits, including scanner
      children and concurrent hashing; no OOM and sufficient 512 MB headroom.
- [ ] Check all dashboards: Free, no card/trial/add-ons, no unexpected billable
      services; record allowance/suspension behavior. No uptime pingers.
- [ ] Operator identity, support contact, privacy/terms, retention and deletion
      procedures reviewed before retaining real user data.
- [ ] Operator accepts the results, then opens registration only for 5–10 exact
      invited addresses. Keep it closed on any unresolved gate.

See [deployment steps](DEPLOYMENT_GUIDE.md), [email setup](EMAIL_PROVIDER_SETUP.md)
and [capacity limits](FREE_TIER_LIMITS.md). The final report records actual local
test results and known verification limits.
