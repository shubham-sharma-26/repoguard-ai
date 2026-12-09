"""Build a canonical report from one persisted analysis snapshot."""

import re

from app.schemas import (
    AnalysisResult,
    ChangeImpactEdge,
    Finding,
    ImprovementRecommendation,
    IntelligenceFinding,
    IntelligenceReport,
    ProfileEvidence,
    ProfileFact,
    RepositoryGuideItem,
)
from app.services.repository_profile import (
    _is_project_purpose_candidate,
    relationship_evidence_matches,
)


def _valid_evidence(result: AnalysisResult, references: list[ProfileEvidence]) -> list[ProfileEvidence]:
    valid: list[ProfileEvidence] = []
    for reference in references:
        if source_range_is_indexed(result, reference.path, reference.start_line, reference.end_line):
            valid.append(reference)
    return valid


def source_range_is_indexed(
    result: AnalysisResult, path: str, start_line: int, end_line: int
) -> bool:
    """Return true only when the selected snapshot stores every cited source line."""
    file_info = next((item for item in result.files if item.path == path), None)
    if (
        file_info is None
        or file_info.line_count is None
        or start_line < 1
        or end_line < start_line
        or end_line > file_info.line_count
    ):
        return False

    spans: list[tuple[int, int]] = []
    for chunk in result.chunks:
        if chunk.path != path:
            continue
        stored_line_count = len(chunk.text.splitlines())
        if stored_line_count < 1:
            continue
        actual_end = min(chunk.end_line, chunk.start_line + stored_line_count - 1)
        if chunk.start_line >= 1 and actual_end >= chunk.start_line:
            spans.append((chunk.start_line, actual_end))

    cursor = start_line
    for span_start, span_end in sorted(spans):
        if span_end < cursor:
            continue
        if span_start > cursor:
            return False
        cursor = max(cursor, span_end + 1)
        if cursor > end_line:
            return True
    return False


def _valid_facts(result: AnalysisResult) -> list[ProfileFact]:
    facts: list[ProfileFact] = []
    for fact in result.project_profile.facts:
        evidence = _valid_evidence(result, fact.evidence)
        # Facts with claimed source references are retained only when at least
        # one reference resolves to this exact stored snapshot.
        if fact.evidence and not evidence:
            continue
        if fact.category == "purpose" and (
            not evidence
            or not _is_project_purpose_candidate(fact.statement)
            or not any(
                reference.path.rsplit("/", 1)[-1].casefold().split(".", 1)[0]
                != "contributing"
                for reference in evidence
            )
        ):
            continue
        if fact.category == "relationship" and not relationship_evidence_matches(fact, evidence, result):
            continue
        facts.append(fact.model_copy(update={"evidence": evidence}))
    return facts


def _valid_recommendations(result: AnalysisResult) -> list[ImprovementRecommendation]:
    recommendations: list[ImprovementRecommendation] = []
    indexes: dict[tuple[object, ...], int] = {}
    for item in result.recommendations:
        evidence = _valid_evidence(result, item.evidence)
        if not evidence:
            continue
        normalized = item.model_copy(update={"evidence": evidence})
        rule_match = re.search(
            r"reported\s+([A-Z][A-Z0-9_-]+)\s+at\s|(?:Bandit|Ruff)\s+([A-Z][A-Z0-9_-]+)\s+(?:matched|flagged)",
            normalized.problem,
            re.IGNORECASE,
        )
        rule_key = (rule_match.group(1) or rule_match.group(2)).casefold() if rule_match else None
        key = (
            normalized.priority, normalized.category, normalized.title.casefold(),
            rule_key or normalized.problem.casefold(),
            normalized.why_it_matters.casefold(),
            normalized.recommended_change.casefold(), normalized.verification.casefold(),
        )
        existing_index = indexes.get(key)
        if existing_index is not None:
            previous = recommendations[existing_index]
            references = {
                (reference.path, reference.start_line, reference.end_line): reference
                for reference in [*previous.evidence, *evidence]
            }
            additional_locations = len(references) > len(previous.evidence)
            problem = previous.problem
            if additional_locations and rule_key:
                problem = (
                    f"{rule_key.upper()} was reported at multiple source locations; "
                    "review each validated citation below."
                )
            recommendations[existing_index] = previous.model_copy(update={
                "problem": problem,
                "evidence": list(references.values()),
            })
            continue
        indexes[key] = len(recommendations)
        recommendations.append(normalized)
    return recommendations


