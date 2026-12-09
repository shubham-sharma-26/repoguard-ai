# Phase 9 operating guide

Run in Windows PowerShell from the repository root. Use a fresh terminal so old provider/database overrides do not carry over. Commands set process environment variables, never `.env`. Do not migrate either original database.

## Prepare a new isolated database once

```powershell
$repoRoot = (Get-Location).Path
$saasDb = Join-Path $repoRoot 'backend\.test-tmp\saas-development.db'
.\.venv\Scripts\python.exe backend/scripts/prepare_saas_database.py --target "$saasDb"
```

The target must not exist. Reuse a successfully prepared database on subsequent starts and skip preparation. SaaS startup checks revision `0002_saas_foundation`.

Optional legacy migration review, creating a new copy only:

```powershell
.\.venv\Scripts\python.exe backend/scripts/prepare_saas_database.py --source backend/repoguard.db --target backend/.test-tmp/legacy-saas-review-copy.db
```

The utility verifies schema equivalence before stamping an untracked copy. Drift stops the operation. All copied analyses remain unassigned and unavailable to ordinary accounts. This is not an ownership transfer. Never bypass this guard or stamp an original. Revision 0002 rejects destructive downgrade.

## Start the SaaS backend

From repository root, after successful preparation:

```powershell
$repoRoot = (Get-Location).Path
$saasDb = Join-Path $repoRoot 'backend\.test-tmp\saas-development.db'
$env:DEPLOYMENT_MODE = 'saas'
$env:APP_ENVIRONMENT = 'development'
$env:DATABASE_URL = "sqlite:///$saasDb"
$env:APP_ORIGIN = 'http://127.0.0.1:5174'
$env:SESSION_SECURE = 'false'
$env:RAG_PROVIDER = 'local'
$env:EMBEDDING_PROVIDER = 'local'
$env:EXTERNAL_AI_ENABLED = 'false'
$env:SEMANTIC_INDEX_DIR = Join-Path $repoRoot 'backend\.test-tmp\saas-development-index'
Set-Location -LiteralPath (Join-Path $repoRoot 'backend')
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1 --limit-concurrency 64
```

`SESSION_SECURE=false` is loopback development only. The existing local model must already be available for indexing; no model download is required for startup. Lexical retrieval remains available without vectors. This configuration makes no external AI requests.

Second terminal, repository root:

```powershell
Set-Location -LiteralPath frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Open `http://127.0.0.1:5174` consistently; Vite proxies `/api` to the backend. Register two separate controlled identities for isolation checks. Generic registration acknowledgement is followed by sign-in. Do not reuse real passwords in fixtures. Stop an older server from its own terminal before using its ports.

## Separate trusted local workspace

This retains anonymous access to the original local data. Do not publish or proxy it. Fresh repository-root terminal:

```powershell
$repoRoot = (Get-Location).Path
$localDb = Join-Path $repoRoot 'backend\repoguard.db'
$env:DEPLOYMENT_MODE = 'local'
$env:APP_ENVIRONMENT = 'development'
$env:DATABASE_URL = "sqlite:///$localDb"
$env:APP_ORIGIN = 'http://127.0.0.1:5174'
$env:RAG_PROVIDER = 'local'
$env:EXTERNAL_AI_ENABLED = 'false'
Set-Location -LiteralPath (Join-Path $repoRoot 'backend')
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1
```

No SaaS migration is used here. The frontend labels local mode. Production rejects local mode; local mode rejects non-loopback/forwarded requests and account databases.

## Authenticated indexing commands

Prefer the existing UI controls for an owned analysis. The following optional API example signs into a controlled local account using a credential prompt, without placing a password literal in terminal history. Do not enable PowerShell transcription/debug request-body logging around credentials. Requests go only to the local frontend proxy.

