from app.schemas import AnalysisResult, Chunk, FileInfo, Finding, ProfileEvidence, Symbol
from app.services.reporting import build_intelligence_report
from app.services.repository_profile import (
    build_profile,
    build_recommendations,
    enrich_analysis,
    relationship_evidence_matches,
)


def snapshot() -> AnalysisResult:
    files = [
        FileInfo(path="README.md", size=40, language="Markdown", line_count=2),
        FileInfo(path="package.json", size=80, language="JSON", line_count=5),
        FileInfo(path="src/app.ts", size=100, language="TypeScript", line_count=12),
        FileInfo(path="src/auth.ts", size=100, language="TypeScript", line_count=8),
        FileInfo(path="src/pages/LoginPage.tsx", size=60, language="TypeScript", line_count=3),
        FileInfo(path="tests/auth.test.ts", size=50, language="TypeScript", line_count=4),
    ]
    return AnalysisResult(
        id="snap", owner="o", name="n", url="https://github.com/o/n", commit_sha="a" * 40,
        default_branch="main", analyzed_at="2026-01-01T00:00:00Z", status="completed",
        file_count=len(files), total_bytes=340, languages={"TypeScript": 4, "Markdown": 1, "JSON": 1},
        files=files,
        symbols=[
            Symbol(name="createApp", kind="function", path="src/app.ts", start_line=2, end_line=8, summary=""),
            Symbol(name="AuthService", kind="class", path="src/auth.ts", start_line=1, end_line=8, summary=""),
            Symbol(name="./auth", kind="import", path="src/app.ts", start_line=1, end_line=1, summary=""),
        ],
        findings=[Finding(severity="high", rule_id="B105", title="Possible hardcoded password", message="Review literal", path="src/auth.ts", line=5, end_line=5, source="Bandit")],
        chunks=[
            Chunk(path="README.md", language="Markdown", start_line=1, end_line=2, text="# A small account portal\nUsers can sign in and manage profiles."),
            Chunk(path="package.json", language="JSON", start_line=1, end_line=5, text='{"dependencies":{"react":"^19","express":"^5"}}'),
            Chunk(path="src/app.ts", language="TypeScript", start_line=1, end_line=12, text="import { AuthService } from './auth';\nexport function createApp() {\n  app.get('/health', health);\n  fetch('/api/items');\n  return new AuthService();\n}\n\nexport function health() {}\n\n// app setup\n\n// end"),
            Chunk(path="src/auth.ts", language="TypeScript", start_line=1, end_line=8, text="export class AuthService extends BaseModel {\n signIn() { return true; }\n // TODO: hash password before saving\n}\nconst password = 'secret';\nexport const ready = true;\n\n// end"),
            Chunk(path="src/pages/LoginPage.tsx", language="TypeScript", start_line=1, end_line=3, text="export function LoginPage() {\n return <form />;\n}"),
            Chunk(path="tests/auth.test.ts", language="TypeScript", start_line=1, end_line=4, text="test('sign in', () => {});"),
        ], skipped=[], tool_versions={}, analysis_coverage={"TypeScript": "not_analyzed"}, duration_ms=1,
    )


def test_profile_extracts_documentation_stack_modules_and_relationships() -> None:
    profile = build_profile(snapshot())
    categories = {fact.category for fact in profile.facts}
    assert {"purpose", "stack", "module", "relationship", "testing", "limitation"} <= categories
    purpose = next(fact for fact in profile.facts if fact.category == "purpose")
    assert "manage profiles" in purpose.statement
    assert purpose.basis == "documented"
    assert profile.architecture_diagram and "graph TD" in profile.architecture_diagram


def test_project_purpose_prefers_readme_description_and_ignores_contributing_instructions() -> None:
    result = snapshot()
    contributing = FileInfo(
        path="CONTRIBUTING.md", size=55, language="Markdown", line_count=2
    )
    contribution_chunk = Chunk(
        path="CONTRIBUTING.md", language="Markdown", start_line=1, end_line=2,
        text="# Contributing\nBefore contributing, install the development dependencies.",
    )
    readme = next(chunk for chunk in result.chunks if chunk.path == "README.md")
    readme = readme.model_copy(update={
        "text": "# RepoGuard AI\nRepoGuard AI analyzes public repositories and helps developers understand code structure."
    })
    result = result.model_copy(update={
        "files": [contributing, *result.files],
        "chunks": [contribution_chunk, readme, *[chunk for chunk in result.chunks if chunk.path != "README.md"]],
    })

    purpose = next(fact for fact in build_profile(result).facts if fact.category == "purpose")

    assert purpose.evidence[0].path == "README.md"
    assert "analyzes public repositories" in purpose.statement


