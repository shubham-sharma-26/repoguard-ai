from datetime import UTC, datetime

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.services.rag import answer_question as generate_answer

client = TestClient(app)


def test_health_is_available() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_unknown_analysis_is_not_found() -> None:
    response = client.get("/api/analyses/not-a-real-id")
    assert response.status_code == 404


def test_openapi_documents_api() -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert "/api/analyses/{analysis_id}/ask" in response.json()["paths"]
    assert "/api/analyses/{analysis_id}/file-content" in response.json()["paths"]


def test_unsupported_repository_url_is_rejected_before_network_access() -> None:
    response = client.post("/api/analyses", json={"url": "https://example.com/not/a/repository"})
    assert response.status_code == 422


def test_github_connection_failure_has_actionable_network_message(monkeypatch) -> None:
    async def fail(_url):
        raise httpx.ConnectError(
            "All connection attempts failed",
            request=httpx.Request("GET", "https://api.github.com/repos/octocat/Hello-World"),
        )

    monkeypatch.setattr("app.main.analyze_repository", fail)
    response = client.post("/api/analyses", json={"url": "https://github.com/octocat/Hello-World"})
    assert response.status_code == 502
    assert "secure connection to GitHub" in response.json()["detail"]
    assert "All connection attempts failed" not in response.json()["detail"]


def test_github_timeout_has_distinct_message(monkeypatch) -> None:
    async def fail(_url):
        raise httpx.ConnectTimeout(
            "timed out",
            request=httpx.Request("GET", "https://api.github.com/repos/octocat/Hello-World"),
        )

    monkeypatch.setattr("app.main.analyze_repository", fail)
    response = client.post("/api/analyses", json={"url": "https://github.com/octocat/Hello-World"})
    assert response.status_code == 504
    assert "timed out" in response.json()["detail"]


def test_repository_error_remains_distinct_from_connectivity(monkeypatch) -> None:
    from app.services.analyzer import AnalysisError

    async def fail(_url):
        raise AnalysisError("Repository was not found or is not publicly accessible.")

    monkeypatch.setattr("app.main.analyze_repository", fail)
    response = client.post("/api/analyses", json={"url": "https://github.com/octocat/does-not-exist"})
    assert response.status_code == 422
    assert "Repository was not found" in response.json()["detail"]


def test_unexpected_analysis_exception_does_not_log_exception_text(monkeypatch, caplog) -> None:
    async def fail(_url):
        raise RuntimeError("sentinel-secret-from-untrusted-error")

    monkeypatch.setattr("app.main.analyze_repository", fail)
    response = client.post(
        "/api/analyses", json={"url": "https://github.com/octocat/Hello-World"}
    )
    assert response.status_code == 502
    assert "sentinel-secret-from-untrusted-error" not in caplog.text
    assert "Repository analysis failed (RuntimeError)" in caplog.text


def test_api_responses_include_security_headers() -> None:
    response = client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


def test_api_rejects_oversized_request_body() -> None:
    response = client.post(
        "/api/analyses",
        content=b"{}",
        headers={"Content-Length": "20000", "Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_history_returns_compact_summaries() -> None:
    response = client.get("/api/analyses")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def _analysis_payload() -> dict:
    return {
        "id": "snapshot-1",
        "owner": "octocat",
        "name": "sample",
        "url": "https://github.com/octocat/sample",
        "commit_sha": "a" * 40,
        "default_branch": "main",
        "analyzed_at": datetime.now(UTC).isoformat(),
        "status": "completed",
        "file_count": 1,
        "total_bytes": 10,
        "languages": {"Python": 1},
        "files": [{"path": "main.py", "size": 10, "language": "Python", "line_count": 1}],
        "symbols": [],
        "findings": [
            {
                "severity": "low",
                "rule_id": "F401",
                "title": "<script>alert(1)</script>",
                "message": "Unused import",
                "path": "main.py",
                "line": 1,
                "end_line": 1,
                "source": "Ruff",
                "evidence": "import secret_value",
            }
        ],
        "chunks": [
            {
                "path": "main.py",
                "language": "Python",
                "start_line": 1,
                "end_line": 1,
                "text": "print('hello')",
                "embedding": [0.5, 0.5],
                "embedding_model": "test-model",
            }
        ],
        "skipped": [],
        "tool_versions": {"ruff": "0.12.2", "bandit": "1.8.6"},
        "analysis_coverage": {
            "Python": "analyzed",
            "JavaScript": "not_analyzed",
            "TypeScript": "not_analyzed",
        },
        "duration_ms": 123,
    }


def test_file_preview_is_pinned_and_rejects_traversal(monkeypatch) -> None:
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: _analysis_payload())
    response = client.get("/api/analyses/snapshot-1/file-content?path=main.py")
    assert response.status_code == 200
    assert response.json()["chunks"][0]["text"] == "print('hello')"
    assert "embedding" not in response.json()["chunks"][0]
    unsafe = client.get("/api/analyses/snapshot-1/file-content?path=..%2Fsecrets.txt")
    assert unsafe.status_code == 422


def test_ask_drops_citations_from_another_commit(monkeypatch) -> None:
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: _analysis_payload())
    async def fake_answer(_analysis, _question, settings=None):
        return {
            "answer": "Untrusted citation",
            "citations": [
                {
                    "path": "main.py",
                    "start_line": 1,
                    "end_line": 1,
                    "commit_sha": "b" * 40,
                }
            ],
            "mode": "lexical",
        }

    monkeypatch.setattr("app.main.answer_question", fake_answer)
    response = client.post(
        "/api/analyses/snapshot-1/ask", json={"question": "What is here?"}
    )
    assert response.status_code == 200
    assert response.json()["citations"] == []
    assert response.json()["evidence_sufficient"] is False
    assert "could not validate" in response.json()["answer"]


