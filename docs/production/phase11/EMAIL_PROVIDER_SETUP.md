# Phase 11 — HTTPS account email

Checked official documentation on 2026-12-10. Implementation candidate: **Brevo**.
Account-specific eligibility and actual delivery are **not verified**. Do not open
the beta if approval or no-cost sender eligibility fails. SMTP and the isolated
test adapter are preserved; there is no automatic provider fallback.

| Question | Evidence / decision |
| --- | --- |
| Free allowance / payment | Brevo lists 300 daily sends, transactional email included, no card or time limit. Select Free, never a paid trial/add-on. [Pricing plans](https://help.brevo.com/hc/en-us/articles/208589409-About-Brevo-s-pricing-plans) |
| HTTPS | Fixed `POST https://api.brevo.com/v3/smtp/email`, `api-key` header and plain text message. [Official API guide](https://developers.brevo.com/docs/send-a-transactional-email) |
| Individual sender | A sender can be independently verified using the code sent to its mailbox. [Sender setup](https://help.brevo.com/hc/en-us/articles/208836149-Create-a-new-sender-From-name-and-From-email) |
| No purchased domain | Brevo documents temporary rewriting of free-address senders to its transactional sending domain. It recommends an authenticated custom domain; rewriting is a stopgap, not a guarantee for every account or mailbox. [Sender requirements](https://help.brevo.com/hc/en-us/articles/14925263522578-Comply-with-Gmail-Yahoo-and-Microsoft-s-requirements-for-email-senders) |
| Approval / recipients | Transactional activation can require support approval. The API accepts recipient addresses; no Resend-style own-inbox-only rule was found in the reviewed Brevo docs. That is documentation evidence, not proof this account can send to beta recipients. Confirm with Brevo and a controlled live test. [Activation troubleshooting](https://help.brevo.com/hc/en-us/articles/115000188150-Troubleshooting-Issues-with-Brevo-SMTP) |
| Resend alternative | Its default sending domain is restricted to the account owner's address; other recipients require a verified domain. Not selected for a beta without an already-owned domain. [Resend restriction](https://resend.com/docs/knowledge-base/403-error-resend-dev-domain) |

## Operator setup — only after approval for external setup/testing

1. Create a Brevo **Free** account; verify the login email and complete truthful
   account/business/use-case information. Do not provide card details, buy credits,
   start a paid trial or enable paid features.
2. In Settings → Senders, Domains & IPs → Senders, add a mailbox you control,
   display name RepoGuard AI. Enter the verification code received there.
3. If you have no owned domain, confirm that Brevo permits transactional sending
   for this independently verified sender and account. Ask support to activate
   transactional email if required. Disclose the 5–10-user verification/recovery
   use case. If domain purchase/payment is required, **stop: zero-budget blocker**.
4. In Settings → SMTP & API → API Keys, generate a server-side API key. An SMTP
   key is not an API key. Store it only in Render's secret environment settings.
5. Set `LIFECYCLE_EMAIL_ADAPTER=brevo`, `BREVO_API_KEY`, `EMAIL_FROM` (the exact
   verified mailbox), and `EMAIL_TIMEOUT=8`. No endpoint URL is configurable.
6. Disable click/open tracking and message-content retention where the provider's
   current account settings support it. Never publish provider logs containing
   links/addresses. Provider operators necessarily receive the message contents.
7. After explicit approval for live testing, use a disposable invited account and
   confirm verification and recovery delivery, including one recipient other
   than the Brevo login mailbox. Check spam folders and the actual rewritten From
   address. Preserve fragment links; a rewriting/tracking issue blocks launch.

## Delivery and token semantics

Certificate and hostname validation are enabled. Environment proxies, redirects
and automatic retries are disabled. There are at most two simultaneous email
transports. The HTTPS adapter has a total 1–15-second deadline and reads at most
16 KiB of raw response data. Only a 201 response with a nonempty message ID counts
as provider acceptance, which is not inbox-delivery confirmation.

Authentication, sender/request, throttling, connection and ambiguous errors are
reported only as sanitized event categories. Bodies, keys, recipients and action
links are never included in application diagnostics. No automatic paid fallback
or queue exists. There are at most 20 lifecycle requests globally/day in the free
profile and five/address/day; unsuccessful/unknown-address requests consume the
same persistent request budgets.

The old valid token remains installed while a replacement is sent. Only after
acceptance does a locked compare-and-swap replace it. Account/password changes,
old-token consumption, or a competing replacement prevent installation. A timeout
or uncertain acceptance can therefore produce a message with an unusable new
link; the previous valid link remains usable. Request another link manually if
necessary. SMTP uses this same lifecycle behavior, without changing its existing
TLS or configuration interface. Verification remains mandatory; no test outbox
or token bypass is exposed over HTTP.
