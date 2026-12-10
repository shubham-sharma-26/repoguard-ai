import asyncio
import html
import json
import logging
import threading
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.config import get_settings
from app.core.observability import RequestTelemetry
from app.core.observability import configure as configure_observability
from app.database import get_analysis, list_analyses, save_analysis
from app.saas import auth, usage
from app.saas.api import router as auth_router
from app.saas.api import security as account_security
from app.saas.context import principal
from app.schemas import (
    AnalysisResult,
    AnalysisSummary,
    AnalysisView,
    AnalyzeRequest,
    Answer,
    IntelligenceReport,
    ProjectProfile,
    QuestionRequest,
)
from app.services.analyzer import AnalysisError, analyze_repository
from app.services.offline_demo import DEMO_ID, load_offline_demo
from app.services.rag import ProviderError, answer_question, configured_provider
from app.services.reporting import (
    build_intelligence_report,
    execution_workflows,
    source_range_is_indexed,
)
from app.services.semantic_indexing import FileLease, IndexBusy, SemanticIndexer

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logger = logging.getLogger("repoguard")
settings = get_settings()


_indexer_lock = threading.Lock()


def get_indexer():
    with _indexer_lock:
        if getattr(app.state, "semantic_indexer", None) is None:

            def provider():
                if settings.embedding_provider != "local":
                    return None
                try:
                    return configured_provider(settings)
                except ProviderError:
                    return None

            app.state.semantic_indexer = SemanticIndexer(
                settings.semantic_index_dir
                or Path(__file__).resolve().parents[1] / ".semantic-index",
                provider,
            )
        return app.state.semantic_indexer


@asynccontextmanager
async def lifespan(application):
    configure_observability()
    auth.validate_config(settings)
    lease = None
    application.state.cloud_lease = None
    if settings.deployment_mode == "local":
        auth.check_local_store()
    if settings.deployment_mode == "saas":
        # Single-process foundation: fail rather than double-admit after a second startup.
        from sqlalchemy.engine import make_url

        from app import database

        url = make_url(str(database.engine.url))
        lock_path = (
            Path(url.database + ".saas.lock")
            if url.get_backend_name() == "sqlite"
            else get_indexer().root / "saas-worker.lock"
        )
        try:
            if settings.deployment_profile == "render_free":
                import anyio.to_thread

                from app.cloud import CloudLease

                anyio.to_thread.current_default_thread_limiter().total_tokens = 4
                lease = CloudLease(database.engine, settings)
                application.state.cloud_lease = lease
            else:
                lease = FileLease(lock_path)
            auth.check_schema()
            auth.dummy_hash()
            usage.policy(settings)
            usage.recover_operations(get_indexer().root)
            from app.saas.lifecycle import cleanup_pending

            cleanup_pending(get_indexer())
            if settings.deployment_profile == "render_free":
                lease.release()  # No idle session lock preventing Neon scale-to-zero.
        except BaseException:
            if lease:
                lease.close()
            application.state.cloud_lease = None
            raise
    try:
        from app.saas.email_delivery import ControlledOutbox

        application.state.lifecycle_outbox = (
            ControlledOutbox(settings) if settings.lifecycle_email_adapter == "test" else None
        )
        yield
    finally:
        application.state.lifecycle_outbox = None
        indexer = getattr(application.state, "semantic_indexer", None)
        if indexer is not None:
            await asyncio.to_thread(indexer.close)
            application.state.semantic_indexer = None
        from app.saas.jobs import close_jobs

        await asyncio.to_thread(close_jobs)
        from app.saas.bounded import close_native

        await asyncio.to_thread(close_native)
        if lease:
            lease.close()
        application.state.cloud_lease = None


app = FastAPI(
    lifespan=lifespan,
    title="RepoGuard AI",
    version="1.0.0",
    description="Analyze public GitHub repositories using static tools and evidence-grounded retrieval.",
)

app.include_router(auth_router)


@app.get("/api/openapi.json", include_in_schema=False)
def scoped_openapi():
    return app.openapi()


@app.exception_handler(RequestValidationError)
async def invalid_request(request, error):
    return JSONResponse(
        {"detail": "Invalid request fields. Check lengths and required values."}, status_code=422
    )


