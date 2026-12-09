# Phase 8: reliable indexing and trusted JS/TS checks

Implemented 2026-12-09. No dependency changes, model downloads, live repository requests, external generation/embedding calls, database migrations, or original history writes.

## Indexing architecture

Previously core ingestion awaited one embedding workload under the normal 20-second request deadline; the Phase 7 recorded 128-chunk job took approximately 32.4 seconds including executor shutdown and returned zero vectors. Core analysis now performs extraction, scanners, profile construction and persistence without encoding documents. A configured provider gives the immutable analysis an initial `not_indexed` status. Lexical retrieval is immediately available.

Explicit local-only indexing runs in one dedicated worker thread with no job queue, Redis or worker service. Start/status/cancel are synchronous FastAPI endpoints dispatched off the asynchronous request loop. Q&A reads the sidecar in a thread and overlays vectors on an in-memory copy. Saved payloads remain immutable. Existing API response shapes and existing stored vectors remain usable. New endpoints are additive. New external-provider document indexing is intentionally not exposed.

Durable progress and batches use application-owned files in `backend/.semantic-index/`, configurable through `SEMANTIC_INDEX_DIR`. This is a separate index, not a SQL schema change. Back up this directory alongside the database if vectors must survive relocation. Losing the sidecar loses only derived vectors. Do not put it inside repository archives or an untrusted shared directory. Atomic temporary writes, fsync, replace, bounded Windows sharing retries and extended Windows paths protect completed batches. New writes never rewrite existing analysis records.

Each batch contains at most four vectors. Work is bounded to 2,000 snapshot chunks and one active job across processes sharing this directory, using an OS-released exclusive file lease. A second snapshot receives HTTP 409 rather than entering a queue; repeated start of the active snapshot is idempotent. Cache identity includes analysis ID, commit, path, exact range, redacted excerpt hash, full model/revision identity, dimensions and encoding-policy version. Corpus/dimension mismatches refuse resume. A different model revision gets an isolated index. Invalid, nonfinite, zero or incompatible vectors are missing work, never ranking inputs. Completed batches are validated on read. No source excerpts are stored in the sidecar.

Cancellation is cooperative between batches: an in-flight native inference finishes and persists its batch. Shutdown requests cancellation and joins the worker through `asyncio.to_thread`; restart retains batches and requires explicit resume. An OS process death releases the lease. No historical backfill starts automatically. A native library hang cannot be forcibly interrupted by this thread architecture: strict hard termination would require process isolation, not an unsafe thread kill. Operator disk-full/corrupt-directory recovery and long-excerpt worst-case performance still need production testing.

## Lifecycle and UI

| State | Meaning |
|---|---|
| not_indexed | No usable sidecar vectors; local configuration may be absent. |
| indexing | Active lease/job; completed batches are already usable. |
| partially_indexed | Some valid vectors, interrupted operation or incomplete/corrupt ready index. |
| ready | Every eligible chunk has a compatible vector, not every repository file. |
| failed | Encoding failed or metadata mismatch; existing compatible batches retained. |
| cancelled | Stopped between batches; explicit resume encodes missing chunks. |

Status exposes completed, eligible and total chunks, model identity and pending cancellation. Eligible means nonblank text with a complete retained source range. The Q&A panel adds start/resume, cancel and actual progress; no fake stages or percentages. Existing retrieval badges show the actual lexical/semantic/hybrid mode. Provider messages add sidecar coverage and retain existing failure diagnostics. Incomplete indexes can use existing hybrid retrieval over available vectors plus lexical evidence; they are never labeled complete. Missing vectors leave lexical retrieval available. Native query inference shares the adapter lock, so semantic query latency can include an indexing-batch wait.

Endpoints: `GET /api/analyses/{id}/index`, `POST /api/analyses/{id}/index`, `POST /api/analyses/{id}/index/cancel`. Offline demo indexing is refused; demo Q&A remains local. Stored report/export embedding status remains historical; live indexing status belongs to the new endpoint and Q&A panel.

## Measurements

Windows 11 build 26300, Python 3.13.7, existing ONNX CPU adapter, two intra-op threads, batch four. Model: `BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a:onnx-fp32:cls:l2:512:qprefix-v1`. Cold model load: 1.624 s. Index measurements use the already loaded model. Timings include sidecar I/O, polling and one concurrent lexical answer; core time includes profile generation and isolated SQLite persistence.

