"""Offline pipeline probe. No provider/DB connection, model download or original writes.

Run from backend. Measures this Windows process only; scanner child memory and
Linux cgroup/CPU behavior still require staging acceptance. Output must be new.
"""

import argparse
import asyncio
import json
import platform
import sys
import threading
import time
import zipfile
from io import BytesIO
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Refusing to overwrite existing evidence.")
    from app.core import config

    cfg = config.Settings(
        _env_file=None,
        deployment_profile="render_free",
        deployment_mode="saas",
        rag_provider="local",
        embedding_provider="none",
        max_files=150,
        max_total_bytes=1_000_000,
        max_file_bytes=64_000,
        max_archive_bytes=4_000_000,
    )
    config.get_settings = lambda: cfg  # No reading a local .env or credentials.
    import httpx

    from app import main as application  # Include full API import footprint; never start it.
    from app.saas import auth
    from app.services import analyzer, rag, reporting
    from scripts.phase10_capacity import memory

    baseline = memory()
    source = {}
    for index in range(150):
        if index < 100:
            body = f'def operation_{index}(value):\n    """Return a controlled value."""\n    return value + {index}\n'
            body += "# controlled source padding\n" * 225
            source[f"src/module_{index}.py"] = body
        else:
            body = (
                f"export function operation_{index}(value: number) {{ return value + {index}; }}\n"
            )
            body += "// controlled source padding\n" * 220
            source[f"web/module_{index}.ts"] = body
    archive = BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        for path, text in source.items():
            output.writestr("fixture/" + path, text)
    packed = archive.getvalue()
    client_type = httpx.AsyncClient

    def response(request):
        if "/zipball/" in request.url.path:
            return httpx.Response(200, content=packed)
        if "/commits/" in request.url.path:
            return httpx.Response(200, json={"sha": "a" * 40})
        return httpx.Response(200, json={"default_branch": "main", "size": 1000, "private": False})

    def client(**kwargs):
        kwargs["transport"] = httpx.MockTransport(response)
        return client_type(**kwargs)

    analyzer.httpx.AsyncClient = client
    password_work = []

    def password_hash():
        for _ in range(3):
            started = time.perf_counter()
            auth.hash_password("controlled measurement password 3948")
            password_work.append(time.perf_counter() - started)

    started = time.perf_counter()
    worker = threading.Thread(target=password_hash)
    worker.start()
    analysis = asyncio.run(analyzer.analyze_repository("https://github.com/controlled/fixture"))
    report = reporting.build_intelligence_report(analysis)
    answer = asyncio.run(
        rag.answer_question(analysis, "Where is operation_0 defined?", settings=cfg)
    )
    serialized = analysis.model_dump_json()
    worker.join()
    result = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "method": "controlled 150-file archive, real parsers/scanners, lexical Q&A/report, one concurrent Argon2 operation; no HTTP/DB/AI egress",
        "limitations": "Windows API process only; excludes scanner child peaks, Linux container RAM, network and Neon latency. Not a 512 MB acceptance result.",
        "baseline": baseline,
        "after_pipeline": memory(),
        "elapsed_seconds": time.perf_counter() - started,
        "argon2_seconds": password_work,
        "file_count": analysis.file_count,
        "source_bytes": sum(len(text.encode()) for text in source.values()),
        "accepted_bytes": analysis.total_bytes,
        "archive_bytes": len(packed),
        "snapshot_json_bytes": len(serialized.encode()),
        "chunks": len(analysis.chunks),
        "report_findings": len(report.findings),
        "qa_mode": answer["generation_mode"],
        "scanner_scope": analysis.tool_versions.get("static_analysis_scope"),
        "api_imported": application.app.title,
    }
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
