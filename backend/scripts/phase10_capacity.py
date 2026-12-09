"""Bounded in-process development fixture probe; not a production load generator."""

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))


def summarize(rows, seconds):
    times = sorted(r["ms"] for r in rows)
    counts = {
        str(s): sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})
    }
    return {
        "requests": len(rows),
        "median_ms": statistics.median(times),
        "p95_ms": times[max(0, int(len(times) * 0.95 + 0.999) - 1)],
        "wall_seconds": seconds,
        "throughput_rps": len(rows) / seconds,
        "status_counts": counts,
        "unexpected_5xx": sum(r["status"] >= 500 and r["status"] != 503 for r in rows),
    }


def memory():
    if os.name != "nt":
        return {"status": "not measured on this platform"}
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (name, ctypes.c_size_t)
            for name in (
                "PeakWorkingSetSize",
                "WorkingSetSize",
                "QuotaPeakPagedPoolUsage",
                "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage",
                "QuotaNonPagedPoolUsage",
                "PagefileUsage",
                "PeakPagefileUsage",
                "PrivateUsage",
            )
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(Counters),
        wintypes.DWORD,
    ]
    if not psapi.GetProcessMemoryInfo(
        kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb
    ):
        return {"status": "measurement unavailable"}
    return {
        "working_set_bytes": counters.WorkingSetSize,
        "process_peak_working_set_bytes": counters.PeakWorkingSetSize,
        "private_bytes": counters.PrivateUsage,
        "scope": "entire in-process harness; includes clients, tests and fixtures",
    }


def cohort(count, directory):
    import pytest
    from fastapi.testclient import TestClient
    from test_saas import PASSWORD, MockLocal, saas
    from test_semantic_retrieval import chunk, snapshot

    from app import database, main
    from app.saas import auth
    from app.saas.context import principal, runtime
    from app.services.semantic_indexing import SemanticIndexer

    patch = pytest.MonkeyPatch()
    setup = saas.__wrapped__(patch, directory)
    context = next(setup)
    clients = list(context["clients"])
    cfg = context["cfg"].model_copy(
        update={"auth_requests_per_minute": 60, "api_requests_per_minute": 1000}
    )
    patch.setattr(main, "settings", cfg)
    names = ["user_a", "user_b"]
    try:
        for i in range(2, count):
            name = f"load_{i}"
            client = TestClient(main.app, base_url=cfg.app_origin)
            client.headers["Origin"] = cfg.app_origin
            assert (
                client.post(
                    "/api/auth/register", json={"handle": name, "password": PASSWORD}
                ).status_code
                == 202
            )
            assert (
                client.post(
                    "/api/auth/login", json={"handle": name, "password": PASSWORD}
                ).status_code
                == 200
            )
            client.headers["X-CSRF-Token"] = client.cookies.get("dev-repoguard_csrf")
            clients.append(client)
            names.append(name)
        clients = clients[:count]
        ids = []
        for i, client in enumerate(clients):
            user = client.get("/api/auth/me").json()
            ident = f"load-{i}"
            data = snapshot([chunk(path=f"src/file{n}.py") for n in range(32)], ident)
            data.commit_sha = "a" * 40
            pt, rt = principal.set(user), runtime.set(cfg)
            try:
                database.save_analysis(data.model_dump(mode="json"))
            finally:
                principal.reset(pt)
                runtime.reset(rt)
            ids.append(ident)
        provider = MockLocal()
        indexer = SemanticIndexer(directory / "load-index", lambda: provider)
        patch.setattr(main, "get_indexer", lambda: indexer)

        # Mock only public transport/analysis work, keeping actual ownership, persistence,
        # quota transactions and bounded core executor. Never execute repository code.
        async def controlled_analysis(url):
            import asyncio
            import uuid

            await asyncio.sleep(0.05)
            result = snapshot([chunk()], str(uuid.uuid4()))
            result.commit_sha = "b" * 40
            return result

        patch.setattr(main, "analyze_repository", controlled_analysis)
        rows = {}

        def run_group(name, fn):
            start = time.perf_counter()

            def timed(i):
                before = time.perf_counter()
                response = fn(i)
                return {"status": response.status_code, "ms": (time.perf_counter() - before) * 1000}

            with ThreadPoolExecutor(max_workers=count) as pool:
                values = list(pool.map(timed, range(count)))
            rows[name] = summarize(values, time.perf_counter() - start)

        # Each phase is a bounded burst, not sustained traffic. Rate buckets reset only
        # between phases to isolate concurrency; durable quota counters are never reset.
        run_group("history", lambda i: clients[i].get("/api/analyses"))
        run_group(
            "source",
            lambda i: clients[i].get(
                f"/api/analyses/{ids[i]}/file-content", params={"path": "src/file0.py"}
            ),
        )
        run_group(
            "lexical_qa",
            lambda i: clients[i].post(
                f"/api/analyses/{ids[i]}/ask", json={"question": "What does operation do?"}
            ),
        )
        run_group(
            "analysis_fixture",
            lambda i: clients[i].post(
                "/api/analyses", json={"url": "https://github.com/public/fixture"}
            ),
        )
        start = time.perf_counter()
        response = clients[0].post(f"/api/analyses/{ids[0]}/index")
        indexer.future.result(15)
        rows["indexing"] = {
            "start_status": response.status_code,
            "seconds": time.perf_counter() - start,
            "status": clients[0].get(f"/api/analyses/{ids[0]}/index").json(),
            "mock_encoded_chunks": provider.count,
            "real_model": False,
        }
        run_group("usage", lambda i: clients[i].get("/api/usage"))
        auth.limiter = auth.RateLimiter()

        def login(i):
            c = TestClient(main.app, base_url=cfg.app_origin)
            try:
                return c.post(
                    "/api/auth/login",
                    headers={"Origin": cfg.app_origin},
                    json={"handle": names[i], "password": PASSWORD},
                )
            finally:
                c.close()

        run_group("authentication", login)
        result = {"users": count, "workloads": rows, "memory_end": memory()}
        indexer.close()
        return result
    finally:
        for client in clients:
            if client not in context["clients"]:
                client.close()
        try:
            next(setup)
        except StopIteration:
            pass
        patch.undo()


def main_probe(output):
    if output.exists():
        raise ValueError("Choose a new result path; prior results are never overwritten.")
    import platform

    cpu_start = time.process_time()
    wall_start = time.perf_counter()
    results = {
        "method": "in-process Starlette TestClient; one isolated SQLite database per cohort",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "model": "mock 384-dimensional constant vector; not inference performance",
        "overrides": {"api_requests_per_minute": 1000, "auth_requests_per_minute": 60},
        "cohorts": [],
    }
    for count in (1, 5, 10, 20):
        with tempfile.TemporaryDirectory(prefix="phase10-capacity-") as temp:
            result = cohort(count, Path(temp))
        results["cohorts"].append(result)
        if any(row.get("unexpected_5xx", 0) for row in result["workloads"].values()):
            results["stopped"] = "unexpected server failures; no further escalation"
            break
    results["process_cpu_seconds"] = time.process_time() - cpu_start
    results["wall_seconds"] = time.perf_counter() - wall_start
    results["memory_final"] = memory()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2) + "\n")
    print(
        json.dumps(
            {
                "output": str(output),
                "cohorts": len(results["cohorts"]),
                "seconds": results["wall_seconds"],
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    main_probe(parser.parse_args().output)
