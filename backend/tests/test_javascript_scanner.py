import pytest

from app.services.javascript_scanner import scan_javascript


@pytest.mark.parametrize("suffix", ["js", "jsx", "ts", "tsx"])
def test_ast_rules_and_no_secret_echo(suffix):
    source = "import {exec as run} from 'node:child_process';\neval(input);\nnew Function(input);\nnode.innerHTML = input;\nrun(input);"
    findings, coverage = scan_javascript([(f"src/app.{suffix}", source)])
    assert [f.rule_id for f in findings] == ["RGA-JS-001", "RGA-JS-001", "RGA-JS-002", "RGA-JS-003"]
    assert [f.line for f in findings] == [2, 3, 4, 5]
    assert all(f.source == "RepoGuardJS" and f.status == "potential_risk" for f in findings)
    assert "input" not in findings[0].evidence
    assert "analyzed_limited_rules" in coverage.values()


def test_safe_comments_literals_and_local_exec_are_not_shell_findings():
    source = "// eval(x)\nconst s = 'node.innerHTML = x; eval(x)';\nnode.innerHTML = 'safe static text';\nexecFile(binary, args);\nfunction exec(x) {} exec(input);"
    assert scan_javascript([("safe.js", source)])[0] == []
    assert (
        scan_javascript([("safe.js", "import {exec} from 'node:child_process'; exec('fixed');")])[0]
        == []
    )


def test_malformed_and_unsupported_are_not_claimed_scanned():
    findings, coverage = scan_javascript([("bad.ts", "const = eval("), ("file.vue", "eval(x)")])
    assert findings == [] and coverage["TypeScript"] == "partially_analyzed"
    assert coverage["JavaScript"] == "no_supported_files"


def test_test_context_paths_preserved_and_exact_findings_deduplicated():
    files = [("tests/fixture.js", "eval(input)")] * 2
    findings, _ = scan_javascript(files)
    assert len(findings) == 1 and findings[0].path == "tests/fixture.js"


def test_findings_flow_through_recommendations_and_canonical_report():
    from test_semantic_retrieval import snapshot

    from app.schemas import Chunk
    from app.services.reporting import build_intelligence_report
    from app.services.repository_profile import enrich_analysis

    a = snapshot(
        [
            Chunk(
                path="tests/fixture.ts",
                language="TypeScript",
                start_line=1,
                end_line=1,
                text="eval(input)",
            )
        ]
    )
    a.findings, a.analysis_coverage = scan_javascript([("tests/fixture.ts", "eval(input)")])
    a = enrich_analysis(a)
    report = build_intelligence_report(a)
    assert len(report.findings) == 1
    assert report.findings[0].category == "security"
    assert report.findings[0].area == "tests"
    assert report.findings[0].review_status == "manual_review_required"
    recommendation = next(r for r in a.recommendations if "RGA-JS" in r.title)
    assert "explicit parsing" in recommendation.recommended_change
    assert recommendation.evidence[0].path == "tests/fixture.ts"


def test_ingestion_drops_scanner_locations_outside_snapshot_evidence(monkeypatch):
    from io import BytesIO
    from zipfile import ZipFile

    import anyio
    import httpx

    from app.core.config import Settings
    from app.services import analyzer

    archive = BytesIO()
    with ZipFile(archive, "w") as z:
        z.writestr("root/app.js", "eval(input);\n" + "// filler\n" * 800 + "eval(other);\n")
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

    monkeypatch.setattr(analyzer, "PinnedGitHubTransport", lambda _: httpx.MockTransport(respond))
    monkeypatch.setattr(
        analyzer,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            rag_provider="local",
            embedding_provider="none",
            openai_api_key=None,
            gemini_api_key=None,
        ),
    )
    a = anyio.run(analyzer.analyze_repository, "https://github.com/public/fixture")
    assert len(a.findings) == 1 and a.findings[0].line == 1
    assert a.findings[0].source == "RepoGuardJS"
    assert a.embedding_status == "not_configured"


def test_scanner_output_bound_is_reported_as_partial_coverage():
    findings, coverage = scan_javascript([("large.js", "eval(input);\n" * 5001)])
    assert len(findings) == 5000
    assert coverage["JavaScript"] == "partially_analyzed"
