# Phase 11 — budget and resource limits

Official documentation checked 2026-12-10; dashboard eligibility/allowances can
change. Zero budget means Free only, no card, paid trial, credits purchase or
automatic upgrade. Suspend at limits. No cloud resources were created.

| Provider | Current documented constraint |
| --- | --- |
| Render Free compute | 0.1 CPU, 512 MB. This is the target, not a measured deployment result. [Compute plans](https://render.com/docs/compute-plans) |
| Render Free operations | 750 instance hours/workspace/month; ephemeral filesystem, idle spin-down, no free shell/persistent disk, blocked SMTP ports. Bandwidth/build overages can bill when a payment method exists; without one, services/builds are suspended. High outbound traffic can also cause suspension. [Free service limits](https://render.com/docs/free) |
| Neon Free | Pricing currently lists 100 CU-hours, 1 GB database storage and 5 GB egress per project, without a card. Older project/docs may show different allowances; the account dashboard is the acceptance authority. [Pricing](https://neon.com/pricing) |
| Brevo Free | 300 sends/day; this app permits only 20 lifecycle requests globally/day, five/address/day. Provider approval and sender eligibility still apply. [Free plan](https://help.brevo.com/hc/en-us/articles/208589409-About-Brevo-s-pricing-plans) |

## Enforced application profile

- One Uvicorn worker, one service instance, eight admitted HTTP connections,
  four sync thread-pool tokens, one Argon2 operation at a time. Argon2 parameters
  remain time cost 3, memory 64 MiB and parallelism 4.
- At most one analysis and one Q&A operation globally; per user two analysis
  attempts/day, 15 Q&A/day and two stored analyses. Global daily analysis/Q&A
  attempts are ten/75. Pro/team activation is disabled in this profile.
- At most ten accounts, exact email admission list, registration closed by default.
- 4 MB archive download ceiling; 150 retained files, 64 KB/file, 1 MB accepted
  source total. Snapshot JSON exceeding 4 MB is rejected before persistence.
  Twenty saved snapshots therefore permit at most roughly 80 MB of payloads,
  excluding indexes, accounts, sessions, usage history and database overhead.
- Python scanners inspect the first ten Python files, with their existing bounded
  output and three-second subprocess timeouts. The coverage limit is reported.
  JS/TS keeps its existing bounded conservative checks. No repository code executes.
- Ninety-second analysis HTTP deadline retains native-work admission until actual
  completion. It is not a forced native kill. A restart can interrupt work; recovery
  marks it appropriately instead of claiming success. Shutdown grace is finite.
- No local BGE/ONNX inference, semantic indexing, external AI calls, model weights,
  Redis or queue in the image. Local/future-upgrade behavior is preserved.
- Direct Neon connections use a three-connection pool, zero overflow, bounded
  connect/checkout/statement/lock waits and certificate/hostname verification.
  Work leases close when idle; liveness polling performs no DB query.

## Actual local measurement

`memory-measurement.json` records a Windows process probe on a controlled
150-file, 960,830-byte archive, real parsers/scanners, lexical Q&A/report and one
concurrent Argon2 operation. It measured a 152,162,304-byte process peak (~145.1
MiB), a 1,131,430-byte snapshot and 11.05 seconds wall time. These are actual
observations on this machine, not estimates of Render performance.

The probe excludes scanner-child peaks, Linux cgroup memory, Neon/network latency
and Render's 0.1-CPU throttling. Docker's daemon was unavailable. **512 MB safety
and analysis latency remain unverified**. Do not extrapolate local CPU timings to
Render. Measure aggregate container RAM during hashing + a near-limit analysis,
Q&A, reports and concurrent rejected requests. Require substantial headroom
(target peak below 400 MiB), no OOM/restart and acceptable user-visible timeouts;
otherwise keep beta closed and report a resource blocker rather than buying RAM.

Usage/session history can grow over time even though snapshots and daily actions
are bounded. Review storage weekly and establish retention/backup deletion before
real users. Avoid continuous readiness probes, which can exhaust Neon compute
allowance. Provider suspension has no paid fallback.
