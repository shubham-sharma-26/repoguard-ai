"""Bounded offline Windows memory probe; no database, providers or model downloads."""

import argparse
import ctypes
import json
import os
import platform
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.schemas import AnalysisResult, Chunk, FileInfo
from app.services.local_embeddings import IDENTITY, LocalEmbeddingProvider
from app.services.semantic_indexing import SemanticIndexer


class ProcessCounters(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (name, ctypes.c_size_t)
        for name in (
            "peak_working_set",
            "working_set",
            "peak_paged",
            "paged",
            "peak_nonpaged",
            "nonpaged",
            "pagefile",
            "peak_pagefile",
            "private_bytes",
        )
    ]


class SystemMemory(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
        (name, ctypes.c_ulonglong)
        for name in (
            "total_physical",
            "available_physical",
            "total_pagefile",
            "available_pagefile",
            "total_virtual",
            "available_virtual",
            "available_extended",
        )
    ]


def probe():
    if os.name != "nt":
        raise RuntimeError("This probe requires Windows.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ProcessCounters),
        wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    kernel.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(SystemMemory)]
    kernel.GlobalMemoryStatusEx.restype = wintypes.BOOL
    counters = ProcessCounters()
    counters.cb = ctypes.sizeof(counters)
    memory = SystemMemory()
    memory.length = ctypes.sizeof(memory)
    if not psapi.GetProcessMemoryInfo(
        kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb
    ):
        raise OSError(ctypes.get_last_error(), "Process memory probe unavailable")
    if not kernel.GlobalMemoryStatusEx(ctypes.byref(memory)):
        raise OSError(ctypes.get_last_error(), "System memory probe unavailable")
    return {
        "working_set_bytes": counters.working_set,
        "private_bytes": counters.private_bytes,
        "lifetime_peak_working_set_bytes": counters.peak_working_set,
        "available_system_physical_bytes": memory.available_physical,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.work.exists():
        raise SystemExit("Use new output/work paths; existing data is never overwritten.")
    baseline = probe()
    if baseline["available_system_physical_bytes"] < 1_073_741_824:
        raise SystemExit("Less than 1 GiB available; model load skipped.")
    args.work.mkdir(parents=True)
    provider = LocalEmbeddingProvider()
    started = time.perf_counter()
    provider.load()  # Existing integrity-checked model only; adapter has no download path.
    load_seconds = time.perf_counter() - started
    loaded = probe()
    chunks = [
        Chunk(
            path=f"fixture{i}.js",
            language="JavaScript",
            start_line=1,
            end_line=1,
            text=f"export function operation{i}(value) {{ return value + {i}; }}",
        )
        for i in range(32)
    ]
    a = AnalysisResult(
        id="memory-fixture",
        owner="controlled",
        name="fixture",
        url="https://github.com/controlled/fixture",
        commit_sha="a" * 40,
        default_branch="main",
        analyzed_at="2026-12-09T00:00:00Z",
        status="completed",
        file_count=32,
        total_bytes=sum(len(c.text) for c in chunks),
        languages={"JavaScript": 32},
        files=[
            FileInfo(path=c.path, language=c.language, size=len(c.text), line_count=1)
            for c in chunks
        ],
        symbols=[],
        findings=[],
        chunks=chunks,
        skipped=[],
        tool_versions={},
        duration_ms=0,
    )
    samples = [loaded]
    service = SemanticIndexer(args.work, lambda: provider)
    started = time.perf_counter()
    try:
        service.start(a)
        while not service.future.done():
            samples.append(probe())
            if time.perf_counter() - started > 60:
                service.cancel(a)
                break
            time.sleep(0.05)
        service.future.result(timeout=30)
        status = service.status(a)
        elapsed = time.perf_counter() - started
    finally:
        service.close()
    samples.append(probe())
    result = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "model": IDENTITY,
        "method": "Windows GetProcessMemoryInfo EX; process totals, 50ms samples; existing model, 32 one-line JS chunks, batch four",
        "baseline": baseline,
        "after_model_load": loaded,
        "model_load_seconds": load_seconds,
        "peak_sampled_working_set_bytes": max(x["working_set_bytes"] for x in samples),
        "peak_sampled_private_bytes": max(x["private_bytes"] for x in samples),
        "sample_count": len(samples),
        "index_seconds": elapsed,
        "status": status,
        "limitations": "Process-wide footprint, not incremental vector storage; short fixture; no SaaS concurrency or long-excerpt memory bound established.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