The fixture archive uses one three-line trusted JavaScript function per file. HTTPX MockTransport supplies metadata, commit and ZIP; actual source parsing, trusted scanners and persistence run. Python scanners have no applicable files. JS/TS scanning is capped at 100 files per language, and larger fixture coverage is marked partial. These are not live-network measurements or realistic long-excerpt throughput estimates.

| Chunks | Core + persist (s) | Index (s) | Vectors | Chunks/s | Concurrent lexical answer (s) |
|---:|---:|---:|---:|---:|---:|
| 32 | 0.604 | 0.725 | 32 | 44.2 | 0.017 |
| 128 | 0.158 | 3.144 | 128 | 40.7 | 0.027 |
| 256 | 0.262 | 6.788 | 256 | 37.7 | 0.049 |
| 512 | 0.552 | 14.433 | 512 | 35.5 | 0.073 |

Every final state was ready; a ready start produced no batch rewrites. Real-model cancellation stopped at 8/32, retained 8 after constructing a new indexer, then completed 32/32 in 0.844 s. A separate mocked subprocess regression terminates the process during its second batch and verifies four durable vectors, lease recovery and encoding only eight missing vectors. Controlled failure, duplicate, cancellation and shutdown regressions also pass.

Windows working-set sampling returned no usable samples (`null`); no memory numbers are claimed. Initial diagnostic runs exposed Windows atomic-file sharing/path issues; the successful recorded run follows those fixes. No inference that Phase 7 long-excerpt throughput improved is justified: the benefit established here is separate core completion and durable resumability. For longer jobs, batch four bounds inference inputs and partial work remains persisted without a whole-job deadline.

## JS/TS scanner decision

ESLint is not declared in the frontend manifest. An isolated trusted ESLint runtime, plugin/version policy and TypeScript parser would add tooling and supply-chain maintenance. Type-aware rules also need a controlled type environment and must never load repository modules/configuration. This phase uses already installed Tree-sitter JavaScript, TypeScript and TSX grammars, no repository configurations, plugins, dependencies or scripts. No type-checking or taint analysis is claimed.

| Rule | AST condition | Safe examples and limits |
|---|---|---|
| RGA-JS-001 | Direct identifier call `eval` or `Function`, or `new Function`. | Comments/string content ignored; shadowed identifiers may still warn; aliases/member calls are not traced. |
| RGA-JS-002 | Non-string right side assigned to dot-property `innerHTML`/`outerHTML`. | Static string assignments skipped; sanitizer knowledge, computed properties and React dangerouslySetInnerHTML are not implemented. |
| RGA-JS-003 | Non-string first argument to an explicitly imported named `exec`/`execSync` from Node child_process, including import aliases. | Static strings, local unbound exec and execFile skipped; namespace/CommonJS imports and shadowing are not resolved. |

All are medium-severity potential risks requiring source/manual review, never confirmed vulnerabilities. Fixed messages do not echo code, literals or secrets. No hardcoded-secret rule or broad quality-rule set was added. Comments and strings that merely resemble dangerous source do not match. Malformed/recovered parses produce no findings. Unsupported extensions remain unscanned. Limits: first 100 files per language, maximum 5,000 combined JS/TS findings; truncation/malformed input yields partial coverage. `analyzed_limited_rules` explicitly means only these three checks. Python keeps its existing Ruff/Bandit policy.

Findings preserve scanner/rule IDs, exact paths/ranges and test/fixture context. Exact duplicates combine. Ingestion discards JS/TS findings outside retained snapshot evidence. Canonical report classification recognizes RepoGuardJS as security review and existing recommendations add rule-specific alternatives and verification steps. Report structure, printing and styling are unchanged. Existing snapshots do not acquire new findings retroactively. Controlled fixtures are inline in `backend/tests/test_javascript_scanner.py` and are parsed, never executed.

## Verification