@app.middleware("http")
async def account_boundary(request, call_next):
    if settings.deployment_profile == "render_free" and request.url.path == "/api/health":
        return await call_next(request)  # Liveness must not consume DB compute or auth limits.
    if settings.frontend_dist_dir and not (
        request.url.path == "/api" or request.url.path.startswith("/api/")
    ):
        return await call_next(request)
    if settings.deployment_profile == "render_free" and request.url.path != "/api/health":
        cloud_lease = getattr(app.state, "cloud_lease", None)
        try:
            if cloud_lease is None:
                raise RuntimeError
            await asyncio.to_thread(cloud_lease.acquire)
        except Exception:
            return JSONResponse({"detail": "Service admission is unavailable."}, status_code=503)
        try:
            return await account_security(request, call_next, settings)
        finally:
            await asyncio.to_thread(cloud_lease.release)
    return await account_security(request, call_next, settings)


class _BodyLimitExceeded(Exception):
    pass


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key"],
    allow_credentials=False,
)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[
        urlsplit(settings.app_origin).hostname,
    ] if settings.app_environment == "production" else [
        "localhost",
        "127.0.0.1",
        "testserver",
        *([urlsplit(settings.app_origin).hostname] if settings.deployment_mode == "saas" else []),
    ],
)


@app.middleware("http")
async def security_headers(request, call_next):
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        received_bytes = 0
        original_receive = request.receive

        async def bounded_receive():
            nonlocal received_bytes
            message = await original_receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > 16_384:
                    raise _BodyLimitExceeded
            return message

        request._receive = bounded_receive
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                too_large = int(content_length) > 16_384
            except ValueError:
                return JSONResponse({"detail": "Invalid request body size"}, status_code=400)
            if too_large:
                return JSONResponse(
                    {"detail": "Request body exceeds the 16 KB limit"}, status_code=413
                )
    try:
        response = await call_next(request)
    except _BodyLimitExceeded:
        return JSONResponse({"detail": "Request body exceeds the 16 KB limit"}, status_code=413)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    elif settings.frontend_dist_dir:
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if settings.app_environment == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


app.add_middleware(RequestTelemetry)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "repoguard-api"}


@app.get("/api/readiness")
def readiness() -> dict:
    try:
        from sqlalchemy import text

        from app.database import engine

        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
        if settings.deployment_mode == "saas":
            auth.check_schema()
        return {"status": "ready", "database": "connected"}
    except Exception as exc:
        logger.warning("Readiness database check failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Database is not ready") from exc


@app.get("/api/demo")
def offline_demo_status() -> dict[str, bool]:
    """Advertise demo availability without generating or persisting the sample."""
    if not settings.offline_demo_enabled:
        raise HTTPException(status_code=404, detail="Offline demo is not enabled")
    return {"enabled": True}


@app.post("/api/analyses", response_model=AnalysisSummary, status_code=201)
async def create_analysis(request: AnalyzeRequest, http_request: Request) -> AnalysisSummary:
    try:
        user = principal.get()
        if user:
            from sqlalchemy import text

            from app import database
            from app.saas.jobs import analyze

            op = usage.admit(user, "analysis", usage.request_key(http_request), settings)
            with database.engine.connect() as connection:
                count = connection.execute(
                    text(
                        "SELECT COUNT(*) FROM analysis_runs WHERE user_id=:id AND deleted_at IS NULL"
                    ),
                    {"id": user["id"]},
                ).scalar_one()
            if count >= usage.policy(settings)["plans"][user["plan"]]["stored_analyses"]:
                usage.finish(op, "failed", error_category="storage_quota")
                raise HTTPException(429, "Saved analysis limit reached. Delete an analysis first.")
            result = await analyze(request.url, settings, op)
        else:
            result = await analyze_repository(request.url)
            save_analysis(result.model_dump(mode="json"))
        return _summary(result)
    except HTTPException:
        raise
    except AnalysisError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except httpx.TimeoutException as exc:
        logger.warning("GitHub connection timed out (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=504,
            detail="The secure connection to GitHub timed out. Check outbound network access and try again.",
        ) from exc
    except httpx.ConnectError as exc:
        logger.warning("GitHub secure connection failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="Could not establish a secure connection to GitHub. Check DNS and outbound network access.",
        ) from exc
    except httpx.NetworkError as exc:
        logger.warning("GitHub network request failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="A network error interrupted GitHub analysis. Check outbound network access and retry.",
        ) from exc
    except Exception as exc:
        # Exception messages and tracebacks may contain untrusted request or provider
        # details. Keep client-facing diagnostics useful without logging those values.
        logger.error("Repository analysis failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="Analysis could not be completed. Check connectivity and try again.",
        ) from exc


