"""Build an isolated demonstration snapshot from the bundled source fixture."""

from __future__ import annotations

import hashlib
import platform
import time
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from app.schemas import AnalysisResult, Chunk, FileInfo
from app.services.analyzer import (
    EXTENSIONS,
    _analysis_coverage,
    _static_findings,
    _symbols_for_source,
)
from app.services.repository_profile import enrich_analysis

DEMO_ID = "offline-demo"
_FIXTURE_ROOT = Path(__file__).parent.parent / "demo_repository"
_FIXTURE_PATHS = (
    "README.md",
    "pyproject.toml",
    "src/demo_app.py",
    "src/models.py",
    "src/service.py",
    "web/client.ts",
    "tests/test_service.py",
)
_DEMO_LOCK = Lock()
_DEMO_SNAPSHOT: AnalysisResult | None = None


def load_offline_demo() -> AnalysisResult:
    """Return an isolated copy of the generated fixture snapshot."""
    global _DEMO_SNAPSHOT
    with _DEMO_LOCK:
        if _DEMO_SNAPSHOT is None:
            _DEMO_SNAPSHOT = _build_offline_demo()
        return _DEMO_SNAPSHOT.model_copy(deep=True)


def _build_offline_demo() -> AnalysisResult:
    """Analyze only fixed, bundled fixture files; never executes fixture code."""
    started = time.monotonic()
    sources: list[tuple[str, str]] = []
    for relative_path in _FIXTURE_PATHS:
        path = _FIXTURE_ROOT / relative_path
        source = path.read_text(encoding="utf-8")
        sources.append((relative_path, source))

    files: list[FileInfo] = []
    chunks: list[Chunk] = []
    symbols = []
    languages: dict[str, int] = {}
    for path, source in sources:
        language = EXTENSIONS.get(Path(path).suffix.lower(), "Other")
        lines = source.splitlines()
        files.append(
            FileInfo(
                path=path,
                size=len(source.encode("utf-8")),
                language=language,
                line_count=len(lines),
            )
        )
        languages[language] = languages.get(language, 0) + 1
        chunks.append(
            Chunk(
                path=path,
                language=language,
                start_line=1,
                end_line=len(lines),
                text=source,
            )
        )
        symbols.extend(_symbols_for_source(source, path))

    python_sources = [(path, source) for path, source in sources if path.endswith(".py")]
    findings, scanner_versions = _static_findings(python_sources)
    tree_sitter_versions = {
        "tree-sitter-python": "0.23.6",
        "tree-sitter-javascript": "0.23.1",
        "tree-sitter-typescript": "0.23.2",
    }
    digest_source = "\n".join(f"{path}\0{source}" for path, source in sources)
    snapshot_fingerprint = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()[:40]
    result = AnalysisResult(
        id=DEMO_ID,
        owner="sample",
        name="preview-service",
        url="offline-demo://sample/preview-service",
        commit_sha=snapshot_fingerprint,
        default_branch="fixture",
        analyzed_at=datetime.now(UTC),
        status="completed",
        file_count=len(files),
        total_bytes=sum(file.size for file in files),
        languages=languages,
        files=files,
        symbols=symbols,
        findings=findings,
        chunks=chunks,
        skipped=[],
        tool_versions={
            "python": platform.python_version(),
            **tree_sitter_versions,
            **scanner_versions,
        },
        analysis_coverage=_analysis_coverage(python_sources, scanner_versions),
        duration_ms=int((time.monotonic() - started) * 1000),
        embedding_status="not_configured",
        is_demo=True,
    )
    return enrich_analysis(result)
