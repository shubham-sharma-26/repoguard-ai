from app.schemas import (
    Chunk,
    FileInfo,
    Finding,
    ImprovementRecommendation,
    ProfileEvidence,
    ProfileFact,
    ProjectProfile,
    Symbol,
)
from app.services.reporting import build_intelligence_report
from app.services.repository_profile import build_profile, build_recommendations
from tests.test_repository_profile import snapshot


def test_canonical_report_keeps_only_evidence_from_selected_snapshot() -> None:
    result = snapshot()
    profile = result.project_profile.model_copy(update={
        "version": 1,
        "facts": [
            ProfileFact(
                category="purpose",
                statement="This account portal helps users manage their profiles.",
                basis="documented",
                evidence=[ProfileEvidence(path="README.md", start_line=1, end_line=2)],
            ),
            ProfileFact(
                category="feature",
                statement="Unsupported source reference",
                basis="observed",
                evidence=[ProfileEvidence(path="other-snapshot.py", start_line=1, end_line=1)],
            ),
        ],
    })
    report = build_intelligence_report(result.model_copy(update={"project_profile": profile}))

    assert report.commit_sha == result.commit_sha
    assert report.purpose is not None
    assert report.purpose.evidence[0].path == "README.md"
    assert len(report.facts) == 1
    assert report.findings[0].path == "src/auth.ts"
    assert "no repository code" in report.limitations[0].lower()


def test_canonical_report_discloses_missing_purpose_evidence() -> None:
    result = snapshot().model_copy(update={"project_profile": ProjectProfile(version=1, facts=[])})
    report = build_intelligence_report(result)
    assert report.purpose is None
    assert any("purpose could not be established" in item.lower() for item in report.limitations)


def test_report_rejects_relationship_claims_whose_valid_citations_do_not_support_endpoints() -> None:
    result = snapshot()
    supported_call = ProfileFact(
        category="relationship",
        statement="Static direct call: src/app.ts::createApp -> src/auth.ts::AuthService.",
        basis="observed",
        evidence=[
            ProfileEvidence(path="src/app.ts", start_line=2, end_line=2),
            ProfileEvidence(path="src/auth.ts", start_line=2, end_line=2),
        ],
    )
    mismatched_call = ProfileFact(
        category="relationship",
        statement="Static direct call: src/app.ts::createApp -> src/auth.ts::AuthService.",
        basis="observed",
        evidence=[ProfileEvidence(path="README.md", start_line=1, end_line=2)],
    )
    mismatched_route = ProfileFact(
        category="relationship",
        statement="Static route binding: GET /login -> login (src/auth.ts).",
        basis="observed",
        evidence=[ProfileEvidence(path="src/app.ts", start_line=2, end_line=2)],
    )
    profile = ProjectProfile(
        version=1,
        facts=[supported_call, mismatched_call, mismatched_route],
        architecture_diagram='graph TD\n  fake["unverified edge"] --> claim["unverified target"]',
    )

    report = build_intelligence_report(result.model_copy(update={"project_profile": profile}))

    assert report.flow_relationships == [supported_call]
    assert len(report.change_impact_edges) == 1
    assert report.change_impact_edges[0].evidence == supported_call.evidence
    assert report.architecture_diagram is not None
    assert "createApp" in report.architecture_diagram
    assert "unverified" not in report.architecture_diagram


def test_report_requires_cited_lines_to_exist_in_stored_snapshot_chunks() -> None:
    result = snapshot()
    shortened_chunks = [
        chunk.model_copy(update={"end_line": 3, "text": "line one\nline two\nline three"})
        if chunk.path == "src/auth.ts"
        else chunk
        for chunk in result.chunks
    ]
    profile = ProjectProfile(version=1, facts=[
        ProfileFact(
            category="purpose", statement="This project provides a documented account-management workflow.", basis="documented",
            evidence=[ProfileEvidence(path="README.md", start_line=1, end_line=2)],
        ),
        ProfileFact(
            category="feature", statement="Evidence is outside stored source chunks", basis="observed",
            evidence=[ProfileEvidence(path="src/auth.ts", start_line=5, end_line=5)],
        ),
        ProfileFact(
            category="feature", statement="Evidence remains available", basis="observed",
            evidence=[ProfileEvidence(path="src/auth.ts", start_line=2, end_line=2)],
        ),
    ])
    valid_recommendation = ImprovementRecommendation(
        priority="P2", category="best_practice", title="Review available line",
        problem="A supported source opportunity", why_it_matters="It is visible in stored evidence.",
        recommended_change="Inspect the cited line.", verification="Review the updated source.",
        evidence=[ProfileEvidence(path="src/auth.ts", start_line=2, end_line=2)],
    )
    unavailable_recommendation = valid_recommendation.model_copy(update={
        "title": "Review unavailable line",
        "evidence": [ProfileEvidence(path="src/auth.ts", start_line=5, end_line=5)],
    })
    limited = result.model_copy(update={
        "chunks": shortened_chunks,
        "project_profile": profile,
        "recommendations": [valid_recommendation, unavailable_recommendation],
    })

    report = build_intelligence_report(limited)

    assert report.purpose is not None
    assert {fact.statement for fact in report.facts} == {
        "This project provides a documented account-management workflow.", "Evidence remains available",
    }
    assert [item.title for item in report.recommendations] == ["Review available line"]
    # Keep the scanner record and its security highlight, but mark the location
    # unverified instead of deleting the finding due to incomplete stored source.
    security = next(item for item in report.findings if item.rule_id == "B105")
    assert security.evidence_valid is False
    assert security in report.highlight_findings


