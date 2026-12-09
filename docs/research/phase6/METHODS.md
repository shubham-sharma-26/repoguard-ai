# Phase 6 methods and reproduction

## Frozen data and scope

The benchmark remains [`../../retrieval-benchmark.json`](../../retrieval-benchmark.json).
All three exact analysis IDs, commits and hashed source ranges were available.
There was no snapshot substitution or ground-truth change. The isolated database
contains 45 ItsDangerous chunks, 128 historical RepoGuard chunks and 48 job-portal
chunks: 221 total. Indexing copies preserve paths, text, ranges, IDs and commits.
`environment.json` records corpus hashes, model hashes and the benchmark hash.

The lexical baseline was recorded before retrieval changes. Its file was never
overwritten. A post-change lexical control reproduced every question's returned
ranges exactly. Raw files are preserved as produced, with supplementary metadata
in `environment.json`; no vectors or large weights are stored in these JSON files.

## Exact metrics

All means are macro averages over the same 27 answerable questions, not averages
over retrieved chunks. Each gold range is one evidence unit. Recall@K counts a
unit only if the union of returned ranges for that exact path covers every line
of the unit. A range requiring multiple chunks must be fully covered. There is
no fuzzy path, current-workspace or same-repository/different-commit matching.
Partially clipped final source lines are excluded from evidence coverage.

Precision@5 counts returned chunks overlapping at least one gold range, divided
by actual chunks returned (at most five); an empty return scores zero. MRR@10
uses the reciprocal rank of the first such overlap, zero if absent. Thus a partial
range can help precision/MRR without satisfying full-unit recall. These are
**gold-overlap proxies**, not exhaustive reviewer relevance judgments: alternative
correct evidence may be missing from the initial labels.

Multi-file complete@10 means all gold ranges are covered for a question whose
gold spans more than one file. There are only four such questions; 0.50 means
2/4, and 0.25 means 1/4. Single-file, multi-range questions remain in normal recall.

The existing source context limits are retained: 8,000 characters per chunk and
12,000 per question. Consequently K is a maximum returned context count, not a
promise of K complete chunks. This is end-to-end **bounded retrieval context**
evaluation, not unlimited raw rank-list evaluation. In particular, the RepoGuard
context often contains only two to five chunks at requested K=10. This helps
explain saturation between Recall@5 and Recall@10. RRF uses the existing 60-rank
constant and top-K candidates from each branch, so different K values can also
change fusion ordering. Neither behavior was tuned using expected answers.

All arms use the same complete 221-chunk corpus, judgments, context limits and
K values (1/3/5/10). Explicit semantic mode excludes lexical scores. Hybrid uses
the existing reciprocal rank fusion. No reranking model was added. A similarity
threshold of 0.2 was retained. All indexed vectors use the same model identity
and dimensions; explicit semantic evaluation never substitutes lexical results.
There were no provider fallback events during completed experiments.

