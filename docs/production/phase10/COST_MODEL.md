# Operating cost model — Phase 10

This is a budgeting worksheet, not a vendor quote or final product pricing. No resources were purchased. No live generation/email/embedding API requests were made. No monthly dollar total is asserted because hosting region, operator, traffic, token mix, taxes and actual provider are undecided.

## Separate cost drivers

| Component | Model input | Evidence / uncertainty |
| --- | --- | --- |
| Fixed API/web host | monthly CPU/RAM allocation + disk + transfer | 51.11 process CPU seconds over 31.32 wall seconds for the entire fixture harness; not monthly demand or model inference cost |
| Database | local SSD volume or managed PostgreSQL baseline, IOPS and backup charges | SQLite fixture verified; PostgreSQL runtime not verified |
| Stored repositories | retained snapshot bytes × analyses × replica/backup factor | Actual corpus needed; 32-line test snapshots are not representative |
| Ingestion | attempts × archive download/CPU cost | Existing download cap 30 MB/archive, source processing bounds retained; no live ingestion measured here |
| Local embeddings | newly indexed chunks × measured real seconds/chunk × host CPU unit cost | Current experiment used mock vectors; do not use 0.46–0.53s as BGE throughput |
| AI generation | actual input tokens × input rate + actual output tokens × output rate, plus attempted/late charged outcomes | No new tokens generated. Existing usage tracks nullable actual token metadata, fallback and attempted/actual provider separately |
| Email | verification + resend + reset + notifications × chosen delivery rate, including minimum tier | Not connected; delivery/reputation and abuse limits required |
| Backup/monitoring | retained GB × copies/unit rate + log storage/alerts | Local structured logs exist; retention/restore/alert infrastructure not deployed |

Monthly total = fixed host + database + storage + egress + generation + email + backup/monitoring. Avoid double-counting CPU for embeddings if already paying for a fixed host; instead reserve headroom and account for contention. Local inference has infrastructure cost even without an embedding API bill. Capacity must include two 64MiB Argon2 operations, model/runtime, source parsing, filesystem cache and concurrent results. The 231.5MiB harness peak omitted real BGE and full repositories; it is not a production RAM minimum.

For each pilot day record source-free counts, actual vector chunks/seconds, real model peak RSS, archive bytes, attempts/failures, provider token metadata and disk growth. Calculate unit costs only after recording the relevant actual quantities. Unknown token usage is null, not zero. Provider timeout/local fallback may still incur an external generation charge; reservations and actual receipts must not be conflated.

## Beta spending controls (proposal)

Start invitation-only, at most five active pilot users as an operational cap, not a performance guarantee. Proposed Free-beta limits: 2 analysis attempts/day, 10 local questions/day, 256 new chunks/day, 2 index attempts/day, 3 stored analyses; maintain global two analyses/one index job/two concurrent password operations. Current shipped Free/Pro entitlements are unchanged. Explicit indexing rather than automatic historic backfill keeps CPU predictable. External AI remains off by default; operator budget and per-question consent are required before enabling it. Payment processing and final pricing are not implemented.

A 2-vCPU/4-GiB single-host evaluation target is a planning hypothesis for later real-model testing, not a verified requirement or hosting recommendation. Choose actual capacity after native-model/interference/load tests and obtain a region-specific quote. Do not extrapolate local Windows timing directly to a Linux cloud instance.

## Email provider options for later approval

The interface is provider-independent; the only adapter implemented is an in-memory test outbox. Evaluate sender authentication, bounce/suppression handling, region/privacy terms, transactional delivery, webhook signature verification, spending caps and retention before choosing. Resend or Postmark may suit a small transactional pilot; SES is another option when its operational setup fits the host. No provider account, credentials or service was connected.

Consult current primary sources before budgeting: [Resend pricing](https://resend.com/pricing), [Postmark pricing](https://postmarkapp.com/pricing), [SES deliverability requirements](https://docs.aws.amazon.com/ses/latest/dg/send-email-concepts-deliverability.html). Pages were consulted for planning; this worksheet intentionally does not freeze changing tiers or claim free production delivery. The preferred provider decision remains with the operator.