def _starting_guide(
    result: AnalysisResult, facts: list[ProfileFact]
) -> tuple[list[RepositoryGuideItem], str | None]:
    """Build a short reading order from snapshot-validated profile evidence."""
    file_paths = {item.path for item in result.files}
    guide: list[RepositoryGuideItem] = []
    selected: set[str] = set()

    def add(path: str, role: str, reason: str, basis: str, evidence: list[ProfileEvidence]) -> None:
        if path not in file_paths or path in selected or len(guide) >= 8:
            return
        valid = _valid_evidence(result, evidence)
        if not valid:
            return
        selected.add(path)
        guide.append(RepositoryGuideItem(
            order=len(guide) + 1,
            path=path,
            role=role,
            reason=reason,
            basis=basis,
            evidence=valid,
        ))

    purpose = next((fact for fact in facts if fact.category == "purpose" and fact.evidence), None)
    if purpose:
        reference = purpose.evidence[0]
        add(
            reference.path,
            "Project purpose",
            "Start with the repository's documented purpose. Treat it as a documentation claim and compare it with implementation evidence below.",
            purpose.basis,
            [reference],
        )

    flow_facts = [
        fact for fact in facts
        if fact.category == "relationship"
        and fact.statement.startswith(("Static route binding:", "Static direct call:"))
        and fact.evidence
    ]
    for fact in flow_facts:
        if fact.statement.startswith("Static route binding:"):
            path = fact.evidence[0].path
            add(
                path,
                "Route and handler",
                f"{fact.statement} This is a static source binding, not proof of runtime or deployed reachability.",
                "observed",
                fact.evidence,
            )
        else:
            caller = fact.evidence[0].path
            target = fact.evidence[-1].path
            add(
                caller,
                "Calling module",
                f"This source file contains a call in the observed path: {fact.statement}",
                "observed",
                fact.evidence,
            )
            add(
                target,
                "Next called module",
                f"Follow the direct local call from its source: {fact.statement} The relationship is static evidence, not runtime tracing.",
                "observed",
                fact.evidence,
            )

    note: str | None = None
    if not flow_facts:
        # Use conventional entry-point hints only when the same file also has
        # extracted declarations, so the recommendation is not filename-only.
        module_paths = {
            reference.path
            for fact in facts if fact.category == "module"
            for reference in fact.evidence
        }
        for fact in facts:
            if fact.category == "entry_point" and fact.evidence:
                reference = fact.evidence[0]
                if reference.path in module_paths:
                    module_fact = next(
                        item for item in facts
                        if item.category == "module"
                        and any(ref.path == reference.path for ref in item.evidence)
                    )
                    add(
                        reference.path,
                        "Possible application entry point",
                        f"{fact.statement} The profile also found declarations in this file ({module_fact.statement}); no supported route/call chain was established.",
                        "inferred",
                        [*fact.evidence, *module_fact.evidence],
                    )

        if len(guide) < 8:
            import_pattern = re.compile(r"^(.+) imports (.+)\.$")
            for fact in facts:
                if fact.category != "relationship" or not fact.evidence:
                    continue
                match = import_pattern.match(fact.statement)
                if not match:
                    continue
                source_path = fact.evidence[0].path
                add(
                    source_path,
                    "Module with local imports",
                    f"{fact.statement} This dependency is statically visible, but does not establish runtime call order.",
                    "observed",
                    fact.evidence,
                )
                target_module = match.group(2)
                target_paths = [
                    path for path in file_paths
                    if path.rsplit(".", 1)[0].replace("/", ".") == target_module
                ]
                if len(target_paths) != 1:
                    continue
                target_path = target_paths[0]
                target_symbols = [
                    symbol for symbol in result.symbols
                    if symbol.path == target_path and symbol.kind != "import"
                ]
                if target_symbols:
                    add(
                        target_path,
                        "Imported module",
                        f"{source_path} imports this module. Extracted declarations here include {', '.join(symbol.name for symbol in target_symbols[:4])}; inspect them to understand the imported code.",
                        "observed",
                        [*fact.evidence, *[
                            ProfileEvidence(path=target_path, start_line=symbol.start_line, end_line=symbol.end_line)
                            for symbol in target_symbols[:4]
                        ]],
                    )

        if len(guide) < 2:
            # A source-declaration fallback helps on snapshots with no
            # recognized entry point or resolvable local relationship.
            by_path: dict[str, list] = {}
            for symbol in result.symbols:
                if symbol.kind in {"function", "class", "method"} and symbol.path in file_paths:
                    by_path.setdefault(symbol.path, []).append(symbol)
            for path, symbols in sorted(by_path.items(), key=lambda item: (-len(item[1]), item[0].casefold())):
                names = ", ".join(symbol.name for symbol in symbols[:5])
                add(
                    path,
                    "File with extracted declarations",
                    f"The parser found {len(symbols)} function, class, or method declaration(s) here ({names}). This is a source-structure hint only; no execution path was established.",
                    "inferred",
                    [ProfileEvidence(path=path, start_line=symbol.start_line, end_line=symbol.end_line) for symbol in symbols[:5]],
                )
                if len(guide) >= 5:
                    break

        note = (
            "No supported route-to-handler/direct-call chain was found in this snapshot. "
            "The order below uses documentation, imports, or extracted declarations and should not be read as execution order."
        )
    if not guide:
        note = "No file had enough validated documentation or structural evidence to recommend a reading order. Review the file tree and analysis coverage manually."
    return guide, note