def test_findings_are_classified_deduplicated_and_never_drop_security_reports() -> None:
    result = snapshot()
    original = result.findings[0]
    test_finding = Finding(
        severity="low", rule_id="F401", title="Unused import", message="Remove or use it",
        path="tests/auth.test.ts", line=2, end_line=2, source="Ruff", evidence="import unused",
    )
    unverified_security = Finding(
        severity="high", rule_id="B999", title="Security rule", message="Review this report",
        path="missing.py", line=4, end_line=4, source="Bandit", evidence="redacted evidence",
    )
    same_rule_same_location = original.model_copy(update={
        "title": "Alternate scanner wording",
        "message": "The same rule was emitted with different descriptive text.",
    })
    updated = result.model_copy(update={
        "findings": [original, original, original, same_rule_same_location, test_finding, unverified_security]
    })
    report = build_intelligence_report(updated)

    assert report.raw_finding_count == 6
    assert len(report.findings) == 3
    security = next(item for item in report.findings if item.category == "security" and item.path == original.path)
    assert security.area == "application"
    assert security.duplicate_count == 4
    assert security.evidence_valid is True
    contextual = next(item for item in report.findings if item.path == "tests/auth.test.ts")
    assert contextual.area == "tests"
    assert contextual.actionability == "contextual"
    invalid = next(item for item in report.findings if item.path == "missing.py")
    assert invalid.evidence_valid is False
    assert invalid.category == "security"
    assert invalid.actionability == "contextual"
    assert "confirmation" in invalid.recommended_action


def test_concise_highlights_prioritize_application_risks_and_keep_full_contextual_inventory() -> None:
    result = snapshot()
    ordinary = [
        Finding(
            severity="low", rule_id=f"F{index}", title=f"Style {index}",
            message="Contextual style observation", path="src/auth.ts",
            line=index, end_line=index, source="Ruff",
        )
        for index in range(1, 7)
    ]
    security_test = Finding(
        severity="low", rule_id="B999", title="Security match in test", message="Review",
        path="tests/auth.test.ts", line=2, end_line=2, source="Bandit",
    )
    report = build_intelligence_report(result.model_copy(update={
        "findings": [*ordinary, security_test, result.findings[0]],
    }))

    highlighted_paths = {(item.path, item.rule_id) for item in report.highlight_findings}
    assert (security_test.path, security_test.rule_id) not in highlighted_paths
    assert (result.findings[0].path, result.findings[0].rule_id) in highlighted_paths
    assert len(report.highlight_findings) == 6  # application security/high plus five ordinary
    assert any(item.path == security_test.path for item in report.findings)
    assert report.additional_finding_count == len(report.findings) - len(report.highlight_findings)


def test_report_selection_stays_bounded_without_dropping_high_findings_from_full_report() -> None:
    result = snapshot()
    contextual = [
        Finding(
            severity="low", rule_id=f"T{index}", title="Assertion style",
            message="Contextual test observation", path="tests/auth.test.ts",
            line=2, end_line=2, source="Ruff",
        )
        for index in range(20)
    ]
    critical = Finding(
        severity="critical", rule_id="B900", title="Critical scanner result",
        message="Requires review", path="src/auth.ts", line=5, end_line=5, source="Bandit",
    )

    report = build_intelligence_report(result.model_copy(update={
        "findings": [*contextual, critical],
    }))

    assert len(report.findings) == 21
    assert all(item not in report.highlight_findings for item in report.findings if item.area == "tests")
    assert any(item.rule_id == "B900" for item in report.highlight_findings)


