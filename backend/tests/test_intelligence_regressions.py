"""Regression cases derived from the saved-repository audit, with no network."""

from app.schemas import ChangeImpactEdge, Chunk, FileInfo, ProfileEvidence
from app.services.reporting import (
    build_intelligence_report,
    execution_workflows,
    source_range_is_indexed,
)
from app.services.repository_profile import build_profile, enrich_analysis
from tests.test_repository_profile import snapshot


def with_sources(sources: dict[str, tuple[str, str]]):
    result = snapshot()
    return result.model_copy(update={
        "files": [FileInfo(path=path, size=len(text.encode()), language=language, line_count=len(text.splitlines()))
                  for path, (language, text) in sources.items()],
        "chunks": [Chunk(path=path, language=language, start_line=1, end_line=len(text.splitlines()), text=text)
                   for path, (language, text) in sources.items()],
        "symbols": [], "findings": [],
    })


def test_vite_boilerplate_and_usage_examples_do_not_become_project_purpose():
    result = with_sources({"README.md": ("Markdown", "# React + Vite\n\nThis template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.\n\n## A simple example\nHere's how you could generate a token for web requests.")})
    assert not any(fact.category == "purpose" for fact in build_profile(result).facts)


def test_signing_library_intro_is_preferred_to_its_usage_example():
    result = with_sources({"README.md": ("Markdown", "# Signing helpers\n\nVarious helpers to pass data to untrusted environments and to get it\nback safe and sound. Data is cryptographically signed to ensure that a\ntoken has not been tampered with.\n\n## A Simple Example\nHere's how you could generate a token for transmitting a user's id and name between web requests.")})
    purpose = next(fact for fact in build_profile(result).facts if fact.category == "purpose")
    assert "cryptographically signed" in purpose.statement
    assert "Here's how" not in purpose.statement
    assert purpose.basis == "documented"
    assert purpose.evidence == [ProfileEvidence(path="README.md", start_line=3, end_line=5)]


def test_manifest_description_can_supply_documented_purpose_without_guessing_from_name():
    result = with_sources({"package.json": ("JSON", '{"description": "A platform that manages public event registrations."}')})
    purpose = next(fact for fact in build_profile(result).facts if fact.category == "purpose")
    assert purpose.basis == "documented"
    assert purpose.evidence[0].path == "package.json"


def test_literal_navigation_is_labeled_narrowly_and_mock_routes_are_excluded():
    source = 'function App() { return <Routes><Route path="/events" element={<EventList />} /><Route path="/mock" element={<MockScreen />} /></Routes>; }'
    result = with_sources({"src/App.jsx": ("JavaScript", source), "tests/Mock.jsx": ("JavaScript", source)})
    features = [fact for fact in build_profile(result).facts if fact.category == "feature"]
    assert len(features) == 1
    assert "maps /events to EventList" in features[0].statement
    assert "business behavior is not verified" in features[0].statement
    assert features[0].evidence[0].path == "src/App.jsx"


def test_complete_frontend_function_is_recovered_without_trusting_malformed_outer_source():
    result = with_sources({
        "web/App.tsx": ("TypeScript", 'async function submit(url: string) {\n  return api.analyze(url);\n}\nfunction Broken() { return <div>'),
        "web/types.ts": ("TypeScript", 'const API = "/api";\nasync function request(path: string, init?: RequestInit) {\n  return fetch(`${API}${path}`, init);\n}\nexport const api = {\n  analyze: (url: string) => request("/analyses", { method: "POST", body: url }),\n};'),
        "app/main.py": ("Python", 'from fastapi import FastAPI\napp = FastAPI()\n@app.post("/api/analyses", response_model=dict, status_code=201)\ndef create_analysis():\n    return analyze_repository()\ndef analyze_repository():\n    return {}'),
    })
    enriched = enrich_analysis(result)
    frontends = [fact for fact in enriched.project_profile.facts if fact.statement.startswith("Static frontend request binding:")]
    assert len(frontends) == 1
    assert "App.tsx::submit -> api.analyze" in frontends[0].statement
    assert "Broken" not in frontends[0].statement
    assert all(source_range_is_indexed(result, ref.path, ref.start_line, ref.end_line) for ref in frontends[0].evidence)
    assert enriched.project_profile.version == 3
    assert any(edge.relationship == "frontend_api" for edge in build_intelligence_report(enriched).change_impact_edges)


def test_malformed_frontend_function_does_not_gain_an_execution_edge():
    from app.services.repository_profile import _frontend_call_sites

    result = with_sources({"web/App.tsx": ("TypeScript", 'async function submit() {\n  api.analyze(\n')})
    assert _frontend_call_sites(result, "analyze") == []


def test_workflow_selection_keeps_client_route_handler_and_service_connected():
    def edge(source, target, relationship):
        return ChangeImpactEdge(source_node=source, target_node=target, source_file="app.py", target_file="app.py", relationship=relationship,
                                impact_basis="direct_static", explanation="Static fixture edge", evidence=[ProfileEvidence(path="app.py", start_line=1, end_line=1)])

    noise = [edge(f"route GET /health-{index}", f"health{index}", "route_binding") for index in range(15)]
    chain = [edge("client", "route POST /analysis", "frontend_api"), edge("route POST /analysis", "handler", "route_binding"),
             edge("handler", "service", "direct_call"), edge("service", "store", "direct_call")]
    graph = [*noise, *chain, edge("store", "handler", "direct_call")]
    paths = execution_workflows(graph)
    assert paths[0] == chain
    assert len(graph) == 20  # Selection never truncates the complete graph.
    assert all(left.target_node == right.source_node for path in paths for left, right in zip(path, path[1:], strict=False))
