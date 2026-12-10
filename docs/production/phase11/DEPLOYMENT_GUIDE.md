# Phase 11 — restricted free staging deployment

**Prepared, not deployed.** Obtain explicit approval before creating a public
service, sending real mail or connecting to a live database. Never deploy local
anonymous mode. No subdomain has been reserved. See the [acceptance checklist](ACCEPTANCE_CHECKLIST.md).

## 1. Prepare code and free accounts

Review the current working tree; the remote commit `5187fb8` does not contain these
uncommitted changes. A commit/push needs separate approval, or publish the reviewed
changes yourself. No commit or push was performed by this phase.

Complete [Brevo setup](EMAIL_PROVIDER_SETUP.md). Stop if the account cannot send
transactional messages to invited recipients without payment/domain purchase.

Create a **new dedicated Neon Free project** in a region near the intended Render
service. Do not import either original local SQLite database. Leave paid upgrades,
trials and billing methods disabled. Neon currently advertises a no-card Free
plan; confirm the limits shown in your dashboard. [Neon pricing](https://neon.com/pricing)

In Neon Connect choose the **direct** connection, turning connection pooling off.
Use the dedicated database/role. In the URL change the scheme to
`postgresql+psycopg://` and `sslmode=require` to `sslmode=verify-full`; keep
`channel_binding=require` if provided. Preserve percent-encoding in the password.
Do not print the URL or paste it into a command line. The runtime supplies a CA
bundle and bounds its SQLAlchemy pool to three connections, with zero overflow.
Direct sessions are required for the deployment/work advisory lock and migrations;
transaction poolers cannot preserve session locks. [Neon connection guidance](https://neon.com/docs/connect/connection-pooling)

## 2. Create one Render Free web service — approval required

Connect the reviewed GitHub repository/branch in Render → New → Web Service.
Choose Docker, the **Free** instance, and one instance. Leave Root Directory blank
(repository root), Dockerfile Path `deploy/render-free/Dockerfile`, Docker build
context `.`, and Docker Command empty. No separate static site/API service is
needed. The image builds React, then runs non-root FastAPI serving `/api` and SPA
assets on `0.0.0.0:$PORT`. [Docker deployment fields](https://render.com/docs/docker)

Turn auto-deploy **Off**. Set health check `/api/health` and shutdown delay 120
seconds. `deploy/render-free/render.yaml` is an equivalent prepared Blueprint;
creating it also deploys publicly and requires approval. Select no database, disk,
cron, worker or pre-deploy command. Do not add a payment method. If free account
eligibility requires payment, stop. Keep the workspace build spend limit at zero
where available; verify dashboard behavior before creating resources.

Copy the **actual** HTTPS hostname assigned by Render into both `APP_ORIGIN` and
`CORS_ORIGINS`, without a trailing slash. A first attempt can safely fail closed
until that origin is known. Never substitute an invented/reserved-looking host.

## 3. Configure secrets and initialize the new database

Use `deploy/render-free/cloud.env.example` as the sanitized field checklist,
entering actual values in Render's server-side environment editor. The Dockerfile
sets the restricted resource defaults. Required operator values:

```dotenv
DATABASE_URL=<direct dedicated Neon URL with sslmode=verify-full>
APP_ORIGIN=https://<actual assigned host>
CORS_ORIGINS=https://<actual assigned host>
BREVO_API_KEY=<server-side API key>
EMAIL_FROM=<verified sender mailbox>
STARTUP_MIGRATIONS=true
BETA_REGISTRATION_ENABLED=false
BETA_ALLOWED_EMAILS=
```

Confirm `DEPLOYMENT_PROFILE=render_free`, production SaaS, secure cookies,
`EMBEDDING_PROVIDER=none`, `RAG_PROVIDER=local`, external AI and offline demo off.
Do not configure GitHub or AI credentials in this profile. There is no SQLite
fallback. The frontend uses same-origin `/api`; no Vite API variable is required.

Set `STARTUP_MIGRATIONS=true` only after independently confirming the dedicated
target. Before accepting requests, startup takes a PostgreSQL advisory lock and
runs only existing migrations through `0003_account_lifecycle` transactionally.
It refuses unknown revisions and nonempty unversioned schemas. Errors stop startup;
there is no stamp, downgrade, background migration or paid shell dependency.
Leave this flag true for idempotent restarts, or set it false after initialization
to require manual approval for future revision changes. No new migration exists.

## 4. Inspect startup and accept staging

Logs should show successful startup without credentials or provider bodies. A
configuration rejection means check the field list privately. Revision failures
require checking the dedicated target; do not bypass schema guards. An active
database work lease causes a competing deployment to fail closed. Stop admitted
work and retry manually; no second application worker/instance is supported.

Open `/api/health` for liveness, then `/api/readiness` for DB/schema readiness.
Use health for Render polling: readiness polling wakes Neon compute. Check `/`,
SPA route refresh `/account/reset`, `/assets/...`, and an unknown `/api/...`
(must return JSON 401 when unauthenticated or 404 with an authorized session,
never SPA HTML). Auth cookies must be Secure, session
HttpOnly and SameSite=Strict, with `__Host-` names; test CSRF and foreign-origin
rejection. Render terminates TLS. Forwarded headers are intentionally ignored,
so callers cannot spoof client IPs; the IP limiter is conservatively shared at
the proxy peer. This may throttle the small beta earlier than per-user quotas.

With live-test approval, temporarily admit **one disposable address** using
`BETA_ALLOWED_EMAILS` and enable registration. Complete every acceptance item,
then close registration again until the operator approves opening the beta.
Only then admit 5–10 exact email addresses and reopen registration. The database
also caps concurrent/total account creation at ten; admission never verifies email.

## 5. Operations without charges

Persisted accounts, sessions, quotas, snapshots and source evidence live in Neon;
reports are regenerated from snapshots after restart. `/tmp` contains only
ephemeral runtime locks/scratch. Semantic vectors/progress and local weights are
unavailable in this profile. Nothing depends on a paid persistent disk.

Do not use uptime pingers, keep-alive bots or automatic provider retries. Watch
Render memory/CPU, outbound bandwidth, build minutes and instance hours; watch
Neon storage/compute/egress and Brevo delivery allowance. Stop/suspend the beta
at limits instead of upgrading. Cold starts, restarts and free-tier suspensions
are expected. Carry out a dedicated backup/restore and deletion drill with
disposable data before admitting real users; backup files need private storage
and a deletion policy. No original saved analyses are uploaded.