def test_ask_uses_requested_snapshot_and_drops_nonexistent_paths_and_ranges(monkeypatch) -> None:
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: _analysis_payload())
    received = []

    async def fake_answer(analysis, _question, settings=None):
        received.append((analysis.id, analysis.commit_sha))
        return {
            "answer": "Untrusted citations",
            "citations": [
                {
                    "path": "missing.py",
                    "start_line": 1,
                    "end_line": 1,
                    "commit_sha": analysis.commit_sha,
                },
                {
                    "path": "main.py",
                    "start_line": 1,
                    "end_line": 2,
                    "commit_sha": analysis.commit_sha,
                },
            ],
            "mode": "lexical",
        }

    monkeypatch.setattr("app.main.answer_question", fake_answer)
    response = client.post("/api/analyses/snapshot-1/ask", json={"question": "What is here?"})

    assert response.status_code == 200
    assert received == [("snapshot-1", "a" * 40)]
    assert response.json()["citations"] == []
    assert response.json()["generation_mode"] == "none"
    assert response.json()["evidence_sufficient"] is False
    assert "Untrusted citations" not in response.json()["answer"]


def test_ask_rejects_manifest_lines_missing_from_stored_snapshot_chunks(monkeypatch) -> None:
    payload = _analysis_payload()
    payload["files"][0]["line_count"] = 2
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: payload)

    async def fake_answer(analysis, _question, settings=None):
        return {
            "answer": "The second line does something.",
            "citations": [{
                "path": "main.py", "start_line": 2, "end_line": 2,
                "commit_sha": analysis.commit_sha,
            }],
            "mode": "lexical",
        }

    monkeypatch.setattr("app.main.answer_question", fake_answer)
    response = client.post(
        "/api/analyses/snapshot-1/ask", json={"question": "What does line two do?"}
    )

    assert response.status_code == 200
    assert response.json()["citations"] == []
    assert response.json()["evidence_sufficient"] is False
    assert "could not validate" in response.json()["answer"].lower()


def test_ask_accepts_clipped_citation_for_truncated_retrieved_chunk(monkeypatch) -> None:
    payload = _analysis_payload()
    payload["id"] = "truncated-chunk-snapshot"
    payload["files"] = [{
        "path": "docs/RAG_PIPELINE.md",
        "size": 100,
        "language": "Markdown",
        "line_count": 5,
    }]
    payload["chunks"] = [{
        "path": "docs/RAG_PIPELINE.md",
        "language": "Markdown",
        "start_line": 1,
        "end_line": 5,
        "text": "The best thing in my project is grounded repository evidence.\n"
        "Stored excerpts define which source lines can be cited.",
    }]
    payload["findings"] = []
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: payload)

    class DeterministicProvider:
        async def generate(self, _system_prompt, _user_prompt):
            return '{"answer":"Evidence is grounded in the stored source.","citations":[1]}'

    async def answer_with_mock_provider(analysis, question, settings=None):
        return await generate_answer(
            analysis,
            question,
            provider=DeterministicProvider(),
            settings=settings or Settings(_env_file=None, rag_provider="local"),
        )

    monkeypatch.setattr("app.main.answer_question", answer_with_mock_provider)
    response = client.post(
        "/api/analyses/truncated-chunk-snapshot/ask",
        json={"question": "What is the best thing in my project?"},
    )

    assert response.status_code == 200
    assert response.json()["generation_mode"] == "llm"
    assert response.json()["evidence_sufficient"] is True
    assert response.json()["citations"] == [{
        "path": "docs/RAG_PIPELINE.md",
        "start_line": 1,
        "end_line": 2,
        "commit_sha": "a" * 40,
    }]


