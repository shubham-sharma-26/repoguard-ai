# Operations — Phase 10

Single-instance operating proposal with local automated evidence; public operation and restore are not verified.

## Monitoring and troubleshooting

New JSON stderr events: `http_request`, `request_error`, `quota_or_capacity_rejection`, `generation_outcome`, `operation_settled`. Server-generated `X-Request-ID` replaces untrusted incoming IDs. Request logs contain route templates, method, status and duration, without actual path/query/body/header values. Errors include class only. Background events can lack a request ID; durable source-free usage remains authoritative. Legacy sanitized application diagnostics remain separate text records. Transport logging is suppressed; beta proxy/access logs are disabled. No password, source body, prompt, cookie or action token is intentionally included.

- 401: sign in again; never send cookies to support.
- 403: check exact origin, HTTPS and session-bound CSRF; do not disable controls.
- 404: ownership deliberately hides foreign, legacy-unassigned and deleted snapshots.
- 409: inspect usage/history before retrying an idempotency key.
- 429/503: rate/quota/native admission/global capacity or storage unavailable. Inspect counters and active jobs; do not automatically retry expensive work.
- 504: a core worker can still finish; inspect history before launching again.
- Readiness 503: actual SELECT 1/schema validation failed. Health is liveness only. Never stamp around a schema mismatch.
- Index cancellation is cooperative; committed batches remain resumable. Deletion 202 requires cleanup retry once admitted work finishes.
- Production real-delivery startup rejection is intentional; do not bypass it with development mode on a public host.

Monitor request P95, 5xx, 429/503, readiness, operation failures, provider fallback, disk usage, old reservations and pending deletion. No external monitoring, alert service or log-rotation scheduler was added. Set restricted log access/rotation/retention and audit SDK/proxy logs before launch. Never enable raw HTTP debugging with real credentials. Sanitization is not a guarantee against every sensitive-data leak.

## SQLite backup and restore

Stop admission/API and wait for workers to take a matched database/vector backup. SQLite backup API gives SQL consistency; it does not coordinate separate vector files. Never overwrite originals or a running DB. Example creates a NEW backup only, using operator-provided isolated paths:

```powershell
$env:BACKUP_SOURCE = 'REPLACE_WITH_ISOLATED_BETA_DB_ABSOLUTE_PATH'
$env:BACKUP_TARGET = 'REPLACE_WITH_NEW_BACKUP_DB_ABSOLUTE_PATH'
@"
import os,sqlite3
from pathlib import Path
source=Path(os.environ['BACKUP_SOURCE']).resolve()
target=Path(os.environ['BACKUP_TARGET']).resolve()
if target.exists() or target == source: raise RuntimeError('New backup target required')
with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as src, sqlite3.connect(target) as dst:
    src.backup(dst)
    assert dst.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
print('SQL backup integrity PASS; vector backup still required')
"@ | .\.venv\Scripts\python.exe -
```

Archive the stopped instance's associated vector directory, model manifest and revision metadata with an approved encrypted backup tool. Do not put `.env` or plaintext secrets into ordinary artifacts. Restore SQL/vectors into new isolated locations; integrity-check, validate approved revision/readiness, two-user isolation, source citations and resume behavior before switching traffic. Startup reconciles receipts. Full restore was not executed this pass; migration tests do not establish restore readiness.

## PostgreSQL backup and restore

Operator-provided isolated instance: `pg_dump --format=custom --no-owner --file=beta.dump`, then `pg_restore --no-owner --exit-on-error --dbname=<new-isolated-target> beta.dump`, using secure libpq credentials rather than password URLs in history. Verify exact versions/permissions, extension availability and paired vector backup. Live PostgreSQL backup/restore, pool saturation and concurrent quota behavior remain NOT VERIFIED.

## Retention and cleanup

Current: successful source snapshots persist until owned deletion; failed core operations do not create a successful snapshot, while source-free usage survives. Incomplete indexes retain valid batches. Pending deletion needs explicit retry. No automatic source-retention TTL or scheduler is implemented. Account deletion is implemented through revision 0003, tested only on isolated targets.

Proposed for operator/legal approval, not implemented guarantees: daily expired-action-token/stale-work cleanup, seven-day restricted operational logs and thirty-day rotating encrypted backups. Final source/account/usage retention must be published after review. A deletion ledger or equivalent restore procedure must reapply deletions before restored data is served. Never promise immediate backup erasure or silently retain permanent email hashes for abuse prevention.

## Incident handling

Disable external generation/admission while retaining authentication; restrict sanitized diagnostics; revoke affected sessions via a reviewed maintenance operation; rotate compromised credentials in a secret manager; restore and validate isolation before service resumes. Repository content cannot authorize tools or operator changes. Incident contacts, alert routing and recovery exercises remain launch decisions.

## Account lifecycle maintenance and retention

Verification links expire after 24 hours; reset links after 15 minutes. Both are single-use and credential-version-bound. Reset/change revokes every session, including the current one. Password confirmation and CSRF are required for enrolment/change/deletion. Addresses use a documented lowercase ASCII subset (no provider-specific dot/plus rewriting); pending delivery addresses reside in action rows and become unique account emails only on verification.

Deletion revokes access immediately. Async core work receives cancellation; native computation remains cooperative. Disabled-owner fences prevent persistence/admission even if cancellation races. A 202 is pending cleanup, not complete erasure. Startup runs a bounded cleanup pass (up to 20 marked accounts), settles recovered operations first and prunes expired action tokens/mail buckets. Additional pending cleanup can be run only after stopping the API, with the same isolated SaaS DATABASE_URL/configuration:

```powershell
# From backend, API stopped; same singleton lease protects against concurrent service:
..\.venv\Scripts\python.exe -m app.saas.lifecycle --cleanup-pending
```

This command starts the application lifecycle/lease, not an unbounded background service. It refuses local anonymous mode and does not bypass the production email gate. A corrupted cache metadata file or hung native call can block complete cleanup and needs operator review; do not delete unrelated directories or release live admission manually.

Completed deletion removes user identity/session/action records, owned analyses/source/vectors/caches and per-user quota rows. Retained source-free usage clears user/analysis/parent links and work receipts, randomizes idempotency hashes and keeps aggregate operation/provider/duration facts. Mail address hashes are temporary shared abuse buckets until the UTC day expires and a maintenance pass removes them; account deletion does not reset that budget. They are not plaintext addresses, permanent ban lists or anonymous data guarantees.

No backup erasure is performed by an API request. Before launch define/enforce backup TTL, restricted access and a deletion-reapplication process before restored data is served. Usage/operational retention durations and automatic maintenance scheduling still require operator/privacy approval. Existing seven-day logs/thirty-day backups remain proposals, not guarantees. No real emails are sent; the test outbox is bounded, transient and not exposed by API.