- PASS: full backend suite run once: **288 passed, 5 deprecation warnings, 32.97 s**. Log: `backend/.test-tmp/phase8-full-pytest.log`.
- PASS: after that full run, final resource review added the explicit 5,000-result scanner cap and one regression. Final focused scanner run: **10 passed**. The full suite was not repeated after this bounded-output guard.
- PASS: indexing regression module: **8 passed**, including a real process termination with mocked encoding.
- PASS: Ruff `backend/app backend/tests backend/migrations backend/scripts`.
- PASS: frontend production build (TypeScript + Vite), 351.69 kB JS / 105.83 kB gzip; Prettier on all three changed frontend sources.
- PASS: API integration tests exercise explicit start/status/cancel and lexical Q&A during indexing; existing suite covers original API contracts.
- PASS: hashes of both original SQLite files unchanged, original eight analysis IDs unchanged; 24 frozen Phase 6/7 and original benchmark artifacts unchanged. See `preservation-verification.json`.
- BLOCKED: focused browser smoke test. Browser extension host unavailable; native Chrome target reported user input, failed accessibility capture and returned a different active window. UI interaction stopped to preserve other work. No browser-control or console success claimed; no screenshot evidence captured.
- NOT VERIFIED: external AI, external embedding APIs, live GitHub, PostgreSQL deployment, cross-host file leases and hard native inference hangs. No dependency installation or model download occurred.

## Phase 8 files changed

This list describes this phase only; earlier dirty/untracked work is preserved.

- `.gitignore`: sidecar index exclusion.
- `backend/app/core/config.py`: optional sidecar directory.
- `backend/app/main.py`: lifecycle, additive index endpoints and in-memory Q&A overlay/coverage messages.
- `backend/app/services/analyzer.py`: remove blocking document embeddings; trusted JS/TS integration and coverage.
- `backend/app/services/embedding_index.py`: extract identical cache-key helper for reuse; Phase 6 cache identity unchanged.
- `backend/app/services/semantic_indexing.py`: new bounded durable worker.
- `backend/app/services/javascript_scanner.py`: three trusted AST checks.
- `backend/app/services/repository_profile.py`: contextual JS/TS recommendations.
- `backend/app/services/reporting.py`: scanner category recognition only; no document layout changes.
- `backend/tests/test_claim_grounding.py`: update two core-analysis cases for intentionally deferred encoding.
- `backend/tests/test_phase8_indexing.py`: eight new indexing regression cases.
- `backend/tests/test_javascript_scanner.py`: ten scanner and integration cases.
- `backend/scripts/evaluate_phase8_indexing.py`: no-network reproducible isolated experiment.
- `frontend/src/App.tsx`, `frontend/src/types.ts`, `frontend/src/SemanticIndexControls.tsx`: minimal index controls and additive client types.
- `frontend/tsconfig.tsbuildinfo`: build-generated existing file.
- `docs/research/phase8/`: report, preservation manifests/checks and actual measurements.
- `backend/.test-tmp/phase8-*`: isolated databases, sidecars and logs; large/generated vectors are outside source scope. Temporary Vite helper removed; test servers stopped.

## Reproduction and startup

From repository root in PowerShell (commands do not modify `.env`):

```powershell
$env:RAG_PROVIDER = "local"
$env:EMBEDDING_PROVIDER = "local"
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

In another terminal, from repository root:

```powershell
Set-Location frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5174
```

Explicitly select one snapshot; no backfill loop:

```powershell
$base = "http://127.0.0.1:8001/api"
$history = Invoke-RestMethod "$base/analyses"
$history | Select-Object id, owner, name, commit_sha
$snapshotId = "<selected-snapshot-id>"
Invoke-RestMethod "$base/analyses/$snapshotId/index"
Invoke-RestMethod -Method Post "$base/analyses/$snapshotId/index"
# Check progress or request cooperative cancellation:
Invoke-RestMethod "$base/analyses/$snapshotId/index"
Invoke-RestMethod -Method Post "$base/analyses/$snapshotId/index/cancel"
# The same start command resumes missing batches.
```

Reproduce controlled experiments from repository root with unique output/work paths (the script refuses overwrite):

```powershell
$runName = Get-Date -Format "yyyyMMdd-HHmmss"
.\.venv\Scripts\python.exe backend/scripts/evaluate_phase8_indexing.py --output "docs/research/phase8/indexing-$runName.json" --work "backend/.test-tmp/phase8-$runName"
.\.venv\Scripts\python.exe -m ruff check backend/app backend/tests backend/migrations backend/scripts
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -q
```

## Next actions

1. Finish focused browser verification when the target window is stable.
2. Exercise longer real-snapshot excerpts and reliable process-memory telemetry in an isolated database; do not compare short fixtures to Phase 7 as equal workloads.
3. Keep one application worker for straightforward operation; validate local filesystem locking before other deployment arrangements. Sidecar storage is designed for a local shared directory, not distributed hosts.
4. If production needs hard per-batch deadlines, design a separately bounded inference process; no distributed services are required.
5. Expand scanner rules only with AST fixtures and measured false-positive review; keep static matches labeled for manual review.
