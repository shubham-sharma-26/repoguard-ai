# Account email delivery

RepoGuard can send verification and password-reset links through authenticated SMTP.
For Render Free use the [Phase 11 HTTPS email setup](phase11/EMAIL_PROVIDER_SETUP.md):
its SMTP ports are blocked. The SMTP and controlled testing adapters remain available.
No new dependency is required. Delivery is disabled by default. Configuring SMTP is
an explicit opt-in to sending account addresses and action links to your mail provider.

## Configure the backend

Inject these variables through your hosting service's secret/environment settings.
For local development only, an untracked `backend/.env` also works when starting
the backend from that directory. Never put SMTP credentials in frontend variables.

```dotenv
LIFECYCLE_EMAIL_ADAPTER=smtp
SMTP_HOST=smtp.your-provider.example
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=your-smtp-username
SMTP_PASSWORD=your-smtp-password
SMTP_FROM_EMAIL=accounts@your-domain.example
SMTP_TIMEOUT=10
```

Use your provider's actual SMTP credentials, which may differ from its API key.
`SMTP_FROM_EMAIL` must be a bare email address, with no display name. Verify the
sender/domain with your provider and configure its required DNS records. For
implicit TLS use `SMTP_SECURITY=ssl` and normally `SMTP_PORT=465`; the port is explicit
and is not automatically changed with the security setting. Both modes verify
certificates and hostnames; neither permits plaintext fallback.

For production also set `DEPLOYMENT_MODE=saas`, `APP_ENVIRONMENT=production`,
`SESSION_SECURE=true`, and matching HTTPS `APP_ORIGIN` / `CORS_ORIGINS`, plus an
isolated persistent `DATABASE_URL`. Apply the existing Alembic migrations to the
dedicated database before startup. Links use `APP_ORIGIN`, never request headers.
The local beta Compose file does not forward these variables and remains a local
rehearsal; wire them explicitly into a separate production configuration.

Startup validates SMTP configuration without contacting the provider. It cannot
verify credentials, sender approval or inbox delivery. A real staging acceptance
test with a disposable account is still required before release:

1. Register an account and receive its verification message.
2. Follow the link, verify that a second use fails, and sign in.
3. Request recovery, reset the password, and confirm that the old password and
   existing sessions no longer work. Confirm the reset link cannot be reused.
4. Check spam placement, provider delivery events and restart persistence without
   recording action links, message bodies or credentials in logs.

The UI directs users to their inbox when SMTP is configured and labels captured
messages in testing mode. This reports configuration, not provider health.

## Failure and token behavior

Verification links expire after 24 hours; reset links after 15 minutes. Tokens
remain single-use, hashed in the database and carried in URL fragments. Existing
request quotas and generic acknowledgements apply to known and unknown addresses.

Delivery opens one connection per message and allows at most two simultaneous
SMTP sends per process. The timeout (1–30 seconds) is per socket operation, not a
total request deadline. These synchronous endpoints run in FastAPI's thread pool.
There is no durable email queue or automatic retry. If sending fails, the new
token is deleted, the client receives the same generic acknowledgement, and the
server emits only `lifecycle_delivery_failed` with an allowlisted category. A replacement
now preserves the prior link until delivery succeeds and an atomic database check
installs the new token. Concurrent consumption or replacement cannot resurrect a
used token. Users can request a
new link, subject to the existing five-per-address and 100-global daily budgets.
An ambiguous network failure after server acceptance may result in an email with
an uninstalled link; the old link remains valid. The new link also remains uninstalled
if a concurrent request wins or the account changes during delivery. No blind retry
is attempted; use the prior valid link or request another link.

Do not enable SMTP protocol debug output or log provider exception details:
these can include credentials, addresses and links. Account email is the only
data this adapter sends; repository contents are not included.

## Verification performed

Automated tests use a fake SMTP transport: both TLS modes, certificate verification
settings, missing configuration, authentication/TLS/timeout/refusal errors,
registration/verification/reset and failure token cleanup. No real message was
sent and no provider credentials were used. Live delivery and deployment remain
operator acceptance steps. Historical Phase 10 reports describe the earlier
state without an SMTP adapter; they are not current evidence for SMTP behavior.

Implementation follows Python's [SMTP client documentation](https://docs.python.org/3.13/library/smtplib.html).