def _change_impact_edges(
    result: AnalysisResult, facts: list[ProfileFact]
) -> list[ChangeImpactEdge]:
    """Normalize known profile relationships; never infer unobserved call edges."""
    paths = {item.path for item in result.files}
    files_by_module: dict[str, list[str]] = {}
    for path in paths:
        if "." in path.rsplit("/", 1)[-1]:
            module = path.rsplit(".", 1)[0].replace("/", ".")
            files_by_module.setdefault(module, []).append(path)

    edges: list[ChangeImpactEdge] = []
    seen: set[tuple[str, str, str]] = set()
    for fact in facts:
        if fact.category != "relationship" or not fact.evidence:
            continue
        relationship: str
        impact_basis: str
        explanation: str
        source_node: str
        target_node: str
        source_file: str
        target_file: str

        route = re.match(r"^Static route binding: (.+?) -> (\w+) \((.+)\)\.$", fact.statement)
        frontend = re.match(
            r"^Static frontend request binding: (.+?)::(\w+) -> api\.(\w+) "
            r"\((GET|POST|PUT|PATCH|DELETE) (/.+?)\) -> (.+?)::(\w+)\.$",
            fact.statement,
        )
        call = re.match(r"^Static direct call: (.+?) -> (.+?)\.$", fact.statement)
        imported = re.match(r"^(.+) imports (.+)\.$", fact.statement)
        if route:
            route_name, handler, path = route.groups()
            if path not in paths:
                continue
            source_node = f"route {route_name}"
            target_node = f"{path}::{handler}"
            source_file = target_file = path
            relationship = "route_binding"
            impact_basis = "direct_static"
            explanation = "Changing this handler may affect the statically bound route; runtime reachability and compatibility are not established."
        elif frontend:
            frontend_path, handler, api_method, method, route_path, backend_path, route_handler = frontend.groups()
            if frontend_path not in paths or backend_path not in paths:
                continue
            source_node = f"request {method} {route_path} ({frontend_path}::{handler} -> api.{api_method})"
            # Keep the route as an explicit node so the frontend request,
            # FastAPI binding, and handler/service calls form a readable chain.
            target_node = f"route {method} {route_path}"
            source_file = frontend_path
            target_file = backend_path
            relationship = "frontend_api"
            impact_basis = "direct_static"
            explanation = "The client wrapper path and method match a statically declared backend route. This source match does not prove a request succeeds or that the route is deployed."
        elif call:
            source_node, target_node = call.groups()
            source_file = source_node.split("::", 1)[0]
            target_file = target_node.split("::", 1)[0]
            if source_file not in paths or target_file not in paths:
                continue
            relationship = "direct_call"
            impact_basis = "direct_static"
            explanation = "The caller directly invokes this local function in source; changing the callee may affect the caller's behavior."
        elif imported:
            source_module, target_module = imported.groups()
            source_file = fact.evidence[0].path
            targets = files_by_module.get(target_module, [])
            if source_file not in paths or len(targets) != 1:
                continue
            target_file = targets[0]
            source_node = source_module
            target_node = target_module
            relationship = "import"
            impact_basis = "inferred"
            explanation = "The source imports this module; changing its interface may matter to the importer, but an import alone does not prove runtime use."
        else:
            continue

        evidence = _valid_evidence(result, fact.evidence)
        if not evidence:
            continue
        key = relationship, source_node, target_node
        if key in seen:
            continue
        seen.add(key)
        edges.append(ChangeImpactEdge(
            source_node=source_node,
            target_node=target_node,
            source_file=source_file,
            target_file=target_file,
            relationship=relationship,
            impact_basis=impact_basis,
            explanation=explanation,
            evidence=evidence,
        ))
        if len(edges) >= 250:
            break
    return edges


