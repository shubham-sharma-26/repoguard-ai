# Phase 7 methodology, grounding rubric and reproduction

## Scope and frozen research lineage

`baseline-integrity.json` hashes the original benchmark, original methodology and
every Phase 6 research file. Final verification confirmed they were unchanged.
The Phase 6 SQLite index was opened read-only and backed up to a separate Phase 7
evaluation database. No model acquisition, dependency installation or provider API
request occurred in this phase. The pinned BGE revision remains
`5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, with the same normalization, CLS pooling,
query prefix and 384 dimensions.

Only three distinct repository/commit pairs were available in the original eight
analyses plus the isolated live analysis. Six saved job-portal analyses share the
same commit; they are not six independent datasets. No new repository was silently
substituted. The 45-question benchmark therefore holds out **questions on known
repositories**, not repositories. It was authored by the development agent after
seeing Phase 6 and is not independent human validation.

The new cases were written from manually inspected saved source before running
their retrieval rankings. They focus on different behaviors/ranges rather than
paraphrasing original questions: signing extension interfaces, key derivation,
network time budgets, middleware/body limits, migration/CI details, bootstrap
connections, visibility controls, routing inconsistencies and display behavior.
Component/interface purpose and capability limitations are included; new general
project-purpose validation on unseen repositories remains unavailable.

`heldout-benchmark.json` contains 15 questions per repository: 13 answerable and
two unanswerable, totaling 39 and six. Every positive evidence range has a hash
of LF-joined saved source lines and manually inspectable expected facts.
`benchmark-freeze.json` records the pre-ranking hash and timestamp. The evaluator
verified this hash before every arm. No relevance labels, ranking weights,
thresholds or context budgets were tuned after inspecting held-out results.

## Retrieval protocol

The complete candidate corpus is unchanged: ItsDangerous 45 chunks, RepoGuard 128,
job portal 48. Model-version-aware cache reuse covers all 221 chunks. All four
arms have identical corpus hashes, benchmark hashes and context settings:
8,000 characters per chunk, 12,000 total context characters, similarity threshold
0.2, RRF constant 60, requested K=1/3/5/10. The symbol-boost weight remains the
Phase 6 value of 16. No reranker was added. Evidence expansion is tested in the
generation path, **not applied to the four original ranking arms**.

Recall counts a gold range only when the union of exact-path returned ranges
covers all its lines. Precision@5 is gold-overlapping returned chunks divided by
actual returned chunks, up to five. MRR@10 uses the first gold-overlapping chunk.
These overlap judgments are not exhaustive relevance annotations and do not
measure entailment. Positive means are over 39 answerable questions. Six
unanswerables have null ordinary metrics; returning a chunk does not establish
answerability. All four multi-file questions require every gold range for
complete coverage; all methods achieved 2/4 at K=10.

The inherited bounded-context protocol may return fewer than K chunks and can
change fusion ordering as K changes. Thus Recall@3 can exceed Recall@5 for an arm;
these are separately assembled contexts, not prefixes of one immutable rank list.
The report gives returned count min/median/max per K; JSON gives every question's
exact counts/ranges. Budget-truncated fragments containing no complete line
remain counted as nonrelevant returned fragments under the inherited protocol.
At K=5 these occur in HI08 lexical, HJ10 semantic and HR11 hybrid. Their recorded
complete range has end < start; they are not valid citations. Phase 7 generation
expansion rejects such fragments. Previous results were not rewritten to hide
this limitation; a revised rank-list metric protocol would be a separate study.

Warm timing uses a warmup and five K=5 repetitions per question, recomputing
query embeddings. Median/P95 pool 225 samples, including unanswerables; P95 is
nearest-rank. CPU load/Windows scheduling are not isolated. Model loading and
cached-index processing are recorded separately. No OS-cache cold benchmark or
live generation latency was measured. BGE's 512-token truncation and the existing
80-line chunks are retained as known representation limitations.

Differences from Phase 6 averages reflect different questions; they are not
before/after gains in retrieval code. All raw results are immutable per output
filename. A separate genuinely new repository set and independent review remain
necessary before final research claims or default promotion.

## Structured claim generation and conservative checking

The Gemini JSON schema now requests an array of atomic claims, each containing
`text`, `type` (`source_fact` or `inference`), citation IDs and an optional
limitation. Optional symbol lists and exact static graph endpoint/type tuples
allow explicit structural checks. Every substantive claim needs citations; an
inference needs a nonempty limitation. The existing 900-token bound remains.
SDK schema construction was checked locally; no live execution of the revised
contract is claimed. Legacy `{answer,citations}` responses remain accepted and
are labeled internally as untyped, not silently reclassified as observed facts.

The public frontend response still contains `answer`, `citations`, generation and
provider status fields. Internal claims/audits are not new API fields. Good claims
are rendered into existing answer text; malformed/unsupported claims are omitted
with a general evidence limitation. If no usable claim remains, existing local
fallback applies. Provider errors retain sanitized diagnostics. The existing
`evidence_sufficient` field is not a semantic confidence or factuality score.

Checks include strict reference IDs, uniqueness, selected commit, safe manifest
paths and complete stored coverage of cited lines. Named repository definitions
must be present at a cited declaration, not merely imported. Obvious invented
compound class names and explicitly named functions are rejected. HTTP methods
must match literal route declarations. Claimed relationships require exact
validated graph endpoints/type and coverage of their source evidence. Static
graph edges never establish actual deployed execution. Inference limitations
are required but their adequacy still needs human judgment.

These checks are conservative heuristics. They can over-reject legitimate
external/type names, generic words matching local symbols, or assertions whose
implementation is not selected. A declaration alone does not entail every
behavioral assertion about it. Text and route matching are structural tests,
not semantic proof. The controlled false assertion that URL-safe serialization
"always compresses" passes structural checks, even though compression is
conditional in the source. The recorded broad web-primary-purpose statement
also cannot be disproved by these structural checks. No factuality percentage or
claim of improved live Gemini accuracy is reported.

## Bounded evidence expansion

The generation path may reserve space for up to three chunks containing named
definitions and one-hop validated non-import graph neighbors for architecture,
workflow, security or persistence questions. Original chunks fill remaining
space. It reads only the selected persisted snapshot, at most ten output chunks,
up to 4,000 characters per proposed expansion chunk and the same total budget.
Partial final lines, unsafe/foreign evidence and ranges without complete stored
coverage are rejected. No workspace source is substituted. Imports remain
distinct from execution relationships; documentation/tests are not blanket-filtered.

The prompt includes only fully covered profile observations and graph evidence.
It is serialized as complete JSON rather than sliced mid-document. Evidence is
removed if necessary to fit the existing request-character bound; removed IDs
are unavailable for generation validation. Symbol boosting remains opt-in in
experiments and is not promoted to a production ranking default.

## Human claim-support rubric

Annotate atomic propositions against the **actually supplied** ranges, separately
from supplemental source elsewhere in the snapshot. Use these labels:

| Label | Review rule |
| --- | --- |
| Fully supported | Every substantive part, scope and condition follows from supplied evidence; no deployment/runtime extrapolation. |
| Partially supported | Some content is supported, but a component, condition, scope or source is missing. |
| Unsupported | Supplied evidence does not establish the proposition; plausibility is insufficient. |
| Contradictory | Evidence directly conflicts with the proposition, such as conditional compression versus "always". |
| Correctly qualified inference | Interpretation is explicitly labeled, grounded in cited facts and qualified by the relevant missing evidence. |
| Appropriate abstention | Required evidence is absent and the response states the limit without inventing repository/deployment facts. |

Record claim index/text/type, expected-fact IDs, supplied citations, exact
supporting/contradicting ranges, uncertainty adequacy, structural result, human
label, rationale, reviewer and adjudication. Citation existence and location
validity are separate binary checks, never substitutes for support. Two reviewers
should label blinded outputs and resolve disagreements before aggregate reporting.
Current examples are a single engineering review, not independent annotation.

`claim-support-examples.json` contains the old answer and controlled mocks.
`structural-validation.json` is a reproducible replay. The TimedSerializer
implementation was outside its cited 1–80 excerpt, so that assertion is omitted.
The counterexample compression claim shows the checker boundary explicitly.
The empty-claim mock produces local, insufficient-evidence fallback for an
unanswerable production-KMS question. No new live answers were generated.

## Indexing reliability

One measured offline attempt used all 128 RepoGuard chunks with the normal
32-item embedding batches and 20-second request deadline. It timed out at
20.008 seconds and returned zero completed result vectors. Waiting for the
already-running ONNX executor thread during CLI shutdown took total wall time
to 32.396 seconds. Cancellation does not terminate a running native inference
thread. This is not a measurement of HTTP response time.

Core analyzer regression tests cover both provider failure and timeout. Analysis
still has status completed, usable chunks/symbols and embedding_status error,
and it persists successfully in isolated SQLite. Existing original history was
not involved. The failure therefore does not invalidate repository analysis, but
the current all-or-nothing embedding stage loses unreturned partial work.

Recommend separating optional indexing from core analysis as an explicit,
resumable local indexing action. Reuse the existing bounded cache/indexer;
complete/persist the core snapshot first and update vector readiness only when
validated indexing finishes. A supported application backfill interface and
status/cancellation semantics need a separate implementation decision. This
phase adds no workers, Redis, migrations or automatic backfill. Merely increasing
the timeout does not solve native-thread cancellation or large-job reliability.

## Reproduction (PowerShell, repository root)

The model and optional packages are already installed; no download is needed.
Use fresh output names because the tools refuse to overwrite results:

```powershell
$db = 'backend\.test-tmp\grounding-20261209\evaluation.db'
$bench = 'docs\research\phase7\heldout-benchmark.json'
$freeze = 'docs\research\phase7\benchmark-freeze.json'
$out = 'backend\.test-tmp\grounding-reproduce'
.\.venv\Scripts\python.exe backend\scripts\evaluate_retrieval.py --mode lexical --database $db --benchmark $bench --freeze $freeze --output "$out\lexical.json"
.\.venv\Scripts\python.exe backend\scripts\evaluate_retrieval.py --mode semantic --database $db --benchmark $bench --freeze $freeze --output "$out\semantic.json"
.\.venv\Scripts\python.exe backend\scripts\evaluate_retrieval.py --mode hybrid --database $db --benchmark $bench --freeze $freeze --output "$out\hybrid.json"
.\.venv\Scripts\python.exe backend\scripts\evaluate_retrieval.py --mode hybrid --symbol-boost --database $db --benchmark $bench --freeze $freeze --output "$out\hybrid-symbol.json"
.\.venv\Scripts\python.exe backend\scripts\evaluate_claim_structure.py --output "$out\claim-structure.json"
```

The isolated evaluation database is not an application database replacement.
For a fresh evaluation copy use `--source-db backend\repoguard.db` and
`--source-db backend\.test-tmp\live-integration-20261209\live-analysis.db` on the
first command with a new database path. Missing IDs/hashes stop evaluation.
The benchmark authoring script refuses to rewrite frozen judgments. The indexing
measurement script similarly refuses an unnecessary repeated measurement.

Engineering verification from backend:

```powershell
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m ruff check app tests migrations scripts --no-cache
```

Final full run: **271 tests passed**, five existing deprecation warnings. Ruff
passed for the requested scope plus scripts. No frontend build was needed:
frontend code and public response schema remain unchanged. Original eight
analyses, Phase 6 files, benchmark hashes and model revision were preserved.