def test_reports_escape_untrusted_markdown_and_omit_raw_source(monkeypatch) -> None:
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: _analysis_payload())
    report = client.get("/api/analyses/snapshot-1/report.md")
    assert report.status_code == 200
    assert "## Where to start reading" in report.text
    assert "## Severity distribution" in report.text
    assert "## Static analysis coverage" in report.text
    report_sections = [
        "## 1. Project overview",
        "## 2. Architecture and working",
        "## 3. Codebase analysis",
        "## 4. Issues and risks",
        "## 5. Recommendations and conclusion",
    ]
    assert [report.text.index(section) for section in report_sections] == sorted(
        report.text.index(section) for section in report_sections
    )
    assert "F401" in report.text
    assert "## Limitations" in report.text
    assert "JavaScript: not analyzed" in report.text
    assert "&lt;script&gt;" in report.text
    assert "<script>" not in report.text
    json_report = client.get("/api/analyses/snapshot-1/report.json")
    assert json_report.status_code == 200
    assert "chunks" not in json_report.json()
    assert json_report.json()["intelligence_report"]["commit_sha"] == "a" * 40
    assert "starting_guide" in json_report.json()["intelligence_report"]
    assert "test-model" not in json_report.text


def test_json_report_profile_uses_the_same_validated_facts_as_the_canonical_report(monkeypatch) -> None:
    payload = _analysis_payload()
    payload["project_profile"] = {
        "version": 1,
        "facts": [{
            "category": "relationship",
            "statement": "Static route binding: GET /login -> login (missing.py).",
            "basis": "observed",
            "evidence": [{"path": "main.py", "start_line": 1, "end_line": 1}],
        }],
        "architecture_diagram": 'graph TD\n  stale["stale"] --> route["missing.py"]',
    }
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: payload)

    response = client.get("/api/analyses/snapshot-1/report.json")

    assert response.status_code == 200
    exported = response.json()
    canonical = exported["intelligence_report"]
    assert exported["project_profile"]["facts"] == canonical["facts"]
    assert canonical["facts"]
    assert not any("missing.py" in fact["statement"] for fact in canonical["facts"])
    assert exported["project_profile"]["architecture_diagram"] is None
    assert canonical["architecture_diagram"] is None

    detail = client.get("/api/analyses/snapshot-1")
    assert detail.status_code == 200
    assert detail.json()["project_profile"]["facts"] == canonical["facts"]
    assert detail.json()["project_profile"]["architecture_diagram"] is None


def test_interactive_intelligence_report_is_snapshot_scoped(monkeypatch) -> None:
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: _analysis_payload())
    response = client.get("/api/analyses/snapshot-1/intelligence-report")
    assert response.status_code == 200
    assert response.json()["commit_sha"] == "a" * 40
    assert response.json()["owner"] == "octocat"
    assert response.json()["findings"][0]["path"] == "main.py"
    assert response.json()["limitations"]


def test_older_saved_profile_is_rebuilt_from_its_readme_snapshot(monkeypatch) -> None:
    payload = _analysis_payload()
    readme = "# RepoGuard AI\n\nRepoGuard AI is a local-first analyzer for public GitHub projects."
    payload["files"].append({"path": "README.md", "size": len(readme), "language": "Markdown", "line_count": 3})
    payload["chunks"].append({
        "path": "README.md", "language": "Markdown", "start_line": 1,
        "end_line": 3, "text": readme,
    })
    payload["file_count"] = 2
    payload["project_profile"] = {"version": 1, "facts": [], "architecture_diagram": None}
    monkeypatch.setattr("app.main.get_analysis", lambda _analysis_id: payload)

    response = client.get("/api/analyses/snapshot-1/intelligence-report")

    assert response.status_code == 200
    purpose = response.json()["purpose"]
    assert "local-first analyzer" in purpose["statement"]
    assert purpose["evidence"][0]["path"] == "README.md"