def test_project_purpose_is_unknown_when_only_contribution_instructions_exist() -> None:
    result = snapshot()
    file = FileInfo(path="CONTRIBUTING.md", size=45, language="Markdown", line_count=2)
    chunk = Chunk(
        path=file.path, language="Markdown", start_line=1, end_line=2,
        text="# Contributing\nInstall dependencies and run the test suite.",
    )
    result = result.model_copy(update={
        "files": [file],
        "chunks": [chunk],
        "symbols": [],
        "project_profile": result.project_profile.model_copy(update={"facts": []}),
    })

    assert not any(fact.category == "purpose" for fact in build_profile(result).facts)


def test_project_purpose_uses_readme_intro_and_skips_installation_instructions() -> None:
    result = snapshot()
    content = (
        "# RepoGuard AI\n\n"
        "RepoGuard AI is a local-first analyzer for public GitHub projects.\n\n"
        "It shortens the first review of an unfamiliar codebase for developers by showing structure, scanner results, and cited answers.\n\n"
        "## Installation\n\nInstall dependencies and start the application."
    )
    file = next(item for item in result.files if item.path == "README.md")
    result = result.model_copy(update={
        "files": [item.model_copy(update={"line_count": len(content.splitlines())}) if item.path == file.path else item for item in result.files],
        "chunks": [Chunk(path="README.md", language="Markdown", start_line=1, end_line=len(content.splitlines()), text=content), *[item for item in result.chunks if item.path != "README.md"]],
    })

    purpose = next(fact for fact in build_profile(result).facts if fact.category == "purpose")

    assert "local-first analyzer" in purpose.statement
    assert "developers" in purpose.statement
    assert "Install dependencies" not in purpose.statement
    assert purpose.evidence[0].path == "README.md"
    assert purpose.evidence[0].start_line == 3
    assert purpose.evidence[0].end_line == 5


def test_recommendations_are_prioritized_and_cite_snapshot_locations() -> None:
    recs = build_recommendations(snapshot())
    assert any(r.category == "potential_risk" and r.priority == "P1" for r in recs)
    assert any(r.category == "missing_capability" and r.priority == "P2" for r in recs)
    for recommendation in recs:
        for evidence in recommendation.evidence:
            file = next(f for f in snapshot().files if f.path == evidence.path)
            assert 1 <= evidence.start_line <= evidence.end_line <= file.line_count


def test_recommendations_require_located_snapshot_evidence_and_deduplicate_exact_matches() -> None:
    result = snapshot()
    finding = result.findings[0]
    stale = finding.model_copy(update={"path": "stale-snapshot.py", "line": 1})
    unlocated = finding.model_copy(update={"path": "src/auth.ts", "line": None})
    second_location = finding.model_copy(update={"line": 6, "end_line": 6})
    updated = result.model_copy(update={
        "findings": [finding, finding, second_location, stale, unlocated],
        "analysis_coverage": {**result.analysis_coverage, "Rust": "not_analyzed"},
    })

    recommendations = build_recommendations(updated)
    finding_recs = [item for item in recommendations if item.title == "Review B105 scanner match"]

    assert len(finding_recs) == 2
    assert {item.evidence[0].start_line for item in finding_recs} == {finding.line, 6}
    assert not any(item.title.endswith("Rust") for item in recommendations)
    assert all(item.evidence for item in recommendations)


def test_sql_scanner_recommendation_is_actionable_without_claiming_exploitability() -> None:
    result = snapshot()
    sql = "query = f\"SELECT * FROM users WHERE name = '{name}'\""
    file = FileInfo(path="src/query.py", size=len(sql), language="Python", line_count=1)
    chunk = Chunk(path=file.path, language="Python", start_line=1, end_line=1, text=sql)
    finding = Finding(
        severity="high", rule_id="B608", title="Possible SQL injection",
        message="Possible SQL injection vector through string-based query construction",
        path=file.path, line=1, end_line=1, source="Bandit",
    )
    updated = result.model_copy(update={"files": [*result.files, file], "chunks": [*result.chunks, chunk], "findings": [finding]})

    recommendation = next(item for item in build_recommendations(updated) if item.title == "Review SQL string construction")

    assert "does not establish" in recommendation.problem
    assert "Trace each interpolated expression" in recommendation.recommended_change
    assert "bound as parameters" in recommendation.recommended_change
    assert "focused test" in recommendation.verification
    assert recommendation.evidence == [ProfileEvidence(path="src/query.py", start_line=1, end_line=1)]