def execution_workflows(edges: list[ChangeImpactEdge]) -> list[list[ChangeImpactEdge]]:
    """Select bounded connected paths, keeping the complete input graph intact."""
    execution = [edge for edge in edges if edge.relationship != "import"]
    adjacency: dict[str, list[ChangeImpactEdge]] = {}
    for edge in execution:
        adjacency.setdefault(edge.source_node, []).append(edge)
    budget = [1500]

    def longest(node: str, visited: set[str], depth: int) -> list[ChangeImpactEdge]:
        budget[0] -= 1
        if depth >= 6 or node in visited or budget[0] <= 0:
            return []
        visited = visited | {node}
        paths = [[edge, *longest(edge.target_node, visited, depth + 1)]
                 for edge in adjacency.get(node, []) if edge.target_node not in visited]
        return min(paths, key=lambda path: (-len(path), path[0].target_node.rsplit("::", 1)[-1].startswith("_"), path[0].target_node), default=[])

    clients = [edge for edge in execution if edge.relationship == "frontend_api"]
    roots = clients + [edge for edge in execution if edge.relationship == "route_binding"
                       and not any(client.target_node == edge.source_node for client in clients)]
    if not roots:
        targets = {edge.target_node for edge in execution}
        roots = [edge for edge in execution if edge.source_node not in targets]
    paths = [[edge, *longest(edge.target_node, {edge.source_node}, 1)] for edge in roots]
    return sorted(paths, key=lambda path: (path[0].relationship != "frontend_api", -len(path), path[0].source_node))[:3]


def _architecture_diagram(edges: list[ChangeImpactEdge]) -> str | None:
    """Render selected connected workflows; imports remain separate."""
    selected = {(edge.source_node, edge.target_node): edge
                for path in execution_workflows(edges) for edge in path}
    execution_edges = list(selected.values())
    if not execution_edges:
        return None
    node_ids: dict[str, str] = {}
    for edge in execution_edges:
        for node in (edge.source_node, edge.target_node):
            if node not in node_ids and len(node_ids) < 18:
                node_ids[node] = f"m{len(node_ids)}"

    def safe_label(value: str) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]", "_", value)[:80]

    rows = ["graph TD"]
    rows.extend(
        f'  {node_ids[edge.source_node]}["{safe_label(edge.source_node)}"] --> '
        f'{node_ids[edge.target_node]}["{safe_label(edge.target_node)}"]'
        for edge in execution_edges[:30]
        if edge.source_node in node_ids and edge.target_node in node_ids
    )
    return "\n".join(rows) if len(rows) > 1 else None