def test_demo_repository_scanner_matches_are_contextual_fixtures_and_remain_in_full_report() -> None:
    result = snapshot()
    path = "backend/app/demo_repository/src/demo_app.py"
    finding = Finding(
        severity="low", rule_id="B101", title="Use of assert", message="Fixture assertion",
        path=path, line=1, end_line=1, source="Bandit",
    )
    file = FileInfo(path=path, size=12, language="Python", line_count=1)
    chunk = Chunk(path=path, language="Python", start_line=1, end_line=1, text="assert ready")
    report = build_intelligence_report(result.model_copy(update={
        "files": [*result.files, file],
        "chunks": [*result.chunks, chunk],
        "findings": [finding],
    }))

    stored = next(item for item in report.findings if item.path == path)

    assert stored.area == "fixtures"
    assert stored.actionability == "contextual"
    assert stored in report.findings
    assert stored not in report.highlight_findings


def test_application_bandit_assert_warning_is_contextual_not_a_confirmed_security_issue() -> None:
    result = snapshot()
    path = "src/guards.py"
    source = "def check(value):\n    assert value\n    return value\n"
    finding = Finding(
        severity="low", rule_id="B101", title="Use of assert",
        message="Use of assert detected", path=path, line=2, end_line=2, source="Bandit",
    )
    file = FileInfo(path=path, size=len(source), language="Python", line_count=3)
    chunk = Chunk(path=path, language="Python", start_line=1, end_line=3, text=source)
    report = build_intelligence_report(result.model_copy(update={
        "files": [*result.files, file],
        "chunks": [*result.chunks, chunk],
        "findings": [finding],
    }))

    stored = next(item for item in report.findings if item.path == path)
    recommendation = next(
        item
        for item in build_recommendations(result.model_copy(update={
            "files": [*result.files, file],
            "chunks": [*result.chunks, chunk],
            "findings": [finding],
        }))
        if "assert" in item.title.casefold()
    )

    assert stored.category == "quality"
    assert stored.evidence_status == "tool_report"
    assert stored.actionability == "contextual"
    assert "not a confirmed vulnerability" in stored.recommended_action
    assert recommendation.evidence[0].path == path
    assert "if the assertion is intended" in recommendation.why_it_matters.casefold()


def test_canonical_recommendations_drop_stale_or_unreferenced_items_and_deduplicate_without_hiding_security() -> None:
    result = snapshot()
    supported = ImprovementRecommendation(
        priority="P1", category="potential_risk", title="Review scanner match",
        problem="Bandit reported a pattern", why_it_matters="It may need security review.",
        recommended_change="Inspect the cited code.", verification="Rerun Bandit and relevant tests.",
        evidence=[ProfileEvidence(path="src/auth.ts", start_line=2, end_line=3)],
    )
    stale = supported.model_copy(update={
        "evidence": [ProfileEvidence(path="previous-commit.py", start_line=1, end_line=1)]
    })
    unreferenced = supported.model_copy(update={"evidence": []})
    report = build_intelligence_report(result.model_copy(update={
        "recommendations": [supported, supported, stale, unreferenced]
    }))

    assert len(report.recommendations) == 1
    assert report.recommendations[0].evidence == supported.evidence
    assert report.top_recommendations[0].category == "potential_risk"
    assert any(
        item.category == "security" and item.severity == "high"
        for item in report.highlight_findings
    )


def test_matching_recommendations_combine_locations_but_keep_distinct_rules_separate() -> None:
    result = snapshot()
    base = ImprovementRecommendation(
        priority="P1", category="potential_risk", title="Review unsafe pattern",
        problem="Bandit reported B105 at src/auth.ts:2: literal credential pattern.",
        why_it_matters="The pattern may need security review.",
        recommended_change="Review and remove the unsafe pattern if confirmed.",
        verification="Rerun Bandit and relevant tests.",
        evidence=[ProfileEvidence(path="src/auth.ts", start_line=2, end_line=2)],
    )
    second_location = base.model_copy(update={
        "problem": "Bandit reported B105 at src/auth.ts:5: another literal credential pattern.",
        "evidence": [ProfileEvidence(path="src/auth.ts", start_line=5, end_line=5)],
    })
    other_rule = second_location.model_copy(update={
        "problem": "Bandit reported B106 at src/auth.ts:5: a separate rule.",
    })

    report = build_intelligence_report(result.model_copy(update={
        "recommendations": [base, second_location, other_rule],
    }))

    grouped = [item for item in report.recommendations if "B105" in item.problem]
    assert len(grouped) == 1
    assert {(item.path, item.start_line) for item in grouped[0].evidence} == {
        ("src/auth.ts", 2), ("src/auth.ts", 5),
    }
    assert any("B106" in item.problem for item in report.recommendations)


