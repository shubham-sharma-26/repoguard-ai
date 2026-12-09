"""One bounded offline measurement of the normal embedding-stage timeout."""

import asyncio
import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import Settings
from app.schemas import AnalysisResult
from app.services.local_embeddings import LocalEmbeddingProvider
from app.services.rag import embed_chunks

ROOT = Path(__file__).resolve().parents[2]


def main():
    output = ROOT / "docs/research/phase7/indexing-reliability.json"
    if output.exists():
        raise SystemExit("Measurement already recorded; refusing repetition.")
    with sqlite3.connect((ROOT / "backend/.test-tmp/grounding-20261209/evaluation.db").as_uri()+"?mode=ro",uri=True) as db:
        raw = next(payload for payload, in db.execute("SELECT payload FROM snapshots")
                   if json.loads(payload)["name"] == "repoguard-ai")
    a = AnalysisResult.model_validate_json(raw)
    chunks = [c.model_copy(update={"embedding":None,"embedding_model":None}) for c in a.chunks]
    provider = LocalEmbeddingProvider()
    provider.load()
    config = Settings(_env_file=None,rag_provider="local",embedding_provider="local",
                      openai_api_key=None,gemini_api_key=None)
    state = {"snapshot":a.id,"commit":a.commit_sha,"chunks":len(chunks),
             "request_timeout_seconds":config.rag_request_timeout,
             "normal_batch_size":config.rag_embedding_batch_size,"model":provider.embedding_model}
    async def run():
        started = time.perf_counter()
        try:
            async with asyncio.timeout(config.rag_request_timeout):
                result = await embed_chunks(chunks,provider,config)
            state["outcome"] = "completed"
            state["returned_vectors"] = sum(c.embedding is not None for c in result)
        except TimeoutError:
            state["outcome"] = "timeout"
            state["returned_vectors"] = 0
        state["stage_elapsed_seconds"] = time.perf_counter() - started
    started = time.perf_counter()
    asyncio.run(run())
    state["including_executor_shutdown_seconds"] = time.perf_counter() - started
    state["source_database_modified"] = False
    state["note"] = "asyncio cancellation does not terminate an already running ONNX thread; partial embed_chunks output is not committed. Core analyzer handles timeout separately."
    with output.open("x",encoding="utf-8") as stream:
        json.dump(state,stream,indent=2)
    print(json.dumps(state,indent=2))


if __name__ == "__main__":
    main()
