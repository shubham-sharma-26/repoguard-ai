"""No-network controlled core/indexing workloads; writes only a new isolated database."""

import argparse
import asyncio
import ctypes
import json
import platform
import sys
import time
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import database
from app.core.config import Settings
from app.services import analyzer, rag
from app.services.local_embeddings import IDENTITY, LocalEmbeddingProvider
from app.services.semantic_indexing import SemanticIndexer


def rss_mb():
    if sys.platform != "win32":
        return None

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
            (n, ctypes.c_size_t)
            for n in (
                "peak",
                "working",
                "pagedpeak",
                "paged",
                "nonpagedpeak",
                "nonpaged",
                "pagefile",
                "peakpagefile",
            )
        ]

    c = Counters()
    c.cb = ctypes.sizeof(c)
    ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb
    )
    return c.working / 1024**2 if c.working else None


async def core(n):
    archive = BytesIO()
    with ZipFile(archive, "w") as z:
        for i in range(n):
            z.writestr(
                f"root/src/operation{i}.js",
                f"export function operation{i}(value) {{\n  return value + {i};\n}}\n",
            )
    sha = "a" * 40

    def respond(request):
        if request.url.host == "codeload.github.com":
            return httpx.Response(200, content=archive.getvalue())
        if "/commits/" in request.url.path:
            return httpx.Response(200, json={"sha": sha})
        if "/zipball/" in request.url.path:
            return httpx.Response(
                302,
                headers={
                    "Location": f"https://codeload.github.com/public/fixture/legacy.zip/{sha}"
                },
            )
        return httpx.Response(200, json={"default_branch": "main"})

    analyzer.PinnedGitHubTransport = lambda _: httpx.MockTransport(respond)
    cfg = Settings(
        _env_file=None,
        rag_provider="local",
        embedding_provider="local",
        openai_api_key=None,
        gemini_api_key=None,
    )
    analyzer.get_settings = lambda: cfg
    t = time.perf_counter()
    a = await analyzer.analyze_repository("https://github.com/public/fixture")
    database.save_analysis(a.model_dump(mode="json"))
    return a, time.perf_counter() - t


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        raise SystemExit("Refusing to overwrite measurements")
    engine = create_engine(f"sqlite:///{(args.work / 'isolated.db').resolve()}")
    database.engine = engine
    database.SessionLocal = sessionmaker(engine, expire_on_commit=False)
    provider = LocalEmbeddingProvider()
    t = time.perf_counter()
    provider.load()
    model_load = time.perf_counter() - t
    service = SemanticIndexer(args.work / "index", lambda: provider)
    results = []
    try:
        for n in (32, 128, 256, 512):
            a, core_seconds = asyncio.run(core(n))
            assert len(a.chunks) == n and a.embedding_status == "not_indexed"
            t = time.perf_counter()
            service.start(a)
            running = service.status(a)
            qa_start = time.perf_counter()
            answer = asyncio.run(
                rag.answer_question(
                    a,
                    "Explain operation0",
                    settings=Settings(
                        _env_file=None,
                        rag_provider="local",
                        embedding_provider="none",
                        openai_api_key=None,
                        gemini_api_key=None,
                    ),
                )
            )
            lexical_seconds = time.perf_counter() - qa_start
            memory = []
            while not service.future.done():
                value = rss_mb()
                if value:
                    memory.append(value)
                time.sleep(0.05)
            service.future.result()
            seconds = time.perf_counter() - t
            final = service.status(a)
            before = sorted((service.root).glob("*/batch-*.json"))
            stamps = {str(p): p.stat().st_mtime_ns for p in before}
            service.start(a)
            duplicate_avoided = stamps == {str(p): p.stat().st_mtime_ns for p in before}
            row = {
                "chunks": n,
                "snapshot": a.id,
                "core_seconds": core_seconds,
                "index_seconds": seconds,
                "vectors": final["completed"],
                "state": final["state"],
                "chunks_per_second": n / seconds,
                "initial_state": running["state"],
                "lexical_while_indexing": answer["retrieval_mode"],
                "lexical_seconds": lexical_seconds,
                "ready_resume_no_writes": duplicate_avoided,
                "peak_sampled_working_set_mb": max(memory) if memory else None,
            }
            results.append(row)
            print(json.dumps(row), flush=True)
        # Real-model cancellation followed by a new service (application restart).
        a, _ = asyncio.run(core(32))
        service.start(a)
        while service.status(a)["completed"] < 4 and not service.future.done():
            time.sleep(0.01)
        service.cancel(a)
        service.future.result()
        cancelled = service.status(a)
        service.close()
        service = SemanticIndexer(args.work / "index", lambda: provider)
        retained = service.status(a)["completed"]
        t = time.perf_counter()
        service.start(a)
        service.future.result()
        recovery = {
            "cancelled": cancelled,
            "retained_after_restart": retained,
            "resumed": service.status(a),
            "resume_seconds": time.perf_counter() - t,
        }
        data = {
            "environment": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "model": IDENTITY,
                "model_load_seconds": model_load,
                "batch_size": 4,
                "fixture": "3-line trusted JS functions, HTTPX MockTransport archive; actual parser/profile/persistence; no repository code execution",
                "database": str(args.work / "isolated.db"),
            },
            "workloads": results,
            "recovery": recovery,
        }
        args.output.write_text(json.dumps(data, indent=2), encoding="utf-8")
    finally:
        service.close()
        engine.dispose()


if __name__ == "__main__":
    main()