The retained 0.2 threshold is not a calibrated BGE answerability threshold. The
[official BGE model card](https://huggingface.co/BAAI/bge-small-en-v1.5) cautions
that absolute similarity does not establish semantic relevance. Threshold tuning
and abstention calibration require separate development/held-out data.

The three unanswerable questions have null ordinary recall/precision/MRR, and
their returned contexts are recorded separately. No new answer generation ran;
therefore no abstention, answer-correctness or generated-claim-support score is
reported for these experiments.

## Timing, storage and limitations

Each question receives one retrieval warmup and five measured repetitions at
K=5. Each vector repetition recomputes its query embedding (no query cache).
Median/P95 pool 150 samples, including the unanswerable questions; P95 uses the
nearest-rank rule. Timing includes query encoding, ranking, context assembly and
the runner's partial-line check; it excludes model acquisition and index building.
It measures local in-memory retrieval, not HTTP/UI latency.

The recorded first-query embedding times occur **after indexing**, so they are
not a cold model measurement. Fresh-process model loading was separately measured
as 2.389 s for the initial semantic run, 1.209 s for hybrid and 1.532 s for the
development run. OS disk caches were not cleared. Do not describe these as
controlled cold-machine benchmarks. The first index took 94.582 s; later arms
reused all 221 cached vectors (0 newly encoded), with 0.280/0.499 s cache/index
processing respectively. CPU load and Windows scheduling were not isolated.

Raw float32 vector storage is 339,456 bytes (221 x 384 x 4), shared by semantic
and hybrid. The evaluation SQLite database is 4,964,352 bytes, including snapshots,
JSON vectors, the resumable cache and SQLite overhead. JSON is larger than raw
float32, and cached vectors are also included in persisted snapshot payloads.

The 80-line stored chunks are unchanged for fair comparison. BGE truncates at
512 tokens: long chunks can therefore be ranked from only a prefix even though
returned source contains more lines. This is a known representation limitation,
not an excuse to alter gold labels. A later token-aware chunking experiment needs
its own corpus identity and original-line mapping.

All 30 questions are treated as an inspected development evaluation. The prior
suggested within-set holdout is not a basis for final claims after case inspection.
The symbol arm was added after inspecting these results; it is explicitly not
an unbiased test. Build a separately authored and reviewed held-out benchmark on
new repositories before tuning or making research superiority claims.

## Model, environment and installation

- Python 3.13.7, Windows AMD64. Preflight: 15.33 GiB physical RAM, 2.62 GiB
  available RAM, 22.7 GiB free disk. These are observations at preflight time.
- Official `BAAI/bge-small-en-v1.5`, revision
  `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, FP32 ONNX export.
- One acquisition of `onnx/model.onnx` (133,093,490 bytes) and `tokenizer.json`
  (711,396 bytes). Weights match the official pinned repository's LFS SHA-256;
  both local hashes are verified before session creation.
- CPUExecutionProvider only, two intra-op threads, one inter-op thread, four
  inputs per inference batch, a single cached runtime per process. No PyTorch,
  remote model code, pickle loader or repository code execution.
- BGE CLS pooling and L2 normalization; queries receive
  `Represent this sentence for searching relevant passages: `; documents do not.
- Main optional versions: ONNX Runtime 1.23.2, tokenizers 0.22.2, NumPy 2.2.6.
  All 15 optional/transitive additions are pinned in
  `backend/requirements-embeddings.txt`. About 42 MB of wheels were required.
  No existing core dependency was upgraded; `pip check` passed.

The adapter uses only offline files during requests. Missing/invalid files or
embeddings degrade to lexical/local behavior. Model identity includes revision,
pooling, normalization, token window and query-prefix version. Local indexing
caches also include snapshot ID, commit, path, lines, redacted source and character
limit policy. Successful four-chunk batches survive a later failure; a snapshot
is marked ready only after all its chunks validate. Model and dimension mismatches
are rejected. `.models` and evaluation database files are ignored by Git.

Generation/embedding selection are now independent. `EMBEDDING_PROVIDER=auto`
retains legacy selection (OpenAI embeddings only with selected OpenAI generation).
Explicit `none`, `local` and `openai` override that legacy choice. Gemini can use
local query embeddings without an embedding API request. `LOCAL_EMBEDDING_MODEL`
defaults to BAAI/bge-small-en-v1.5; unsupported local model names are rejected.
Existing snapshots without vectors remain lexical and are not silently backfilled.
Live Gemini plus local vectors was not requested again; integration was tested
with mocked generation and query embeddings.

Normal ingestion retains its existing request timeout and chunk caps. On slow or
large repositories local indexing may exceed that budget and fall back; the
offline evaluation indexer does not use that HTTP/request deadline. It is not a
background indexing service. PostgreSQL remains optional and was not exercised
with live pgvector in this phase.

## Commands (PowerShell, repository root)

The environment and model are already installed. For a fresh compatible setup:

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r backend\requirements-embeddings.txt
.\.venv\Scripts\python.exe backend\scripts\download_embedding_model.py
```

The downloader refuses a second acquisition when a manifest exists. It has no
automatic retries and uses a fixed public model origin/revision with TLS enabled.
It never reads API credentials. The adapter never downloads implicitly.

Use fresh output filenames; the evaluator refuses to overwrite recorded results:

```powershell
$evalDb = 'backend\.test-tmp\semantic-reproduce\evaluation.db'
$evalOut = 'backend\.test-tmp\semantic-reproduce'
.\.venv\Scripts\python.exe backend\scripts\evaluate_retrieval.py --mode lexical --database $evalDb --source-db backend\repoguard.db --source-db backend\.test-tmp\live-integration-20261209\live-analysis.db --output "$evalOut\lexical.json"
.\.venv\Scripts\python.exe backend\scripts\evaluate_retrieval.py --mode semantic --database $evalDb --output "$evalOut\semantic.json"
.\.venv\Scripts\python.exe backend\scripts\evaluate_retrieval.py --mode hybrid --database $evalDb --output "$evalOut\hybrid.json"
.\.venv\Scripts\python.exe backend\scripts\evaluate_retrieval.py --mode hybrid --symbol-boost --database $evalDb --output "$evalOut\hybrid-symbol-development.json"
```

Source databases are opened read-only. If a required snapshot or hashed range is
missing/changed, the script stops; it does not replace it with a new analysis.
For the preserved index, use `backend\.test-tmp\semantic-20261209\evaluation.db`.
That database uses evaluation tables and is not a drop-in application database.
Do not point the normal backend at it or replace the original database with it.

To start the existing application without making any remote generation requests:

```powershell
Set-Location backend
$env:RAG_PROVIDER = 'local'
$env:EMBEDDING_PROVIDER = 'local'
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

In another terminal from repository root:

```powershell
Set-Location frontend
npm run dev -- --host 127.0.0.1 --port 5174
```

Use these startup commands only if the existing services are not already running.
For a future authorized Gemini session, set `RAG_PROVIDER=gemini` independently;
this phase made no additional live Gemini or external embedding requests.
No `.env` file was changed. Optional provider selection does not add vectors to
the original eight analyses.

## Claim support and verification

`claim-support-example.json` records the earlier Gemini response, unchanged,
split into six human-reviewed atomic claims. It separates citation existence,
snapshot/location validity, support/partial support/unsupported labels,
contradictions, uncertainty, abstention and expected-fact links. Supplementary
snapshot evidence not supplied to the model is explicitly marked. Initial review
needs an independent second reviewer and adjudication before research scoring.
No string-match or location-validity result is presented as entailment, and no
aggregate factuality score is produced.

Final engineering checks: 247 backend tests passed in one full run, five existing
deprecation warnings; Ruff passed for app, tests, migrations and scripts; pip
dependency consistency passed. Ordinary tests use mocked runtimes, require no
model/network, and cover selection, batching, normalization, mismatches, isolation,
ranking/fusion, fallback, resumable/versioned caching, gold integrity and metrics.
The frontend/API response schemas were unchanged, so no frontend build was run.
All eight original saved analyses remained present. UI/PDF/credentials were not
modified and no Git staging, commits or cleanup were performed.