def test_starting_guide_orders_documentation_entry_point_and_imported_module_with_valid_citations() -> None:
    result = snapshot()
    result = result.model_copy(update={"project_profile": build_profile(result)})

    report = build_intelligence_report(result)
    paths = [item.path for item in report.starting_guide]

    assert paths[:3] == ["README.md", "src/app.ts", "src/auth.ts"]
    assert report.starting_guide[0].basis == "documented"
    assert report.starting_guide[1].basis == "inferred"
    assert report.starting_guide[2].basis == "observed"
    assert "imports" in report.starting_guide[2].reason
    imported = next(edge for edge in report.change_impact_edges if edge.relationship == "import")
    assert imported.target_file == "src/auth.ts"
    assert imported.impact_basis == "inferred"
    assert imported.evidence[0].path == "src/app.ts"
    assert report.architecture_diagram is None  # imports stay out of execution-flow diagrams
    for item in report.starting_guide:
        assert item.order >= 1
        assert item.evidence
        for reference in item.evidence:
            file = next(source for source in result.files if source.path == reference.path)
            assert 1 <= reference.start_line <= reference.end_line <= file.line_count


def test_starting_guide_uses_supported_flow_and_discloses_when_flow_is_unavailable() -> None:
    result = snapshot()
    sources = {
        "src/routes.py": "from fastapi import APIRouter\nfrom .service import load_user\nrouter = APIRouter()\n@router.get('/users')\ndef get_users():\n    return load_user()",
        "src/service.py": "def load_user():\n    return {'users': []}",
    }
    added_files = [
        FileInfo(path=path, size=len(text), language="Python", line_count=len(text.splitlines()))
        for path, text in sources.items()
    ]
    added_chunks = [
        Chunk(path=path, language="Python", start_line=1, end_line=len(text.splitlines()), text=text)
        for path, text in sources.items()
    ]
    added_symbols = [
        Symbol(name="get_users", kind="function", path="src/routes.py", start_line=5, end_line=6),
        Symbol(name="load_user", kind="function", path="src/service.py", start_line=1, end_line=2),
    ]
    connected = result.model_copy(update={
        "files": [*result.files, *added_files],
        "chunks": [*result.chunks, *added_chunks],
        "symbols": [*result.symbols, *added_symbols],
    })
    connected = connected.model_copy(update={"project_profile": build_profile(connected)})
    connected_report = build_intelligence_report(connected)

    assert [item.path for item in connected_report.starting_guide[:3]] == [
        "README.md", "src/routes.py", "src/service.py"
    ]
    assert "Static route binding" in connected_report.starting_guide[1].reason
    assert connected_report.starting_guide[2].basis == "observed"
    assert "not runtime tracing" in connected_report.starting_guide[2].reason
    route_impact = next(
        edge for edge in connected_report.change_impact_edges
        if edge.relationship == "route_binding"
    )
    call_impact = next(
        edge for edge in connected_report.change_impact_edges
        if edge.relationship == "direct_call"
    )
    assert route_impact.source_node == "route GET /users"
    assert call_impact.source_node == "src/routes.py::get_users"
    assert call_impact.target_node == "src/service.py::load_user"
    assert call_impact.impact_basis == "direct_static"
    assert connected_report.architecture_diagram is not None
    assert "src_routes.py__get_users" in connected_report.architecture_diagram
    assert "src_service.py__load_user" in connected_report.architecture_diagram
    for edge in connected_report.change_impact_edges:
        assert edge.evidence
        for reference in edge.evidence:
            source = next(file for file in connected.files if file.path == reference.path)
            assert 1 <= reference.start_line <= reference.end_line <= source.line_count

    incomplete_text = "@router.get('/users')\ndef get_users():\n    return load_user()"
    incomplete_file = FileInfo(
        path="src/incomplete.py", size=len(incomplete_text), language="Python", line_count=3
    )
    incomplete_chunk = Chunk(
        path="src/incomplete.py", language="Python", start_line=1, end_line=2,
        text="@router.get('/users')\ndef get_users():",
    )
    incomplete = snapshot().model_copy(update={
        "files": [*snapshot().files, incomplete_file],
        "chunks": [*snapshot().chunks, incomplete_chunk],
    })
    incomplete = incomplete.model_copy(update={"project_profile": build_profile(incomplete)})
    assert not any(
        edge.source_file == "src/incomplete.py" or edge.target_file == "src/incomplete.py"
        for edge in build_intelligence_report(incomplete).change_impact_edges
    )

    no_structure = result.model_copy(update={
        "project_profile": ProjectProfile(version=1, facts=[]),
        "symbols": [],
    })
    empty_report = build_intelligence_report(no_structure)
    assert empty_report.starting_guide == []
    assert empty_report.change_impact_edges == []
    assert empty_report.starting_guide_note is not None
    assert "No file had enough validated" in empty_report.starting_guide_note