def _finding_area(path: str) -> str:
    parts = path.casefold().replace("\\", "/").split("/")
    basename = parts[-1]
    if any(part in {"fixtures", "fixture", "testdata", "test_data", "demo_repository", "sample_repository", "__mocks__", "mocks"} for part in parts):
        return "fixtures"
    if any(part in {"tests", "test", "__tests__", "spec"} for part in parts) or basename.startswith(("test_", "test.", "spec_", "mock_", "mock.")):
        return "tests"
    if any(part in {"generated", "dist", "build", "vendor", "coverage"} for part in parts):
        return "generated"
    if basename in {
        "conftest.py", "setup.py", "tox.ini", "noxfile.py", "alembic.ini",
        "manage.py", "sitecustomize.py",
    }:
        return "configuration"
    return "application"


def _finding_category(finding: Finding) -> str:
    if finding.rule_id.upper() == "B101":
        # Bandit reports assert use, which is usually a context question rather
        # than a confirmed security vulnerability.
        return "quality"
    if finding.source.casefold() in {"bandit", "repoguardjs"} or finding.rule_id.upper().startswith("B"):
        return "security"
    if finding.rule_id.upper().startswith(("F", "E9")):
        return "correctness"
    if finding.source.casefold() == "ruff":
        return "quality"
    if _finding_area(finding.path) == "configuration":
        return "configuration"
    return "other"


def _normalized_findings(result: AnalysisResult) -> list[IntelligenceFinding]:
    files = {item.path: item for item in result.files}
    findings: dict[tuple[object, ...], IntelligenceFinding] = {}
    for finding in result.findings:
        file_info = files.get(finding.path)
        range_valid = bool(
            file_info
            and finding.line is not None
            and source_range_is_indexed(
                result, finding.path, finding.line, finding.end_line or finding.line
            )
        )
        area = _finding_area(finding.path) if file_info else "unknown"
        category = _finding_category(finding)
        severity = finding.severity.casefold()
        priority = "P1" if severity in {"critical", "high"} else "P2" if severity in {"medium", "moderate"} else "P3"
        actionable = range_valid and finding.rule_id.upper() != "B101" and (
            category == "security" or (severity in {"critical", "high", "medium", "moderate"} and area == "application")
        )
        if area in {"tests", "fixtures", "generated", "configuration"} and severity in {"low", "info", "informational"}:
            actionable = False
        if finding.rule_id.upper() == "B101":
            action = (
                "Bandit reports an assert statement. Review whether it enforces a production invariant; "
                "assert use alone is not a confirmed vulnerability."
            )
        elif category == "security":
            action = "Manually review this security-rule match and its surrounding code; do not treat the tool report alone as confirmation."
        else:
            action = "Review the reported rule in context and change it only if the finding applies to maintained application code."
        if area in {"tests", "fixtures", "generated", "configuration"}:
            action += f" This location is classified as {area} code, so it may be contextual rather than a production issue."
        normalized = IntelligenceFinding(
            **finding.model_dump(),
            category=category,
            area=area,
            evidence_status="tool_report" if range_valid else "unverified",
            evidence_valid=range_valid,
            actionability="actionable" if actionable else "contextual",
            priority=priority,
            recommended_action=action,
            validation_step=(
                "If the assertion guards production behavior, run the relevant tests with Python optimization enabled and rerun Bandit B101."
                if finding.rule_id.upper() == "B101"
                else f"Inspect {finding.path}:{finding.line or '?'} and rerun {finding.source} rule {finding.rule_id}; run the relevant tests after a code change."
            ),
        )
        key = (
            finding.source.casefold(), finding.rule_id.casefold(), finding.path,
            finding.line, finding.end_line,
        )
        previous = findings.get(key)
        if previous is None:
            findings[key] = normalized
        else:
            findings[key] = previous.model_copy(update={"duplicate_count": previous.duplicate_count + 1})
    return list(findings.values())


