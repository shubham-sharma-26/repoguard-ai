# Deployment — Phase 10

**Public deployment still requires staging acceptance.** Authenticated SMTP account email delivery is now implemented; production startup requires valid SMTP configuration alongside the existing SaaS, HTTPS, cookie and origin checks. See [SMTP setup and verification](../SMTP_EMAIL.md). Live delivery and the remaining deployment checks are unverified. Do not substitute development mode on a public host. The beta Compose file is a local packaging rehearsal, not a released production stack.

## Local SaaS startup (revision 0003)

Fresh repository-root PowerShell terminal, new dedicated database only:

```powershell
$repoRoot = (Get-Location).Path
$betaDb = Join-Path $repoRoot 'backend\.test-tmp\phase10-local-beta.db'
.\.venv\Scripts\python.exe backend/scripts/prepare_saas_database.py --target "$betaDb"
$env:DEPLOYMENT_MODE = 'saas'
$env:APP_ENVIRONMENT = 'development'
$env:DATABASE_URL = "sqlite:///$betaDb"
$env:APP_ORIGIN = 'http://127.0.0.1:5174'
$env:CORS_ORIGINS = $env:APP_ORIGIN
$env:SESSION_SECURE = 'false'
$env:RAG_PROVIDER = 'local'
$env:EMBEDDING_PROVIDER = 'local'
$env:EXTERNAL_AI_ENABLED = 'false'
$env:OFFLINE_DEMO_ENABLED = 'false'
$env:SEMANTIC_INDEX_DIR = Join-Path $repoRoot 'backend\.test-tmp\phase10-local-index'
Set-Location -LiteralPath (Join-Path $repoRoot 'backend')
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1 --limit-concurrency 64 --no-access-log --no-proxy-headers
```

Preparation is one-time and refuses existing targets. Reuse the prepared DB on subsequent starts. Stop older servers in their own terminals before using occupied ports. Optional local embeddings use the already installed model and dependencies; no download command is required or authorized here. Without vectors lexical retrieval remains available.

Second repository-root terminal:

