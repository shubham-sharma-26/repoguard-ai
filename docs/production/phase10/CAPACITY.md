# Capacity ? Phase 10

Status: bounded local fixture experiment completed; production capacity NOT VERIFIED.

One isolated SQLite database per cohort; Starlette TestClient in-process, not TCP/TLS/proxy traffic. Real Argon2 hashing and SQL ownership/quota/usage operations; 32 one-line chunks per user, local lexical Q&A. Core analysis uses a 50ms controlled async fixture (no GitHub). Embeddings use a constant 384-dimensional mock (no actual inference or quality claim). Cohorts are separate bounded bursts, not sustained users. API/auth rate settings raised to 1000/60 per minute to isolate concurrency; these are NOT recommended production settings. Durable quota counters were not reset within a cohort.

P95 uses nearest rank ceil(0.95*N); medians and throughput include successes and admission rejections. One request per user per burst. At N=1 these are single observations, not statistically meaningful percentiles. Full per-workload status counts, throughput and end-of-cohort memory are in [capacity-results.json](capacity-results.json).

| Users | History P95 ms | Source P95 ms | Lexical QA P95 ms | Analysis 201 / 503 | Login 200 / 429 | Usage P95 ms |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 20.1 | 32.7 | 87.1 | 1 / 0 | 1 / 0 | 29.7 |
| 5 | 105.1 | 114.5 | 380.0 | 4 / 1 | 2 / 3 | 135.1 |
| 10 | 228.3 | 260.9 | 885.4 | 7 / 3 | 2 / 8 | 214.8 |
| 20 | 422.9 | 480.6 | 1482.1 | 12 / 8 | 3 / 17 | 446.2 |

All history/source/lexical-QA/usage requests returned 200. Authentication rejected excess simultaneous hashes with 429; analysis rejected excess global work with 503. Accepted analysis counts can exceed the two-slot instantaneous limit across a burst because earlier work finishes before later requests reach admission. No unexpected 5xx or observed database-lock error occurred; this is not a proof of contention-free operation under sustained load. No user queue was created.

Each cohort indexed 32/32 mock vectors, reaching ready in 0.457?0.530 seconds including API/file/SQL overhead. These are not BGE inference times. Indexing occurred as a separate phase, so real indexing interference and semantic/hybrid query latency are NOT VERIFIED by this experiment. Cancellation/resume/restart/model isolation are covered by existing controlled regression tests, not fresh throughput measurements.

Total harness wall time 31.32s; process CPU 51.11s. Whole-process peak working set 231.5 MiB. Final working set 100.0 MiB and private bytes 83.7 MiB. Native Windows process counters; includes test clients/fixtures, real password hashes and libraries; sampled at phase ends with process-lifetime peak, not continuous per-request memory. No real embedding model was loaded. CPU includes account preparation and cleanup and cannot be extrapolated into monthly inference cost.

## Reproduce

From repository root, existing venv and test dependencies:

```powershell
.\.venv\Scripts\python.exe backend/scripts/phase10_capacity.py --output docs/production/phase10/capacity-new-run.json
```

Script refuses an existing output path. It reuses trusted local test fixtures, uses temporary isolated databases and never executes downloaded code. Choose a new output filename; do not overwrite previous research. Stops escalation on unexpected server failures. Docker/TLS/production email, full-sized repositories, long contexts, real ONNX indexing interference, sustained traffic, filesystem/disk exhaustion and PostgreSQL remain unmeasured.

## Conservative beta recommendation

Use an invitation-only pilot after lifecycle/browser/deployment blockers are cleared. Start with at most five active pilot users, two global analyses, one index job and the existing two-password-hash cap; retain fail-fast admission. Five is an operational experiment limit, not a measured supported-user guarantee. Keep external AI off until budget/consent/provider controls are reviewed. Propose a separate free-beta policy of 2 analyses, 10 local questions, 256 new indexed chunks and 2 index attempts per user/day, with 3 stored analyses. This proposal is not applied to existing Free/Pro entitlements. Measure actual full-sized workloads before expanding. Avoid telling users to retry immediately after capacity rejection.