def _highlight_findings(findings: list[IntelligenceFinding]) -> list[IntelligenceFinding]:
    """Select actionable highlights; keep contextual low-level results in full findings."""
    mandatory = [
        item for item in findings
        if item.severity.casefold() in {"critical", "high"}
        or (item.category == "security" and item.area == "application")
    ]
    mandatory_ids = {id(item) for item in mandatory}
    remaining = [
        item for item in findings
        if id(item) not in mandatory_ids
        and not (
            item.area in {"tests", "fixtures", "generated"}
            and item.severity.casefold() in {"low", "info", "informational"}
        )
    ]
    rank = {"medium": 0, "moderate": 0, "low": 1, "info": 2, "informational": 2}
    remaining.sort(key=lambda item: (
        rank.get(item.severity.casefold(), 3),
        item.area != "application",
        item.category not in {"security", "correctness"},
        item.path.casefold(),
        item.line or 0,
    ))
    return mandatory + remaining[:5]


def build_intelligence_report(result: AnalysisResult) -> IntelligenceReport:
    """Return report facts and references validated against ``result`` only."""
    facts = _valid_facts(result)
    purpose = next((fact for fact in facts if fact.category == "purpose"), None)
    starting_guide, starting_guide_note = _starting_guide(result, facts)
    limitations = [
        "Repository source was inspected statically; no repository code or build scripts were executed.",
        "Static analysis and extracted relationships do not prove runtime behavior or complete security.",
        "Route and direct-call tracing is limited to complete Python files. Frontend request matches require a supported client wrapper with a literal API base and path template; the method must be explicit or use the standard GET default. Simple template path parameters are matched to declared route parameters, while computed URLs, dynamic dispatch, and JavaScript/TypeScript call chains are not resolved.",
    ]
    if result.skipped:
        limitations.append(
            f"{len(result.skipped)} files were skipped or limited; conclusions may not cover their contents."
        )
    if not purpose:
        limitations.append("Project purpose could not be established from the indexed snapshot evidence.")
    recommendations = _valid_recommendations(result)
    priority_order = {"P1": 1, "P2": 2, "P3": 3}
    category_order = {"potential_risk": 0, "confirmed_defect": 0, "missing_capability": 1, "best_practice": 2}
    recommendations.sort(key=lambda item: (priority_order[item.priority], category_order[item.category], item.title.casefold()))
    fact_groups = {
        "user_interactions": [fact for fact in facts if fact.category in {"users", "entry_point", "feature", "api"}],
        "flow_relationships": [fact for fact in facts if fact.category == "relationship"],
        "component_facts": [fact for fact in facts if fact.category in {"module", "data", "stack"}],
        "implemented_features": [fact for fact in facts if fact.category == "feature" and fact.basis == "observed"],
        "verification_needed": [fact for fact in facts if fact.category in {"limitation", "unknown"}],
    }
    impact_edges = _change_impact_edges(result, facts)
    normalized_findings = _normalized_findings(result)
    highlighted = _highlight_findings(normalized_findings)
    return IntelligenceReport(
        is_demo=result.is_demo,
        repository_url=result.url,
        owner=result.owner,
        name=result.name,
        commit_sha=result.commit_sha,
        default_branch=result.default_branch,
        analyzed_at=result.analyzed_at,
        analysis_status=result.status,
        file_count=result.file_count,
        total_bytes=result.total_bytes,
        duration_ms=result.duration_ms,
        raw_finding_count=len(result.findings),
        languages=result.languages,
        symbols=result.symbols,
        purpose=purpose,
        starting_guide=starting_guide,
        starting_guide_note=starting_guide_note,
        facts=facts,
        **fact_groups,
        change_impact_edges=impact_edges,
        architecture_diagram=_architecture_diagram(impact_edges),
        findings=normalized_findings,
        highlight_findings=highlighted,
        additional_finding_count=len(normalized_findings) - len(highlighted),
        recommendations=recommendations,
        top_recommendations=recommendations[:3],
        tools=result.tool_versions,
        analysis_coverage=result.analysis_coverage,
        skipped_files=result.skipped,
        limitations=limitations,
    )