def test_sql_recommendation_uses_stored_bounded_identifier_and_bind_evidence() -> None:
    result = snapshot()
    source = "\n".join([
        "def _vector_table(dimensions):",
        "    if not 1 <= dimensions <= 4096:",
        "        raise ValueError('unsupported')",
        "    return f'repoguard_chunk_vectors_{dimensions}'",
        "statement = sql_text(f\"INSERT INTO {table} (value) VALUES (:value)\")",
        "connection.execute(statement, {'value': supplied})",
    ])
    file = FileInfo(path="src/storage.py", size=len(source), language="Python", line_count=6)
    chunk = Chunk(path=file.path, language="Python", start_line=1, end_line=6, text=source)
    finding = Finding(
        severity="high", rule_id="B608", title="Possible SQL injection", message="String construction",
        path=file.path, line=5, end_line=5, source="Bandit",
    )
    updated = result.model_copy(update={"files": [*result.files, file], "chunks": [*result.chunks, chunk], "findings": [finding]})

    recommendation = next(item for item in build_recommendations(updated) if item.title == "Review SQL string construction")

    assert "guarded to 1–4096" in recommendation.why_it_matters
    assert "does not establish" in recommendation.why_it_matters
    assert {item.start_line for item in recommendation.evidence} == {1, 5}


def test_low_bandit_assertions_in_tests_remain_findings_without_production_recommendations() -> None:
    result = snapshot()
    finding = Finding(
        severity="low", rule_id="B101", title="Use of assert", message="Test assertion",
        path="tests/auth.test.py", line=1, end_line=1, source="Bandit",
    )
    file = FileInfo(path=finding.path, size=8, language="Python", line_count=1)
    chunk = Chunk(path=finding.path, language="Python", start_line=1, end_line=1, text="assert True")
    updated = result.model_copy(update={"files": [*result.files, file], "chunks": [*result.chunks, chunk], "findings": [finding]})

    assert not any(item.title == "Use of assert" for item in build_recommendations(updated))
    assert updated.findings == [finding]


def test_profile_detects_routes_calls_components_models_and_incomplete_markers() -> None:
    profile = build_profile(snapshot())
    facts = profile.facts

    assert any(f.category == "api" and "route declaration" in f.statement for f in facts)
    assert any(f.category == "api" and "Outbound HTTP/API" in f.statement for f in facts)
    assert not any(f.category == "feature" and "LoginPage" in f.statement for f in facts)
    assert any(f.category == "data" and "AuthService" in f.statement for f in facts)
    todo = next(f for f in facts if f.category == "limitation" and "TODO" in f.statement)
    assert todo.basis == "observed"
    assert todo.evidence[0].path == "src/auth.ts"
    assert todo.evidence[0].start_line == 3
    dependency = next(f for f in facts if "react (^19)" in f.statement)
    assert dependency.evidence[0].path == "package.json"


def test_python_todo_detection_ignores_marker_text_in_strings_but_keeps_comments() -> None:
    source = (
        'pattern = r"\\b(TODO|FIXME|XXX)\\b\\s*[:\\-]?"\n'
        'terms = {"TODO", "FIXME", "XXX"}\n'
        'message = "TODO: this is ordinary response text"\n'
        'intent_terms.update({"TODO", "FIXME", "deprecated"})\n'
        'if "todo" in text:\n    pass\n'
        "# TODO: implement the missing validation\n"
    )
    file = FileInfo(
        path="backend/app/services/rag.py",
        size=len(source),
        language="Python",
        line_count=7,
    )
    chunk = Chunk(
        path=file.path,
        language="Python",
        start_line=1,
        end_line=7,
        text=source,
    )
    result = snapshot().model_copy(update={
        "files": [*snapshot().files, file],
        "chunks": [*snapshot().chunks, chunk],
    })

    markers = [
        fact for fact in build_profile(result).facts
        if fact.category == "limitation" and "Incomplete-work marker" in fact.statement
    ]

    markers_in_fixture = [
        fact for fact in markers if fact.evidence[0].path == file.path
    ]
    assert len(markers_in_fixture) == 1
    assert markers_in_fixture[0].evidence[0].start_line == 7
    assert "implement the missing validation" in markers_in_fixture[0].statement


