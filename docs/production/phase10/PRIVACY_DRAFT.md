# Privacy notice — DRAFT, NOT FOR PUBLICATION

Requires operator and qualified legal/privacy review before launch. This is a factual inventory/template, not a claim of compliance. Fill every placeholder and reconcile the final notice with actual deployed retention/provider behavior.

Operator: [LEGAL OPERATOR NAME / ADDRESS / PRIVACY CONTACT]. Hosting: [PROVIDER / REGION]. Applicable jurisdiction and lawful bases: [REVIEW REQUIRED]. Effective date: [DATE]. Data-subject request/contact and response procedures: [REVIEW REQUIRED].

## Current implementation inventory

Accounts store a handle, Argon2id password hash, plan/status and timestamps. Session/CSRF secrets are stored as digests, with server expiry/revocation. Accounts now also hold verified email, credential version and temporary deletion state; action records hold hashed tokens, expiration and pending delivery addresses until consumed/expired and cleaned.

Public repository analysis stores repository identity/commit, selected source text and line ranges, symbols, relationships, findings, derived profile, chunks and optional vectors. Analyses are account-owned in SaaS mode; historical local analyses remain separate and unassigned. Private repository ingestion is unsupported. Usage stores source-free operation/provider metadata and actual token counts when available. Operational events include generated correlation IDs, route templates, timing/status/error class without prompts or source bodies.

With external AI disabled or consent absent, generation is local. When enabled by the operator and explicitly accepted for an individual question, the question and bounded redacted snapshot evidence/derived context may be transmitted to [AI PROVIDER / MODEL / PROCESSING REGION / TERMS URL]. Redaction may miss sensitive data. Provider retention/training/transfer terms must be verified and disclosed; no zero-retention guarantee is made. Retrieval/citation validation does not guarantee every answer is correct. Repository content is untrusted.

Current source retention is until owned analysis deletion; no automatic retention TTL exists. Deletion hides access immediately and removes active source/vectors after admitted work safely stops; pending cleanup needs retry. Source-free usage remains. Account deletion is implemented, including durable pending cleanup on startup/maintenance. It removes active identity/source/vectors and clears identity-bearing usage links/receipts. Short-lived shared hashed-address abuse budgets remain until UTC expiry/maintenance; aggregate source-free usage remains. Automatic retention scheduling and backup erasure are not implemented. Proposed operational logs seven days and encrypted backups thirty days are not deployed guarantees. Finalize exact source/account/usage/log/backup periods, erasure exceptions and restore-deletion handling before publication.

No billing/payment or live OAuth integration exists. Essential authentication/CSRF cookies are used; [CONFIRM DEPLOYED COOKIE INVENTORY / THIRD-PARTY SERVICES]. Do not add analytics or email tracking to recovery pages without separate review. Explain user rights, retention exceptions, processor/subprocessor contracts, cross-border transfers, age eligibility and incident contact using the actual operator/jurisdiction; these are unresolved placeholders.