```powershell
Set-Location -LiteralPath frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Never open either original database in SaaS mode. Local anonymous mode remains a trusted loopback tool, not a public serving option. No `.env` edit is needed for these commands.

## Rehearse container packaging when Docker becomes available

The daemon was unavailable in this pass. Compose syntax validated without a daemon, using the placeholder-only environment file to prevent automatic reading of a real `.env`:

```powershell
docker compose --env-file docs/production/phase10/production.env.example -f deploy/beta/compose.yaml config --quiet
```

The following commands are reproduction instructions, **not executed results**. They build existing pinned core dependencies; they do not fetch another embedding model. Review base-image vulnerability reports and replace floating image tags with reviewed digests before a release.

```powershell
docker compose --env-file docs/production/phase10/production.env.example -f deploy/beta/compose.yaml build
# Initialize ONLY the new beta-data volume; do not mount original databases.
docker compose --env-file docs/production/phase10/production.env.example -f deploy/beta/compose.yaml run --rm --no-deps api python -m alembic upgrade head
docker compose --env-file docs/production/phase10/production.env.example -f deploy/beta/compose.yaml up -d
docker compose --env-file docs/production/phase10/production.env.example -f deploy/beta/compose.yaml ps
docker compose --env-file docs/production/phase10/production.env.example -f deploy/beta/compose.yaml stop
```

Do not use `down -v`: it deletes persistent data. Only run the migration initialization against the dedicated rehearsal volume and currently approved migrations. Revision 0003 is implemented and approved only for isolated test databases/copies. The existing development Compose file remains unchanged.

Architecture: one API process, one static Nginx frontend and dedicated SQLite volume. API has no host-published port. Non-root users, read-only root filesystems, bounded tmpfs/PIDs/CPU/RAM, dropped capabilities and no-new-privileges are specified. Readiness gates frontend startup; app runtime never auto-migrates SaaS. Container limits are proposed safety ceilings, not measured capacity. Backend shutdown waits for admitted native work; the 120s container stop grace may still terminate a hung native call, so recovery testing is required.

The rehearsal image is lexical-only (`EMBEDDING_PROVIDER=none`). It intentionally does not install optional ONNX dependencies or download weights. The pinned model is `BAAI/bge-small-en-v1.5`, revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. A reviewed ONNX-enabled image and read-only mount of the existing verified model are required before semantic beta packaging. The Windows optional requirements file is not blindly installed in Linux.

Nginx serves the production Vite assets, caps request/header/body/read times and body size, disables access logs, sends restrictive headers and strips forwarded headers. API proxy-header interpretation is disabled. Thus the API sees the proxy IP and its IP limiter is shared by users behind that proxy. This is a conservative rehearsal configuration; a reviewed exact trusted-proxy topology and real TLS/host tests are launch blockers. Do not trust arbitrary X-Forwarded-For or set trusted proxy IPs to `*`.

## Isolated PostgreSQL reproduction

No local PostgreSQL listener was available. Do not point these commands at an existing server/database without a verified isolated target. Use an operator-provided disposable PostgreSQL instance. Set its URL in the current process without printing it; this guide does not embed or collect credentials.

```powershell
# DATABASE_URL must already identify a NEW disposable database, with no original/user data.
$env:DEPLOYMENT_MODE = 'saas'
$env:APP_ENVIRONMENT = 'testing'
Set-Location -LiteralPath backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -c "from app.database import engine; from sqlalchemy import text; from app.saas.auth import check_schema; check_schema(); c=engine.connect(); assert c.execute(text('SELECT 1')).scalar_one()==1; c.close(); print('isolated schema/readiness PASS')"
```

This verifies schema/readiness only when actually run. A PostgreSQL version of the two-user/concurrent quota/security suite, pool saturation and rollback/cleanup tests remain required; SQLite tests and mocked engine-option tests do not establish PostgreSQL compatibility. Pool settings are now explicit: five connections, zero overflow, five-second checkout timeout, pre-ping, 30-minute recycle and bounded connect/statement timeouts.

## Production configuration

`production.env.example` contains placeholders only. Environments are development/testing/production; controlled email is testing-only. Production requires SaaS, secure cookies and exact same-origin CORS, rejects offline demo, and requires configured authenticated SMTP delivery. Also require verified sender/domain and live delivery acceptance, supported database revision, private storage and recovery-tested backups. Configuration validation does not contact the SMTP provider.

Use a secret manager/host-injected environment, not image layers or command-line URLs. Choose one HTTPS public origin; configure TLS, HSTS, trusted hosts/proxies, internal firewalling and edge rate limits. No default accounts/passwords are provisioned by packaging. No paid hosting, external provider or public deployment was created.

## Controlled lifecycle testing and isolated migration

New preparation targets now migrate through 0003. Existing 0002 SaaS databases must not be opened without migration. For a populated upgrade, create an SQLite backup into a NEW isolated path, set DATABASE_URL to that copy and use `python -m alembic upgrade head` from backend. Never migrate originals or use stamp to bypass schema checks. Automated tests exercise populated upgrades and rollback; no operator database was upgraded in this pass.

The normal development startup above has no mail delivery: new/unverified accounts cannot use repository resources until verified. Controlled lifecycle testing uses `APP_ENVIRONMENT=testing` and `LIFECYCLE_EMAIL_ADAPTER=test`, an isolated database and the in-memory adapter. Messages are accessible only to the test harness via `app.state.lifecycle_outbox.take()`, never an HTTP/debug endpoint. Do not print/copy tokens into logs. No local operator delivery is silently simulated as real email.

```powershell
# Repository root; existing dependencies only, isolated fixtures:
Set-Location -LiteralPath backend
..\.venv\Scripts\python.exe -m pytest -q tests/test_account_lifecycle.py
```

No external service credentials or model download are required. For manually driven browser testing, a reviewed controlled test harness must hand an action link directly to the tester without publishing token logs; no public test-outbox route is provided.