def test_test_client_calls_are_not_reported_as_application_api_observations() -> None:
    result = snapshot()
    path = "tests/test_api.py"
    mock_path = "src/__mocks__/api-client.ts"
    source = (
        'response = client.post("/api/analyses", json={"url": repo_url})\n'
        '@app.get("/mock-route")\n'
        "def test_route():\n    return response\n"
    )
    file = FileInfo(path=path, size=len(source), language="Python", line_count=4)
    chunk = Chunk(path=path, language="Python", start_line=1, end_line=4, text=source)
    mock_source = 'client.post("/api/analyses", json={"url": repo_url})\n'
    mock_file = FileInfo(
        path=mock_path, size=len(mock_source), language="TypeScript", line_count=1
    )
    mock_chunk = Chunk(
        path=mock_path, language="TypeScript", start_line=1, end_line=1, text=mock_source
    )
    result = result.model_copy(update={
        "files": [*result.files, file, mock_file],
        "chunks": [*result.chunks, chunk, mock_chunk],
    })

    api_facts = [fact for fact in build_profile(result).facts if fact.category == "api"]

    assert api_facts
    assert all(fact.evidence[0].path not in {path, mock_path} for fact in api_facts)


def test_profile_links_frontend_request_to_matching_fastapi_route_and_local_call() -> None:
    result = snapshot()
    sources = {
        "frontend/src/App.tsx": "async function submit(url: string) {\n  const result = await api.analyze(url);\n  return result;\n}\nfunction AnalysisPage(id: string) {\n  return api.intelligenceReport(id);\n}",
        "frontend/src/types.ts": "const API = \"/api\";\nasync function request<T>(path: string, init?: RequestInit) {\n  const response = await fetch(`${API}${path}`, init);\n  return response;\n}\nexport const api = {\n  analyze: (url: string) =>\n    request<AnalysisSummary>(\"/analyses\", {\n      method: \"POST\",\n      body: JSON.stringify({ url }),\n    }),\n};",
        "backend/app/main.py": "from app.services.analyzer import analyze_repository\nfrom app.services.reporting import build_intelligence_report\n@app.post(\"/api/analyses\")\nasync def create_analysis(request):\n    result = await analyze_repository(request.url)\n    save_analysis(result)\n    return _summary(result)\n@app.get(\"/api/analyses/{analysis_id}/intelligence-report\")\ndef intelligence_report(analysis_id):\n    return build_intelligence_report(_load_or_404(analysis_id))\ndef save_analysis(result):\n    return result\ndef _summary(result):\n    return result\ndef _load_or_404(analysis_id):\n    return analysis_id",
        "backend/app/services/analyzer.py": "async def analyze_repository(url):\n    return url",
        "backend/app/services/reporting.py": "def build_intelligence_report(result):\n    return result",
    }
    sources["frontend/src/types.ts"] = sources["frontend/src/types.ts"].replace(
        "    }),\n};", "    }),\n  intelligenceReport: (id: string) =>\n    request<Report>(`/analyses/${id}/intelligence-report`),\n};"
    )
    extra_files = [
        FileInfo(path=path, size=len(source), language="TypeScript" if path.endswith((".tsx", ".ts")) else "Python", line_count=len(source.splitlines()))
        for path, source in sources.items()
    ]
    extra_chunks = [
        Chunk(path=path, language=file.language, start_line=1, end_line=file.line_count or 1, text=source)
        for (path, source), file in zip(sources.items(), extra_files, strict=True)
    ]
    added_symbols = [
        Symbol(name="submit", kind="function", path="frontend/src/App.tsx", start_line=1, end_line=4),
        Symbol(name="AnalysisPage", kind="function", path="frontend/src/App.tsx", start_line=5, end_line=7),
    ]
    updated = result.model_copy(update={
        "files": [*result.files, *extra_files],
        "chunks": [*result.chunks, *extra_chunks],
        "symbols": [*result.symbols, *added_symbols],
    })

    profile = build_profile(updated)
    request_fact = next(
        fact for fact in profile.facts
        if fact.statement.startswith("Static frontend request binding:")
        and "api.analyze" in fact.statement
    )
    report = build_intelligence_report(updated.model_copy(update={"project_profile": profile}))

    assert "submit -> api.analyze (POST /api/analyses)" in request_fact.statement
    assert relationship_evidence_matches(request_fact, request_fact.evidence, updated)
    assert not relationship_evidence_matches(
        request_fact.model_copy(update={"statement": request_fact.statement.replace("/api/analyses", "/api/elsewhere")}),
        request_fact.evidence,
        updated,
    )
    assert any(edge.relationship == "frontend_api" for edge in report.change_impact_edges)
    assert report.architecture_diagram is not None
    assert any("POST /api/analyses" in fact.statement for fact in report.implemented_features)
    frontend_edge = next(edge for edge in report.change_impact_edges if edge.relationship == "frontend_api")
    route_edge = next(edge for edge in report.change_impact_edges if edge.relationship == "route_binding")
    service_edge = next(
        edge for edge in report.change_impact_edges
        if edge.relationship == "direct_call" and "analyze_repository" in edge.target_node
    )
    assert frontend_edge.target_node == route_edge.source_node
    assert route_edge.target_node == service_edge.source_node

    report_request = next(
        fact for fact in profile.facts
        if fact.statement.startswith("Static frontend request binding:")
        and "api.intelligenceReport" in fact.statement
    )
    assert "GET /api/analyses/{analysis_id}/intelligence-report" in report_request.statement
    assert relationship_evidence_matches(report_request, report_request.evidence, updated)
    assert not relationship_evidence_matches(
        report_request.model_copy(
            update={"statement": report_request.statement.replace("intelligence-report", "unverified-path")}
        ),
        report_request.evidence,
        updated,
    )
    report_route = next(
        edge for edge in report.change_impact_edges
        if edge.relationship == "route_binding"
        and "intelligence-report" in edge.source_node
    )
    report_builder = next(
        edge for edge in report.change_impact_edges
        if edge.relationship == "direct_call"
        and "build_intelligence_report" in edge.target_node
    )
    assert (
        f"({report_route.source_node.removeprefix('route ')}) -> "
        "backend/app/main.py::intelligence_report."
    ) in report_request.statement
    assert report_route.target_node == report_builder.source_node
    assert "intelligence_report" in report.architecture_diagram
    assert "build_intelligence_report" in report.architecture_diagram


