"""Offline benchmark runner. Refuses missing snapshots, changed gold, or overwritten results."""

import argparse
import hashlib
import importlib.metadata
import json
import platform
import sqlite3
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import Settings
from app.schemas import AnalysisResult
from app.services.rag import _retrieve
from app.services.retrieval_evaluation import metrics, percentile

ROOT = Path(__file__).resolve().parents[2]


def load_snapshots(benchmark, sources, destination):
    found = {}
    for path in sources:
        if not path.exists():
            continue
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            for ident, payload in db.execute("SELECT id,payload FROM analysis_runs"):
                if ident in {s["analysis_id"] for s in benchmark["snapshots"].values()}:
                    found[ident] = payload
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(destination) as db:
        db.execute("CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        for ident, payload in found.items():
            db.execute("INSERT OR IGNORE INTO snapshots VALUES (?,?)", (ident, payload))
        rows = dict(db.execute("SELECT id,payload FROM snapshots"))
    analyses = {}
    for alias, meta in benchmark["snapshots"].items():
        if meta["analysis_id"] not in rows:
            raise ValueError(f"Required snapshot unavailable: {alias} {meta['analysis_id']}")
        a = AnalysisResult.model_validate_json(rows[meta["analysis_id"]])
        if a.commit_sha != meta["commit_sha"]:
            raise ValueError(f"Commit mismatch: {alias}")
        analyses[alias] = a
    for case in benchmark["cases"]:
        for e in case["evidence"]:
            lines = {}
            for c in analyses[case["snapshot"]].chunks:
                if c.path == e["path"]:
                    lines.update(enumerate(c.text.splitlines(), c.start_line))
            text = "\n".join(lines[i] for i in range(e["start_line"], e["end_line"] + 1))
            if hashlib.sha256(text.encode()).hexdigest() != e["sha256"]:
                raise ValueError(f"Ground-truth hash mismatch: {case['id']}")
    return analyses


def summarize(rows):
    answerable = [r for r in rows if r["answerable"]]
    multi = [r for r in answerable if r["multi_file"]]
    return {**{f"recall@{k}": statistics.mean(r["metrics"][str(k)]["recall"] for r in answerable)
               for k in (1, 3, 5, 10)},
            "precision@5": statistics.mean(r["metrics"]["5"]["precision"] for r in answerable),
            "mrr@10": statistics.mean(r["metrics"]["10"]["rr"] for r in answerable),
            "multi_file_all@10": statistics.mean(r["metrics"]["10"]["all_evidence"] for r in multi) if multi else None,
            "median_ms": statistics.median(t for r in rows for t in r["warm_ms"]),
            "p95_ms": percentile([t for r in rows for t in r["warm_ms"]], .95),
            "answerable_count": len(answerable), "unanswerable_count": len(rows) - len(answerable)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["lexical", "semantic", "hybrid"], default="lexical")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-db", type=Path, action="append", default=[])
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--symbol-boost", action="store_true", help="Separate development arm; defaults remain unchanged")
    parser.add_argument("--benchmark", type=Path, default=ROOT / "docs/retrieval-benchmark.json")
    parser.add_argument("--freeze", type=Path, help="Verify a frozen benchmark hash before ranking")
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Refusing to overwrite a recorded experiment.")
    path = args.benchmark
    if args.freeze and hashlib.sha256(path.read_bytes()).hexdigest() != json.loads(
        args.freeze.read_text(encoding="utf-8")
    )["sha256"]:
        raise SystemExit("Frozen benchmark changed; refusing evaluation.")
    benchmark = json.loads(path.read_text(encoding="utf-8"))
    analyses = load_snapshots(benchmark, args.source_db, args.database)
    config = Settings(_env_file=None, rag_provider="local", openai_api_key=None, gemini_api_key=None)
    provider = None
    metadata = {}
    if args.mode != "lexical":
        from app.services.embedding_index import index_snapshots
        from app.services.local_embeddings import LocalEmbeddingProvider
        provider = LocalEmbeddingProvider(args.model_dir)
        started = time.perf_counter()
        provider.load()
        metadata["model_loading_seconds"] = time.perf_counter() - started
        started = time.perf_counter()
        analyses, index_meta = index_snapshots(analyses, provider, args.database)
        metadata.update(index_meta)
        metadata["indexing_seconds"] = time.perf_counter() - started
        metadata["model"] = provider.embedding_model
        metadata["runtime_versions"] = {p:importlib.metadata.version(p)
                                        for p in ("numpy", "onnxruntime", "tokenizers")}
        config = config.model_copy(update={"rag_embedding_model": provider.embedding_model,
                                            "rag_embedding_dimensions": provider.dimensions})
    rows = []
    for case in benchmark["cases"]:
        a = analyses[case["snapshot"]]
        cold = time.perf_counter()
        query = provider.encode_query(case["question"]) if provider else None
        cold_query_ms = (time.perf_counter() - cold) * 1000
        def retrieve(k, q=query, a=a, case=case):
            cfg = config.model_copy(update={"rag_retrieved_chunks": k})
            kwargs = {"retrieval_mode": args.mode} if provider else {}
            if args.symbol_boost:
                kwargs["symbol_boost"] = True
            chunks, actual = _retrieve(a, case["question"], q, cfg, **kwargs)
            # A character budget may clip the last line. Never count a partial line as covered.
            complete = []
            for c in chunks:
                original = next(x for x in a.chunks if x.path == c.path and x.start_line == c.start_line)
                original_lines = original.text.splitlines()
                lines = c.text.splitlines()
                if lines[-1] != original_lines[len(lines) - 1]:
                    c = c.model_copy(update={"end_line": c.end_line - 1})
                complete.append(c)
            return complete, actual
        retrieved = {}
        scores = {}
        actual_modes = []
        for k in (1, 3, 5, 10):
            chunks, actual = retrieve(k)
            actual_modes.append(actual)
            retrieved[str(k)] = [dict(path=c.path, start_line=c.start_line, end_line=c.end_line) for c in chunks]
            scores[str(k)] = metrics(chunks, case["evidence"], case["answerable"])
        retrieve(5)
        timings = []
        for _ in range(5):
            started = time.perf_counter()
            q = provider.encode_query(case["question"]) if provider else None
            retrieve(5, q)
            timings.append((time.perf_counter() - started) * 1000)
        rows.append(dict(id=case["id"], repository=case["snapshot"], answerable=case["answerable"],
                         multi_file=len({e["path"] for e in case["evidence"]}) > 1,
                         metrics=scores, retrieved=retrieved, warm_ms=timings,
                         first_query_embedding_ms=cold_query_ms, actual_modes=actual_modes,
                         fallback_events=0))
    result = dict(mode=args.mode, symbol_boost=args.symbol_boost,
                  benchmark_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  python=sys.version, platform=platform.platform(), config={"context_chars":12000,"chunk_chars":8000,
                  "min_similarity":config.rag_min_similarity,"fusion_constant":60},
                  candidate_chunks={key:len(a.chunks) for key,a in analyses.items()},
                  candidate_sha256={key:hashlib.sha256(json.dumps([
                      [c.path,c.start_line,c.end_line,c.text] for c in a.chunks
                  ],ensure_ascii=True).encode()).hexdigest() for key,a in analyses.items()},
                  snapshot_commits={key:a.commit_sha for key,a in analyses.items()},
                  dependencies={p:importlib.metadata.version(p) for p in ("httpx", "pydantic")},
                  metadata=metadata, summary=summarize(rows),
                  returned_chunks={str(k):{"min":min(r["metrics"][str(k)]["returned"] for r in rows),
                                           "median":statistics.median(r["metrics"][str(k)]["returned"] for r in rows),
                                           "max":max(r["metrics"][str(k)]["returned"] for r in rows)}
                                   for k in (1,3,5,10)},
                  per_repository={key:summarize([r for r in rows if r["repository"]==key]) for key in analyses},
                  questions=rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