```powershell
$origin = 'http://127.0.0.1:5174'
$credential = Get-Credential -Message 'Controlled RepoGuard local test account; username is the handle'
$loginBody = @{ handle = $credential.UserName; password = $credential.GetNetworkCredential().Password } | ConvertTo-Json
try {
  Invoke-RestMethod "$origin/api/auth/login" -Method Post -ContentType 'application/json' -Body $loginBody -Headers @{ Origin = $origin } -SessionVariable session
} finally {
  $loginBody = $null
  $credential = $null
}
$analysisId = '<owned-analysis-id>'
$csrf = $session.Cookies.GetCookies([Uri]$origin)['dev-repoguard_csrf'].Value
$headers = @{ Origin = $origin; 'X-CSRF-Token' = $csrf; 'Idempotency-Key' = [guid]::NewGuid().ToString() }
Invoke-RestMethod "$origin/api/analyses/$analysisId/index" -Method Post -WebSession $session -Headers $headers
Invoke-RestMethod "$origin/api/analyses/$analysisId/index" -WebSession $session
Invoke-RestMethod "$origin/api/analyses/$analysisId/index/cancel" -Method Post -WebSession $session -Headers $headers
Invoke-RestMethod "$origin/api/usage" -WebSession $session
Invoke-RestMethod "$origin/api/auth/logout" -Method Post -WebSession $session -Headers $headers
```

Use a new idempotency key for a new operation and reuse a key only for a retry of the same operation. Production uses `__Host-` cookie names and HTTPS; do not reuse the development cookie example as production configuration. Never print session/CSRF values. A native batch may finish before cooperative cancellation takes effect; committed batches remain resumable.

Deletion uses `DELETE /api/analyses/{id}` with the same authentication/CSRF protections. A 202 means reads are already hidden and cleanup awaits active work. Retry explicitly from the account menu after work finishes. Do not manually remove vector directories during indexing.

## Verification

Repository root:

```powershell
Set-Location -LiteralPath backend
..\.venv\Scripts\python.exe -m pytest -q
Set-Location ..
.\.venv\Scripts\python.exe -m ruff check backend/app backend/tests backend/migrations backend/scripts
Set-Location -LiteralPath frontend
npx.cmd prettier --check src
npx.cmd tsc -b
npm.cmd run build
```

Focused security tests from `backend`: `..\.venv\Scripts\python.exe -m pytest -q tests/test_saas.py`. Tests use isolated databases and controlled providers. Actual final results are in [REPORT.md](REPORT.md). Build success does not verify browser workflows.

## Configuration and production boundaries

- `PLAN_ENTITLEMENTS_FILE` can reference an operator-controlled bounded JSON policy matching the shipped schema. No client endpoint promotes accounts. Usage reports consumed/reserved units separately, with UTC day boundaries.
- Default `AUTH_REQUESTS_PER_MINUTE=10`, `API_REQUESTS_PER_MINUTE=120`, `ANALYSIS_DEADLINE_SECONDS=90`, `INDEXING_DEADLINE_SECONDS=120`. Native thread cancellation is cooperative; admission stays occupied until actual completion.
- Default `SESSION_ABSOLUTE_SECONDS=43200`, `SESSION_IDLE_SECONDS=1800`; server-side revocation/expiry remain authoritative. Database compromise still requires incident response and session invalidation despite hashed random tokens.
- Before production: `DEPLOYMENT_MODE=saas`, `APP_ENVIRONMENT=production`, HTTPS `APP_ORIGIN`, `SESSION_SECURE=true`, dedicated migrated database/private persistent index root. One process/instance only. Configure TLS/HSTS, exact trusted proxies, firewall and edge limits separately. Do not expose Vite or anonymous local mode.
- PostgreSQL/pgvector, container runtime and production TLS/cookies remain unverified. The process file lease is not a multi-host coordination guarantee. Do not add replicas without reviewed distributed coordination.
- Define storage ACL/encryption, backup/restore, retention, account deletion and pending-cleanup policy. Active source/vectors are purged after safe deletion; source-free usage survives. Backups and automatic cleanup are separate responsibilities.
- Email verification, recovery/reset, account deletion, OAuth linking and paid activation are unimplemented. No external email/OAuth/payment credentials are needed for this controlled foundation.
- External AI needs operator enablement and per-question consent; it stays off here. Usage distinguishes attempted/actual providers, fallback and tokens when reported. Citation validation does not prove entailment or eliminate prompt injection.
- SaaS public ingestion ignores legacy GitHub credentials; anonymous API rate limits constrain capacity. Private ingestion and a future credential strategy require separate approval/security design.

These instructions do not authorize public deployment, original-data migration or legacy ownership transfer. See the report's remaining blockers.