def test_profile_does_not_promote_mock_or_demo_components_to_features() -> None:
    result = snapshot()
    source = "export function MockDashboard() { return <div />; }"
    files = [
        FileInfo(path=path, size=len(source), language="TypeScript", line_count=1)
        for path in (
            "backend/app/demo_repository/web/MockDashboard.tsx",
            "src/__mocks__/MockDashboard.tsx",
        )
    ]
    chunks = [
        Chunk(path=file.path, language="TypeScript", start_line=1, end_line=1, text=source)
        for file in files
    ]
    updated = result.model_copy(update={
        "files": [*result.files, *files],
        "chunks": [*result.chunks, *chunks],
    })

    features = [fact for fact in build_profile(updated).facts if fact.category == "feature"]

    assert not any("MockDashboard" in fact.statement for fact in features)


def test_profile_traces_python_route_handler_and_imported_call_chain_with_evidence() -> None:
    current = snapshot()
    sources = {
        "src/routes.py": "from fastapi import APIRouter\nfrom .service import load_user\nrouter = APIRouter()\n@router.get(\"/users/{user_id}\")\ndef get_user_route(user_id: int):\n    return load_user(user_id)",
        "src/service.py": "from .repository import find_user\ndef load_user(user_id: int):\n    return find_user(user_id)",
        "src/repository.py": "def find_user(user_id: int):\n    return {\"id\": user_id}",
    }
    files = [
        FileInfo(path=path, size=len(text), language="Python", line_count=len(text.splitlines()))
        for path, text in sources.items()
    ]
    chunks = [
        Chunk(path=path, language="Python", start_line=1, end_line=len(text.splitlines()), text=text)
        for path, text in sources.items()
    ]
    symbols = [
        Symbol(name=".service", kind="import", path="src/routes.py", start_line=2, end_line=2),
        Symbol(name="get_user_route", kind="function", path="src/routes.py", start_line=5, end_line=6),
        Symbol(name=".repository", kind="import", path="src/service.py", start_line=1, end_line=1),
        Symbol(name="load_user", kind="function", path="src/service.py", start_line=2, end_line=3),
        Symbol(name="find_user", kind="function", path="src/repository.py", start_line=1, end_line=2),
    ]
    updated = current.model_copy(update={
        "files": [*current.files, *files],
        "chunks": [*current.chunks, *chunks],
        "symbols": [*current.symbols, *symbols],
        "file_count": current.file_count + len(files),
        "languages": {**current.languages, "Python": len(files)},
    })

    profile = build_profile(updated)
    flows = [fact for fact in profile.facts if fact.category == "relationship" and fact.statement.startswith("Static ")]
    route = next(fact for fact in flows if fact.statement.startswith("Static route binding:"))
    route_to_service = next(fact for fact in flows if "routes.py::get_user_route" in fact.statement)
    service_to_repository = next(fact for fact in flows if fact.statement.startswith("Static direct call: src/service.py::load_user ->"))

    assert "GET /users/{user_id}" in route.statement
    assert "get_user_route" in route.statement
    assert "service.py::load_user" in route_to_service.statement
    assert "repository.py::find_user" in service_to_repository.statement
    assert {ref.path for ref in route_to_service.evidence} == {"src/routes.py", "src/service.py"}
    assert {ref.path for ref in service_to_repository.evidence} == {"src/service.py", "src/repository.py"}
    assert profile.architecture_diagram is not None
    assert "users" in profile.architecture_diagram
    assert "src_service.py__load_user" in profile.architecture_diagram

    related_finding = Finding(
        severity="high", rule_id="B301", title="Review risky operation",
        message="Review this call", path="src/service.py", line=3, end_line=3,
        source="Bandit", evidence="scanner excerpt",
    )
    contextual_test_finding = Finding(
        severity="low", rule_id="F401", title="Unused import in test",
        message="Remove or use the import", path="tests/auth.test.ts", line=2,
        end_line=2, source="Ruff",
    )
    enriched = enrich_analysis(updated.model_copy(update={
        "findings": [related_finding, contextual_test_finding]
    }))
    related_recommendation = next(
        item for item in enriched.recommendations if item.title == "Review B301 scanner match"
    )
    assert "GET /users/{user_id}" in related_recommendation.why_it_matters
    assert "src/routes.py::get_user_route" in related_recommendation.why_it_matters
    assert {item.path for item in related_recommendation.evidence} == {"src/service.py", "src/routes.py"}
    assert "static relationships do not establish runtime reachability" in related_recommendation.why_it_matters
    assert all(
        reference.path in {file.path for file in updated.files}
        for reference in related_recommendation.evidence
    )
    test_recommendation = next(
        item for item in enriched.recommendations if item.title == "Review F401 scanner match"
    )
    assert "test or fixture code" in test_recommendation.why_it_matters