@app.get("/api/analyses", response_model=list[AnalysisSummary])
def history(limit: int = Query(default=30, ge=1, le=100)) -> list[AnalysisSummary]:
    return [
        AnalysisSummary(
            id=item["id"],
            owner=item["owner"],
            name=item["name"],
            url=item["url"],
            commit_sha=item["commit_sha"],
            analyzed_at=item["analyzed_at"],
            status=item["status"],
            file_count=item["file_count"],
            findings_count=len(item["findings"]),
            symbol_count=len(item["symbols"]),
        )
        for item in list_analyses(limit)
    ]


def _summary(result: AnalysisResult) -> AnalysisSummary:
    return AnalysisSummary(
        id=result.id,
        owner=result.owner,
        name=result.name,
        url=result.url,
        commit_sha=result.commit_sha,
        analyzed_at=result.analyzed_at,
        status=result.status,
        file_count=result.file_count,
        findings_count=len(result.findings),
        symbol_count=len(result.symbols),
    )


def _load_or_404(analysis_id: str) -> AnalysisResult:
    if analysis_id == DEMO_ID:
        if not settings.offline_demo_enabled:
            raise HTTPException(status_code=404, detail="Analysis not found")
        return load_offline_demo()
    payload = get_analysis(analysis_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Analysis not found")
    result = AnalysisResult.model_validate(payload)
    # Rebuild older stored profiles from their own persisted source chunks so
    # improved evidence selection never depends on an obsolete cached profile.
    if result.project_profile.version < 3:
        from app.services.repository_profile import enrich_analysis

        result = enrich_analysis(result)
    return result


@app.get("/api/analyses/{analysis_id}", response_model=AnalysisView)
def analysis_detail(analysis_id: str) -> AnalysisView:
    result = _load_or_404(analysis_id)
    canonical = build_intelligence_report(result)
    payload = result.model_dump()
    payload["project_profile"] = ProjectProfile(
        version=result.project_profile.version,
        facts=canonical.facts,
        architecture_diagram=canonical.architecture_diagram,
    ).model_dump()
    payload["recommendations"] = [item.model_dump() for item in canonical.recommendations]
    return AnalysisView.model_validate(payload)


@app.get("/api/analyses/{analysis_id}/intelligence-report", response_model=IntelligenceReport)
def intelligence_report(analysis_id: str) -> IntelligenceReport:
    return build_intelligence_report(_load_or_404(analysis_id))


@app.get("/api/analyses/{analysis_id}/files")
def file_tree(
    analysis_id: str, q: str = "", limit: int = Query(default=500, ge=1, le=2000)
) -> dict:
    result = _load_or_404(analysis_id)
    query = q.casefold()[:200]
    items = [item.model_dump() for item in result.files if query in item.path.casefold()][:limit]
    return {"items": items, "total": len(result.files), "returned": len(items)}


@app.get("/api/analyses/{analysis_id}/file-content")
def file_content(analysis_id: str, path: str = Query(min_length=1, max_length=500)) -> dict:
    result = _load_or_404(analysis_id)
    normalized = PurePosixPath(path)
    if normalized.is_absolute() or ".." in normalized.parts or "\\" in path:
        raise HTTPException(status_code=422, detail="The repository file path is invalid")
    file_info = next((item for item in result.files if item.path == path), None)
    if file_info is None:
        raise HTTPException(status_code=404, detail="File not found in this snapshot")
    excerpts = [
        chunk.model_dump(exclude={"embedding", "embedding_model"})
        for chunk in result.chunks
        if chunk.path == path
    ][:50]
    return {
        "path": path,
        "line_count": file_info.line_count,
        "chunks": excerpts,
        "truncated": bool(
            file_info.line_count
            and (not excerpts or excerpts[-1]["end_line"] < file_info.line_count)
        ),
    }


@app.get("/api/analyses/{analysis_id}/findings")
def findings(
    analysis_id: str,
    severity: str | None = None,
    source: str | None = None,
    rule: str | None = None,
    path: str | None = None,
) -> dict:
    result = _load_or_404(analysis_id)
    found = result.findings
    if severity:
        found = [f for f in found if f.severity.casefold() == severity.casefold()]
    if source:
        found = [f for f in found if f.source.casefold() == source.casefold()]
    if rule:
        found = [f for f in found if rule.casefold() in f.rule_id.casefold()]
    if path:
        found = [f for f in found if path.casefold() in f.path.casefold()]
    return {"items": found, "total": len(found)}


@app.get("/api/analyses/{analysis_id}/index")
def index_status(analysis_id: str):
    if settings.deployment_profile == "render_free":
        result = _load_or_404(analysis_id)
        return {"state": "disabled", "configured": False, "model": None,
                "completed": 0, "eligible": 0, "total": len(result.chunks),
                "cancel_requested": False,
                "message": "Semantic indexing is disabled on the free cloud beta. Lexical retrieval is available."}
    return get_indexer().status(_load_or_404(analysis_id))


@app.post("/api/analyses/{analysis_id}/index")
def index_start(analysis_id: str, http_request: Request):
    if settings.deployment_profile == "render_free":
        _load_or_404(analysis_id)
        raise HTTPException(403, "Semantic indexing is disabled on the free cloud beta.")
    result = _load_or_404(analysis_id)
    if result.is_demo:
        raise HTTPException(400, "Offline demo does not require indexing.")
    try:
        indexer = get_indexer()
        user = principal.get()
        if user:
            from app.saas.indexing import Hooks

            status = indexer.status(result)
            if status["state"] in {"ready", "indexing"}:
                return status
            op = usage.admit(
                user,
                "index",
                usage.request_key(http_request),
                settings,
                analysis_id=analysis_id,
                units=1,
                model=status.get("model"),
            )
            try:
                return indexer.start(result, Hooks(user, settings, result, op))
            except BaseException:
                usage.finish(op, "failed", error_category="index_start_failed")
                raise
        return indexer.start(result)
    except IndexBusy as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/analyses/{analysis_id}/index/cancel")
def index_cancel(analysis_id: str):
    if settings.deployment_profile == "render_free":
        _load_or_404(analysis_id)
        raise HTTPException(403, "Semantic indexing is disabled on the free cloud beta.")
    try:
        return get_indexer().cancel(_load_or_404(analysis_id))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.delete("/api/analyses/{analysis_id}")
def delete_analysis(analysis_id: str, http_request: Request, response: Response):
    from app.saas.indexing import delete_owned

    user = principal.get()
    if not user:
        raise HTTPException(404, "Deletion is only available for SaaS-owned analyses.")
    # Ownership before admission: cross-user guesses cannot create attributable work.
    from sqlalchemy import text

    from app import database

    with database.engine.connect() as connection:
        found = connection.execute(
            text("SELECT id FROM analysis_runs WHERE id=:id AND user_id=:user"),
            {"id": analysis_id, "user": user["id"]},
        ).first()
    if not found:
        raise HTTPException(404, "Analysis not found")
    op = usage.admit(
        user, "delete", usage.request_key(http_request), settings, analysis_id=analysis_id, units=0
    )
    try:
        result = delete_owned(analysis_id, user, get_indexer())
        if result["state"] == "deletion_pending":
            response.status_code = 202
        usage.finish(op, "completed" if result["state"] == "deleted" else "interrupted")
        return result
    except BaseException:
        usage.finish(op, "failed", error_category="delete_failed")
        raise


@app.post("/api/analyses/{analysis_id}/ask", response_model=Answer)
async def ask(analysis_id: str, request: QuestionRequest, http_request: Request) -> Answer:
    result = _load_or_404(analysis_id)
    rag_settings = None
    user = principal.get()
    if user:
        rag_settings = settings
        if not settings.external_ai_enabled or not request.allow_external_processing:
            rag_settings = settings.model_copy(
                update={
                    "rag_provider": "local",
                    "openai_api_key": None,
                    "gemini_api_key": None,
                    "embedding_provider": "none"
                    if settings.embedding_provider == "openai"
                    else settings.embedding_provider,
                }
            )
    if result.is_demo:
        rag_settings = settings.model_copy(
            update={"rag_provider": "local", "openai_api_key": None, "gemini_api_key": None}
        )
    index_status_info = None
    if not result.is_demo and settings.embedding_provider == "local":
        indexer = get_indexer()
        result = await asyncio.to_thread(indexer.overlay, result)
        index_status_info = await asyncio.to_thread(indexer.status, result)
    op = (
        usage.admit(
            user,
            "qa",
            usage.request_key(http_request),
            settings,
            analysis_id=None if result.is_demo else analysis_id,
        )
        if user
        else None
    )
    from app.saas.context import operation

    context_token = operation.set((user, settings, op) if user else None)
    try:
        answer = await answer_question(result, request.question, settings=rag_settings)
    except BaseException:
        if op:
            usage.finish(op, "failed", error_category="qa_failed")
        raise
    finally:
        operation.reset(context_token)
    if index_status_info:
        coverage = index_status_info
        note = (
            f"Semantic index: {coverage['state']}; {coverage['completed']}/{coverage['eligible']} "
            f"eligible chunks ({coverage['total']} total). Retrieval used: {answer['retrieval_mode']}. "
            "Incomplete coverage retains lexical retrieval; provider failures use lexical fallback."
        )
        answer["provider_message"] = " ".join(filter(None, [answer.get("provider_message"), note]))
    # Citation paths and ranges are checked against the pinned manifest before returning.
    manifest = {file.path for file in result.files}
    validated = []
    citations = answer["citations"]
    for citation in citations:
        path = PurePosixPath(citation["path"])
        if path.is_absolute() or ".." in path.parts or citation["path"] not in manifest:
            continue
        if citation.get("commit_sha") == result.commit_sha and source_range_is_indexed(
            result,
            citation["path"],
            citation["start_line"],
            citation["end_line"],
        ):
            validated.append(citation)
    if citations and len(validated) != len(citations):
        answer.update(
            {
                "answer": "I could not validate the retrieved citations against this snapshot, so I cannot provide a grounded answer.",
                "citations": [],
                "generation_mode": "none",
                "provider_status": "error",
                "provider_message": "Citation validation failed against the selected repository snapshot.",
                "evidence_sufficient": False,
            }
        )
    else:
        answer["citations"] = validated
    validated_answer = Answer.model_validate(answer)
    if op:
        usage.finish(op, **usage.qa_metadata(op, answer))
    return validated_answer


@app.get("/api/analyses/{analysis_id}/report.md")
def markdown_report(analysis_id: str) -> Response:
    result = _load_or_404(analysis_id)
    report = build_intelligence_report(result)

    def escape_markdown(value: str) -> str:
        value = html.escape(value.replace("\r", " ").replace("\n", " "), quote=False)
        for character in (
            "\\",
            "`",
            "*",
            "_",
            "[",
            "]",
            "(",
            ")",
            "#",
            "+",
            "-",
            ".",
            "!",
            "|",
            ">",
        ):
            value = value.replace(character, "\\" + character)
        return value

    severities = Counter(finding.severity.lower() for finding in report.findings)
    symbol_kinds = Counter(symbol.kind for symbol in report.symbols)
    execution_relationships = [
        fact
        for fact in report.flow_relationships
        if fact.statement.startswith(
            ("Static frontend request binding:", "Static route binding:", "Static direct call:")
        )
    ]
    import_relationships = [
        fact
        for fact in report.flow_relationships
        if fact.statement.endswith(".") and " imports " in fact.statement
    ]
    workflows = execution_workflows(report.change_impact_edges)
    execution_edges = list(
        {(edge.source_node, edge.target_node): edge for path in workflows for edge in path}.values()
    )
    rows = [
        f"# {escape_markdown(report.owner)}/{escape_markdown(report.name)} analysis",
        "",
        *(
            [
                "> Offline demonstration snapshot generated locally from bundled fixture source; it is not a live GitHub analysis.",
                "",
            ]
            if report.is_demo
            else []
        ),
        f"- URL: {report.repository_url}",
        f"- {'Fixture fingerprint (not a Git commit)' if report.is_demo else 'Commit'}: `{report.commit_sha}`",
        f"- Default branch: `{escape_markdown(report.default_branch)}`",
        f"- Analyzed: {report.analyzed_at.isoformat()}",
        f"- Files in manifest: {report.file_count}",
        f"- Accepted file bytes: {report.total_bytes}",
        f"- Duration: {report.duration_ms} ms",
        "",
        "## 1. Project overview",
        "",
        "## Languages",
        "",
    ]
    rows.extend(f"- {name}: {count} files" for name, count in sorted(report.languages.items()))
    rows.extend(["", "## Structure", "", f"- Extracted symbols: {len(report.symbols)}"])
    rows.extend(f"- {kind.title()}: {count}" for kind, count in sorted(symbol_kinds.items()))
    rows.extend(["", "## Project overview", ""])
    if report.facts:
        for fact in report.facts[:12]:
            citations = ", ".join(
                f"`{escape_markdown(ref.path)}:{ref.start_line}-{ref.end_line}`"
                for ref in fact.evidence
            )
            suffix = f" Evidence: {citations}." if citations else ""
            rows.append(
                f"- **{escape_markdown(fact.category.replace('_', ' ').title())} ({fact.basis}):** {escape_markdown(fact.statement)}{suffix}"
            )
    else:
        rows.append("No profile facts could be derived from this snapshot.")
    rows.extend(["", "## 2. Architecture and working", "", "## Where to start reading", ""])
    if report.starting_guide:
        for item in report.starting_guide:
            refs = ", ".join(
                f"`{escape_markdown(ref.path)}:{ref.start_line}-{ref.end_line}`"
                for ref in item.evidence
            )
            rows.append(
                f"{item.order}. **`{escape_markdown(item.path)}` — {escape_markdown(item.role)} ({item.basis}):** "
                f"{escape_markdown(item.reason)}" + (f" Evidence: {refs}." if refs else "")
            )
    else:
        rows.append(
            "No file had enough validated structural evidence to recommend a reading order."
        )
    if report.starting_guide_note:
        rows.append(escape_markdown(report.starting_guide_note))
    rows.extend(["", "## How a user interacts with the project", ""])
    if report.user_interactions:
        for fact in report.user_interactions[:8]:
            refs = ", ".join(
                f"`{escape_markdown(ref.path)}:{ref.start_line}-{ref.end_line}`"
                for ref in fact.evidence
            )
            rows.append(
                f"- **{fact.category.replace('_', ' ').title()} ({fact.basis}):** {escape_markdown(fact.statement)}"
                + (f" Evidence: {refs}." if refs else "")
            )
    else:
        rows.append("The snapshot does not establish a user-facing interaction flow.")
    rows.extend(["", "## Observed processing and module relationships", ""])
    if report.architecture_diagram:
        rows.extend(
            [
                "### Evidence-based architecture diagram",
                "",
                "```mermaid",
                report.architecture_diagram,
                "```",
                "",
            ]
        )
    if execution_relationships:
        rows.append(
            "Route bindings and direct local calls are static evidence, not proof of runtime execution or a complete call graph. Dynamic dispatch and JavaScript/TypeScript call chains may not be resolved."
        )
        for fact in execution_relationships[:10]:
            refs = ", ".join(
                f"`{escape_markdown(ref.path)}:{ref.start_line}-{ref.end_line}`"
                for ref in fact.evidence
            )
            rows.append(
                f"- {escape_markdown(fact.statement)}" + (f" Evidence: {refs}." if refs else "")
            )
    else:
        rows.append(
            "No route-to-handler or direct-call flow could be established from the available source relationships."
        )
    rows.extend(["", "## Static import dependencies", ""])
    if import_relationships:
        for fact in import_relationships[:8]:
            refs = ", ".join(
                f"`{escape_markdown(ref.path)}:{ref.start_line}-{ref.end_line}`"
                for ref in fact.evidence
            )
            rows.append(
                f"- {escape_markdown(fact.statement)}" + (f" Evidence: {refs}." if refs else "")
            )
        if len(import_relationships) > 8:
            rows.append(
                f"{len(import_relationships) - 8} additional import relationships remain in JSON."
            )
    else:
        rows.append("No local import relationships were resolved.")
    rows.extend(["", "## Connected application workflows", ""])
    for index, workflow in enumerate(workflows, 1):
        nodes = [workflow[0].source_node, *[edge.target_node for edge in workflow]]
        rows.append(f"{index}. " + " → ".join(f"`{escape_markdown(node)}`" for node in nodes))
    if workflows and not any(
        edge.relationship == "frontend_api" for edge in report.change_impact_edges
    ):
        rows.append(
            "A frontend connection is not established by this snapshot; these are supported backend paths only."
        )
    rows.extend(["", "## Selected execution relationships", ""])
    if execution_edges:
        rows.append(
            "These bounded route and direct-call edges can help focus review; they are not a complete graph or runtime-impact proof."
        )
        for edge in execution_edges[:20]:
            refs = ", ".join(
                f"`{escape_markdown(ref.path)}:{ref.start_line}-{ref.end_line}`"
                for ref in edge.evidence
            )
            rows.append(
                f"- **{edge.impact_basis.replace('_', ' ')} · {edge.relationship}:** "
                f"{escape_markdown(edge.source_node)} → {escape_markdown(edge.target_node)}. "
                f"{escape_markdown(edge.explanation)}" + (f" Evidence: {refs}." if refs else "")
            )
        if len(execution_edges) > 20:
            rows.append(
                f"{len(execution_edges) - 20} additional route/call relationships remain in the JSON report."
            )
    else:
        rows.append(
            "No validated route, direct-call, or resolvable local-import relationships were available for change-impact analysis."
        )
    rows.extend(
        ["", "## 3. Codebase analysis", "", "## Implemented behavior and documented claims", ""]
    )
    if report.implemented_features:
        for fact in report.implemented_features[:8]:
            refs = ", ".join(
                f"`{escape_markdown(ref.path)}:{ref.start_line}-{ref.end_line}`"
                for ref in fact.evidence
            )
            rows.append(
                f"- **Observed in source:** {escape_markdown(fact.statement)}"
                + (f" Evidence: {refs}." if refs else "")
            )
    else:
        rows.append(
            "No feature was classified as implementation-observed by the profile extractor."
        )
    documented = [
        fact for fact in report.facts if fact.category == "feature" and fact.basis == "documented"
    ]
    if documented:
        rows.append("Documentation claims (not runtime-verified):")
        rows.extend(f"- {escape_markdown(fact.statement)}" for fact in documented[:8])
    rows.extend(["", "## Needs review or verification", ""])
    if report.verification_needed:
        rows.extend(
            f"- **{fact.basis.title()}:** {escape_markdown(fact.statement)}"
            for fact in report.verification_needed[:8]
        )
    else:
        rows.append(
            "No specific limitation markers were extracted; runtime behavior and completeness remain unverified."
        )
    rows.extend(["", "## Tool versions", ""])
    rows.extend(
        f"- {escape_markdown(tool)}: `{escape_markdown(version)}`"
        for tool, version in sorted(report.tools.items())
    )
    rows.extend(["", "## Static analysis coverage", ""])
    rows.extend(
        f"- {escape_markdown(language)}: {escape_markdown(status.replace('_', ' '))}"
        for language, status in sorted(report.analysis_coverage.items())
    )
    rows.extend(["", "## 4. Issues and risks", "", "## Severity distribution", ""])
    rows.append(
        f"- {report.raw_finding_count} analyzer records; {len(report.findings)} unique normalized locations "
        f"({report.raw_finding_count - len(report.findings)} exact duplicate records combined)."
    )
    if severities:
        rows.extend(
            f"- {escape_markdown(level.title())}: {count}"
            for level, count in sorted(severities.items())
        )
    else:
        rows.append("- No findings were reported.")
    rows.extend(["", "## Important findings", ""])
    if not report.findings:
        rows.append(
            "No tool findings were reported. This does not establish that the code is vulnerability-free."
        )
    for finding in report.highlight_findings:
        location = escape_markdown(finding.path)
        if finding.line:
            location += f":{finding.line}"
        rows.append(
            f"- **{finding.severity.upper()} {escape_markdown(finding.rule_id)}** "
            f"`{location}` - {escape_markdown(finding.title)}: {escape_markdown(finding.message)} "
            f"(source: {escape_markdown(finding.source)}; {finding.category}; {finding.area}; "
            f"{finding.evidence_status}; {finding.actionability}; manual review required)"
        )
        rows.append(f"  - Review: {escape_markdown(finding.recommended_action)}")
        if finding.evidence:
            rows.extend(["", "  <details><summary>Evidence</summary>", "", "  <pre>"])
            rows.extend(
                "  " + html.escape(line, quote=False)
                for line in finding.evidence[:2000].splitlines()
            )
            rows.extend(["  </pre>", "  </details>"])
    if report.additional_finding_count:
        rows.append(
            f"\n{report.additional_finding_count} additional contextual or lower-priority findings remain available in the interactive Findings view and full JSON export. All critical/high and application security findings are included above."
        )
    rows.extend(["", "## Skipped or limited files", ""])
    if not report.skipped_files:
        rows.append("No files were recorded as skipped or limited.")
    for item in report.skipped_files[:8]:
        rows.append(
            f"- `{escape_markdown(item.path)}` - {escape_markdown(item.reason_skipped or 'Skipped')}"
        )
    if len(report.skipped_files) > 8:
        rows.append(
            f"- {len(report.skipped_files) - 8} additional skipped-file records are available in the JSON export."
        )
    rows.extend(["", "## 5. Recommendations and conclusion", ""])
    rows.extend(["", "## Three suggested next actions", ""])
    if report.top_recommendations:
        for item in report.top_recommendations:
            refs = ", ".join(
                f"`{escape_markdown(ref.path)}:{ref.start_line}-{ref.end_line}`"
                for ref in item.evidence
            )
            rows.append(
                f"- **{item.priority} ??? {escape_markdown(item.title)}:** "
                f"{escape_markdown(item.recommended_change)} "
                f"Why it matters: {escape_markdown(item.why_it_matters)} "
                f"Validate by: {escape_markdown(item.verification)}"
                + (f" Evidence: {refs}." if refs else "")
            )
    else:
        rows.append("No prioritized actions were supported by the saved analyzer evidence.")
    if len(report.recommendations) > len(report.top_recommendations):
        rows.append(
            f"\n{len(report.recommendations) - len(report.top_recommendations)} additional recommendations remain available in the interactive report and JSON export."
        )
    rows.extend(
        [
            "",
            "## Limitations",
            "",
            *report.limitations,
            "Review source code and validate findings before acting on them.",
            "",
        ]
    )
    return Response(
        "\n".join(rows),
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="{result.owner}-{result.name}-report.md"'
        },
    )


@app.get("/api/analyses/{analysis_id}/report.json")
def json_report(analysis_id: str) -> Response:
    result = _load_or_404(analysis_id)
    payload = result.model_dump(mode="json", exclude={"chunks"})
    canonical = build_intelligence_report(result)
    payload["findings"] = [finding.model_dump(mode="json") for finding in canonical.findings]
    payload["recommendations"] = [
        item.model_dump(mode="json") for item in canonical.recommendations
    ]
    payload["project_profile"] = ProjectProfile(
        version=result.project_profile.version,
        facts=canonical.facts,
        architecture_diagram=canonical.architecture_diagram,
    ).model_dump(mode="json")
    payload["intelligence_report"] = canonical.model_dump(mode="json")
    return Response(
        json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{result.owner}-{result.name}-report.json"'
        },
    )


if settings.frontend_dist_dir:
    from app.spa import install_spa

    install_spa(app, settings.frontend_dist_dir)