def test_profile_skips_route_tracing_when_indexed_python_source_is_incomplete_or_malformed() -> None:
    current = snapshot()
    path = "src/routes.py"
    content = "@router.get('/users')\ndef list_users():\n    return []"
    file = FileInfo(path=path, size=len(content), language="Python", line_count=3)
    incomplete = Chunk(path=path, language="Python", start_line=1, end_line=2, text="@router.get('/users')\ndef list_users():")
    malformed_text = "@router.get('/users')\ndef list_users(:\n    return []"
    malformed = Chunk(path=path, language="Python", start_line=1, end_line=3, text=malformed_text)

    partial_profile = build_profile(current.model_copy(update={
        "files": [*current.files, file], "chunks": [*current.chunks, incomplete],
    }))
    malformed_profile = build_profile(current.model_copy(update={
        "files": [*current.files, file], "chunks": [*current.chunks, malformed],
    }))

    assert not any(f.statement.startswith("Static route binding:") for f in partial_profile.facts)
    assert not any(f.statement.startswith("Static route binding:") for f in malformed_profile.facts)


def test_profile_redacts_credential_shaped_documentation_and_todo_text() -> None:
    current = snapshot()
    docs = next(chunk for chunk in current.chunks if chunk.path == "README.md")
    modified_docs = docs.model_copy(update={"text": "# Demo\nThe token='private-value' is never printed in profile output."})
    auth = next(chunk for chunk in current.chunks if chunk.path == "src/auth.ts")
    modified_auth = auth.model_copy(update={"text": "export class AuthService extends BaseModel {\n // TODO: API_KEY='private-value'\n}"})
    updated = current.model_copy(update={
        "chunks": [modified_docs if chunk is docs else modified_auth if chunk is auth else chunk for chunk in current.chunks]
    })

    statements = " ".join(fact.statement for fact in build_profile(updated).facts)

    assert "private-value" not in statements
    assert "[REDACTED]" in statements
