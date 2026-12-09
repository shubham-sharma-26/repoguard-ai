"""Evidence-only repository profile synthesis for an analyzed snapshot."""

from __future__ import annotations

import ast
import io
import json
import re
import tokenize
import tomllib
from collections import defaultdict
from pathlib import PurePosixPath

from app.schemas import (
    AnalysisResult,
    FileInfo,
    Finding,
    ImprovementRecommendation,
    ProfileEvidence,
    ProfileFact,
    ProjectProfile,
)

_DOCS = {"readme", "overview", "architecture", "contributing"}
_MANIFESTS = {
    "pyproject.toml", "requirements.txt", "package.json", "cargo.toml",
    "go.mod", "pom.xml", "build.gradle", "composer.json",
}
_ROUTE_METHODS = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "delete": "DELETE", "head": "HEAD", "options": "OPTIONS"}
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|client[_-]?secret|password|secret|token|private[_-]?key)\b(\s*[:=]\s*)([^\s,;]+)"
)
_SECRET_TOKEN = re.compile(r"(?i)\b(?:Bearer\s+)[A-Za-z0-9._~+/-]{12,}|\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{30,})\b")
_PURPOSE_VERBS = re.compile(
    r"\b(?:helps?|provides?|offers?|enables?|analy[sz]es?|inspects?|scans?|reviews?|"
    r"generates?|automates?|manages?|serves?|shortens?|is designed to|is an? (?:[\w-]+\s+){0,3}"
    r"(?:application|tool|platform|service|analyzer|analyser|assistant|system))\b",
    re.IGNORECASE,
)
_INSTRUCTION_START = re.compile(
    r"^(?:please\s+)?(?:install|to install|run|use|configure|set up|setup|contribute|"
    r"before contributing|before you|add|create|open|follow|see|check|test|build|"
    r"submit|start|to get started)\b",
    re.IGNORECASE,
)
_PURPOSE_DESCRIPTION = re.compile(
    r"^(?:an?|the)\b.{0,180}\b(?:application|tool|platform|service|analyzer|"
    r"analyser|assistant|system|framework)\b",
    re.IGNORECASE,
)
_PURPOSE_BOILERPLATE = re.compile(
    r"\b(?:this template|vite \+ react|react \+ vite|minimal setup|"
    r"currently, two official plugins|here(?:'s| is) how|for example|"
    r"you (?:can|could) (?:generate|install|run|use)|this example)\b", re.I,
)
_NON_APPLICATION_PATHS = {
    "test", "tests", "__tests__", "spec", "fixture", "fixtures", "testdata",
    "test_data", "demo_repository", "sample_repository", "example_repository",
    "generated", "dist", "build", "vendor", "coverage", "mocks", "__mocks__",
}


def _safe_text(value: str) -> str:
    value = _SECRET_ASSIGNMENT.sub(r"\1\2[REDACTED]", value)
    return _SECRET_TOKEN.sub("[REDACTED CREDENTIAL]", value)


def _is_project_purpose_candidate(value: str) -> bool:
    return (
        len(value) >= 24
        and not _INSTRUCTION_START.search(value)
        and not _PURPOSE_BOILERPLATE.search(value)
        and bool(_PURPOSE_VERBS.search(value) or _PURPOSE_DESCRIPTION.search(value)
                 or re.search(r"\b(?:helpers? to|cryptographically signed|library for|library to)\b", value, re.I))
    )


def _is_application_source(path: str) -> bool:
    parts = path.casefold().replace("\\", "/").split("/")
    basename = parts[-1]
    return not (
        any(part in _NON_APPLICATION_PATHS for part in parts)
        or basename.startswith(("test_", "test.", "spec_", "mock"))
    )


def _purpose_fact(result: AnalysisResult, documents: list[FileInfo]) -> ProfileFact | None:
    """Prefer a concise introductory README paragraph over setup instructions."""
    ordered = sorted(
        documents,
        key=lambda item: (0 if PurePosixPath(item.path).name.casefold().startswith("readme") else 1, item.path.casefold()),
    )
    for document in ordered:
        chunks = sorted((chunk for chunk in result.chunks if chunk.path == document.path), key=lambda item: item.start_line)
        paragraphs: list[tuple[str, int, int]] = []
        current: list[tuple[str, int]] = []
        stop_document = False
        for chunk in chunks:
            for offset, raw in enumerate(chunk.text.splitlines()):
                line_number = chunk.start_line + offset
                stripped = raw.strip()
                if re.match(r"^#{1,6}\s+", stripped):
                    if current:
                        paragraphs.append((" ".join(line for line, _ in current), current[0][1], current[-1][1]))
                        current = []
                    heading = re.sub(r"^#{1,6}\s+", "", stripped).casefold()
                    if re.search(r"install|setup|getting started|contribut|usage|example|configuration|feature|capabilit|test|architecture|technology", heading):
                        stop_document = True
                        break
                    continue
                if not stripped or stripped.startswith(("```", "[", "!", "<")):
                    if current:
                        paragraphs.append((" ".join(line for line, _ in current), current[0][1], current[-1][1]))
                        current = []
                    continue
                line = re.sub(r"^>\s*|^[-*+]\s+|^\d+[.)]\s+", "", stripped)
                line = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", line)
                if not line or _INSTRUCTION_START.search(line):
                    continue
                current.append((line, line_number))
            if stop_document:
                break
            if len(paragraphs) >= 4:
                break
        if current:
            paragraphs.append((" ".join(line for line, _ in current), current[0][1], current[-1][1]))
        candidates = [item for item in paragraphs if _is_project_purpose_candidate(item[0])]
        if not candidates:
            continue
        statement, start, end = candidates[0]
        # Include the adjacent introductory paragraph when it explains the
        # problem or workflow; keep the evidence directly tied to those lines.
        candidate_index = paragraphs.index(candidates[0])
        if candidate_index + 1 < len(paragraphs):
            following = paragraphs[candidate_index + 1]
            if (
                following[1] <= end + 3
                and len(statement) + len(following[0]) <= 800
                and re.search(r"developer|user|workflow|review|codebase|repository|project", following[0], re.I)
                and _is_project_purpose_candidate(following[0])
            ):
                statement = f"{statement} {following[0]}"
                end = following[2]
        return ProfileFact(
            category="purpose",
            statement=_safe_text(statement[:800]),
            basis="documented",
            evidence=[_evidence(document.path, start, end)],
        )
    # A manifest description is a documentation claim, never a runtime inference.
    for path, source in _complete_indexed_sources(result, {"json", "toml"}).items():
        if not _is_application_source(path):
            continue
        try:
            data = json.loads(source) if path.endswith("package.json") else tomllib.loads(source) if path.endswith("pyproject.toml") else {}
            project = data.get("project", {}) if isinstance(data, dict) else {}
            description = (data.get("description") or (project.get("description") if isinstance(project, dict) else None)) if isinstance(data, dict) else None
        except (ValueError, TypeError):
            continue
        if isinstance(description, str) and _is_project_purpose_candidate(description):
            line = next((i for i, value in enumerate(source.splitlines(), 1) if description in value), None)
            if line:
                return ProfileFact(category="purpose", statement=_safe_text(description[:800]), basis="documented", evidence=[_evidence(path, line)])
    return None


def _manifest_dependencies(path: str, text: str) -> list[str]:
    """Read dependency declarations without importing or executing project files."""
    basename = path.rsplit("/", 1)[-1].casefold()
    try:
        if basename == "package.json":
            data = json.loads(text)
            if not isinstance(data, dict):
                return []
            return [
                f"{name} ({version})"
                for section in ("dependencies", "devDependencies", "peerDependencies")
                for name, version in (data.get(section, {}).items() if isinstance(data.get(section), dict) else [])
                if isinstance(name, str) and isinstance(version, str)
            ]
        if basename == "pyproject.toml":
            data = tomllib.loads(text)
            dependencies = data.get("project", {}).get("dependencies", [])
            if not isinstance(dependencies, list):
                return []
            return [item for item in dependencies if isinstance(item, str)]
        if basename == "requirements.txt":
            return [
                line.strip()
                for line in text.splitlines()
                if line.strip() and not line.lstrip().startswith(("#", "-"))
            ]
    except (json.JSONDecodeError, tomllib.TOMLDecodeError, TypeError, ValueError):
        return []
    return []


def _evidence(path: str, start: int = 1, end: int | None = None) -> ProfileEvidence:
    return ProfileEvidence(path=path, start_line=start, end_line=max(start, end or start))


def _valid_references(result: AnalysisResult, references: list[ProfileEvidence]) -> list[ProfileEvidence]:
    files = {file.path: file for file in result.files}
    return [
        reference for reference in references
        if reference.path in files
        and files[reference.path].line_count is not None
        and reference.start_line > 0
        and reference.end_line >= reference.start_line
        and reference.end_line <= files[reference.path].line_count
    ]


def _normalize_api_route_path(path: str) -> str:
    """Normalize only simple template variables and named route parameters."""
    normalized = re.sub(r"\$\{[A-Za-z_$][\w$]*\}", "{}", path)
    normalized = re.sub(r"\{[^/{}]+\}", "{}", normalized)
    return normalized.rstrip("/") or "/"


def relationship_evidence_matches(
    fact: ProfileFact,
    references: list[ProfileEvidence],
    result: AnalysisResult | None = None,
) -> bool:
    """Check that cited files support the endpoints named by an extracted relationship."""
    paths = {reference.path for reference in references}
    route = re.match(r"^Static route binding: .+ -> \w+ \((.+)\)\.$", fact.statement)
    if route:
        return route.group(1) in paths
    call = re.match(r"^Static direct call: (.+?) -> (.+?)\.$", fact.statement)
    if call:
        source_path = call.group(1).split("::", 1)[0]
        target_path = call.group(2).split("::", 1)[0]
        return source_path in paths and target_path in paths
    imported = re.match(r"^(.+) imports (.+)\.$", fact.statement)
    if imported:
        source_module = imported.group(1)
        return any(
            reference.path.rsplit(".", 1)[0].replace("/", ".") == source_module
            for reference in references
        )
    frontend = re.match(
        r"^Static frontend request binding: (.+?)::(\w+) -> api\.(\w+) "
        r"\((GET|POST|PUT|PATCH|DELETE) (/.+?)\) -> (.+?)::(\w+)\.$",
        fact.statement,
    )
    if frontend:
        frontend_path, handler, api_method, method, route_path, backend_path, route_handler = frontend.groups()
        if result is None or not {frontend_path, backend_path} <= paths:
            return False
        snippets = _referenced_source_text(result, references)
        frontend_source = snippets.get(frontend_path, "")
        api_source = "\n".join(snippets.values())
        wrapper = re.search(
            rf"(?ms)^\s*{re.escape(api_method)}\s*:\s*\([^)]*\)\s*=>\s*"
            r"request(?:<[^>]+>)?\(\s*(?:`([^`]*)`|(['\"])(/[^'\"]*)\2)"
            r"(?:\s*,\s*\{\s*method:\s*(['\"])(GET|POST|PUT|PATCH|DELETE)\4)?",
            api_source,
        )
        if wrapper is None:
            return False
        template_path, _, literal_path, _, wrapper_method = wrapper.groups()
        relative_path = template_path if template_path is not None else literal_path
        prefix = re.search(r"const\s+API\s*=\s*(['\"])(/[^'\"]*)\1", api_source)
        if not relative_path or prefix is None:
            return False
        wrapper_method = wrapper_method or "GET"
        wrapper_path = _normalize_api_route_path(prefix.group(2).rstrip("/") + relative_path)
        return bool(
            re.search(rf"(?:async\s+)?function\s+{re.escape(handler)}\b", frontend_source)
            and re.search(rf"\bapi\.{re.escape(api_method)}\s*\(", frontend_source)
            and wrapper_method == method
            and wrapper_path == _normalize_api_route_path(route_path)
            and re.search(r"fetch\s*\(\s*`\$\{API\}\$\{path\}`", api_source)
            and _has_cited_route(result, references, backend_path, route_handler, method, route_path)
        )
    return True


def _has_cited_route(result, references, path, handler, method, route_path) -> bool:
    """Validate the literal route in complete saved Python, including decorator kwargs."""
    source = _complete_python_sources(result).get(path)
    if source is None:
        return False
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return False
    cited = {line for ref in references if ref.path == path for line in range(ref.start_line, ref.end_line + 1)}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) or node.name != handler:
            continue
        for decorator in node.decorator_list:
            if (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == method.casefold() and decorator.args
                and isinstance(decorator.args[0], ast.Constant) and decorator.args[0].value == route_path
                and set(range(decorator.lineno, node.lineno + 1)) <= cited):
                return True
    return False


def _referenced_source_text(
    result: AnalysisResult, references: list[ProfileEvidence]
) -> dict[str, str]:
    """Read only the cited, stored lines for validating a relationship claim."""
    text_by_path: dict[str, dict[int, str]] = defaultdict(dict)
    for chunk in result.chunks:
        for offset, line in enumerate(chunk.text.splitlines()):
            text_by_path[chunk.path][chunk.start_line + offset] = line
    cited: dict[str, list[str]] = defaultdict(list)
    for reference in references:
        lines = text_by_path.get(reference.path, {})
        selected = [lines.get(number) for number in range(reference.start_line, reference.end_line + 1)]
        if selected and all(line is not None for line in selected):
            cited[reference.path].extend(line or "" for line in selected)
    return {path: "\n".join(lines) for path, lines in cited.items()}


def _complete_python_sources(result: AnalysisResult) -> dict[str, str]:
    """Reassemble only complete, untruncated Python files from indexed chunks."""
    return _complete_indexed_sources(result, {"python"})


def _complete_indexed_sources(
    result: AnalysisResult, languages: set[str]
) -> dict[str, str]:
    """Reassemble complete indexed files for bounded static relationship checks."""
    sources: dict[str, str] = {}
    for file in result.files:
        if file.language.casefold() not in languages or not file.line_count or file.line_count > 800:
            continue
        lines: list[str | None] = [None] * file.line_count
        valid = True
        for chunk in result.chunks:
            if chunk.path != file.path:
                continue
            chunk_lines = chunk.text.splitlines()
            if (
                chunk.start_line < 1
                or chunk.end_line > file.line_count
                or len(chunk_lines) != chunk.end_line - chunk.start_line + 1
            ):
                valid = False
                break
            for offset, line in enumerate(chunk_lines):
                index = chunk.start_line - 1 + offset
                if lines[index] is not None and lines[index] != line:
                    valid = False
                    break
                lines[index] = line
            if not valid:
                break
        if valid and all(line is not None for line in lines):
            sources[file.path] = "\n".join(line or "" for line in lines)
    return sources


def _python_comment_lines(source: str) -> dict[int, str]:
    """Return Python comment tokens without matching marker text inside strings."""
    comments: dict[int, str] = {}
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    while True:
        try:
            token = next(tokens)
        except StopIteration:
            break
        except (IndentationError, SyntaxError, tokenize.TokenError):
            # Keep comments tokenized before malformed or truncated source.
            break
        if token.type == tokenize.COMMENT:
            comments[token.start[0]] = token.string
    return comments


def _module_name(path: str) -> str:
    name = path.removesuffix(".py").replace("/", ".")
    return name.removesuffix(".__init__")


def _python_flow_facts(result: AnalysisResult) -> tuple[list[ProfileFact], list[tuple[str, str]]]:
    """Extract route bindings and direct local calls without executing source."""
    sources = {
        path: text
        for path, text in _complete_python_sources(result).items()
        if _is_application_source(path)
    }
    trees: dict[str, ast.Module] = {}
    definitions: dict[str, dict[str, ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    modules: dict[str, list[str]] = defaultdict(list)
    for path, source in sources.items():
        try:
            tree = ast.parse(source, filename=path)
        except (SyntaxError, ValueError):
            continue
        trees[path] = tree
        modules[_module_name(path)].append(path)
        definitions[path] = {
            node.name: node
            for node in tree.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        }

    def resolve_module(name: str) -> str | None:
        exact = modules.get(name, [])
        if len(exact) == 1:
            return exact[0]
        suffix = [path for module, paths in modules.items() if module.endswith("." + name) for path in paths]
        return suffix[0] if len(set(suffix)) == 1 else None

    def imports_for(path: str, tree: ast.Module) -> tuple[dict[str, tuple[str, str, int]], dict[str, tuple[str, int]]]:
        module = _module_name(path)
        imported_functions: dict[str, tuple[str, str, int]] = {}
        imported_modules: dict[str, tuple[str, int]] = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                package = module.rpartition(".")[0]
                if node.level:
                    parent = package.split(".") if package else []
                    parent = parent[: max(0, len(parent) - node.level + 1)]
                    target_module = ".".join([*parent, *(node.module or "").split(".")]).strip(".")
                else:
                    target_module = node.module or ""
                for alias in node.names:
                    resolved = resolve_module(target_module)
                    target_name = alias.name
                    if resolved is None:
                        resolved = resolve_module(f"{target_module}.{target_name}".strip("."))
                        target_name = _module_name(resolved) if resolved else target_name
                    if resolved and target_name in definitions.get(resolved, {}):
                        imported_functions[alias.asname or alias.name] = (resolved, target_name, node.lineno)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    resolved = resolve_module(alias.name)
                    if resolved:
                        imported_modules[alias.asname or alias.name.split(".")[0]] = (resolved, node.lineno)
        return imported_functions, imported_modules

    imports_by_path = {path: imports_for(path, tree) for path, tree in trees.items()}

    facts: list[ProfileFact] = []
    edges: list[tuple[str, str]] = []
    for path, tree in trees.items():
        routes: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, ast.Call, str]] = []
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                    continue
                owner = decorator.func.value
                while isinstance(owner, ast.Attribute):
                    owner = owner.value
                if not isinstance(owner, ast.Name):
                    continue
                owner_name = owner.id.casefold()
                if owner_name not in {"app", "api", "router", "api_router", "blueprint", "bp", "application"} and not owner_name.endswith(("_app", "_api", "_router", "_bp", "_blueprint")):
                    continue
                method = _ROUTE_METHODS.get(decorator.func.attr.casefold())
                if decorator.func.attr.casefold() == "route":
                    methods = next((keyword.value for keyword in decorator.keywords if keyword.arg == "methods"), None)
                    if isinstance(methods, ast.List | ast.Tuple):
                        method = "/".join(
                            item.value.upper() for item in methods.elts
                            if isinstance(item, ast.Constant) and isinstance(item.value, str)
                        ) or "HTTP"
                    else:
                        method = "HTTP"
                if not method:
                    continue
                path_node = decorator.args[0] if decorator.args else None
                route_path = path_node.value if isinstance(path_node, ast.Constant) and isinstance(path_node.value, str) else "<dynamic path>"
                route_name = f"{method} {route_path}"
                location = f"{path}::{node.name}"
                statement = _safe_text(f"Static route binding: {route_name} -> {node.name} ({path}).")
                facts.append(ProfileFact(
                    category="relationship", statement=statement, basis="observed",
                    evidence=[_evidence(path, min(decorator.lineno, node.lineno), node.lineno)],
                ))
                routes.append((route_name, node, decorator, location))
                edges.append((route_name, location))

        # Follow bounded direct calls reachable from each declared route handler.
        for _, route_node, _, _ in routes:
            queue: list[tuple[str, str, ast.FunctionDef | ast.AsyncFunctionDef, int]] = [(path, route_node.name, route_node, 0)]
            visited: set[tuple[str, str]] = set()
            while queue and len(facts) < 180:
                caller_path, caller_name, caller_node, depth = queue.pop(0)
                if (caller_path, caller_name) in visited:
                    continue
                visited.add((caller_path, caller_name))
                imported_functions, imported_modules = imports_by_path[caller_path]
                calls: list[ast.Call] = []

                class Calls(ast.NodeVisitor):
                    def __init__(self, target, found_calls):
                        self.target = target
                        self.found_calls = found_calls

                    def visit_FunctionDef(self, node):
                        if node is self.target:
                            for child in node.body:
                                self.visit(child)

                    visit_AsyncFunctionDef = visit_FunctionDef

                    def visit_ClassDef(self, node):
                        return

                    def visit_Call(self, node):
                        self.found_calls.append(node)
                        self.generic_visit(node)

                Calls(caller_node, calls).visit(caller_node)
                for call in calls:
                    target_path: str | None = None
                    target_name: str | None = None
                    import_line: int | None = None
                    if isinstance(call.func, ast.Name):
                        if call.func.id in definitions.get(caller_path, {}):
                            target_path, target_name = caller_path, call.func.id
                        elif call.func.id in imported_functions:
                            target_path, target_name, import_line = imported_functions[call.func.id]
                    elif isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
                        imported = imported_modules.get(call.func.value.id)
                        if imported:
                            target_path, import_line = imported
                            target_name = call.func.attr
                    target_definition = definitions.get(target_path or "", {}).get(target_name or "")
                    if target_path is None or target_name is None or target_definition is None:
                        continue
                    if target_path == caller_path and target_name == caller_name:
                        continue
                    target_label = f"{target_path}::{target_name}"
                    caller_label = f"{caller_path}::{caller_name}"
                    statement = _safe_text(f"Static direct call: {caller_label} -> {target_label}.")
                    evidence = [_evidence(caller_path, call.lineno)]
                    if import_line:
                        evidence.append(_evidence(caller_path, import_line))
                    evidence.append(_evidence(target_path, target_definition.lineno))
                    facts.append(ProfileFact(category="relationship", statement=statement, basis="observed", evidence=evidence))
                    edges.append((caller_label, target_label))
                    if depth < 4 and (target_path, target_name) not in visited:
                        queue.append((target_path, target_name, target_definition, depth + 1))

    return facts, edges


def _frontend_call_sites(result: AnalysisResult, method: str) -> list[tuple[str, str, int, int]]:
    """Recover complete function nodes from contiguous saved JS/TS excerpts.

    A malformed or truncated outer file must not invalidate a complete nested
    function. Error-bearing functions and calls outside such nodes are ignored.
    """
    import tree_sitter_javascript
    import tree_sitter_typescript
    from tree_sitter import Language, Parser

    sites: list[tuple[str, str, int, int]] = []
    paths = {chunk.path for chunk in result.chunks if PurePosixPath(chunk.path).suffix in {".js", ".jsx", ".ts", ".tsx"}}
    for path in sorted(paths):
        if not _is_application_source(path):
            continue
        lines: dict[int, str] = {}
        conflicting = False
        for chunk in result.chunks:
            if chunk.path != path:
                continue
            for offset, line in enumerate(chunk.text.splitlines()):
                number = chunk.start_line + offset
                if number in lines and lines[number] != line:
                    conflicting = True
                lines[number] = line
        if conflicting or not lines or min(lines) != 1 or sorted(lines) != list(range(1, max(lines) + 1)):
            continue
        source = "\n".join(lines[number] for number in sorted(lines)).encode()
        grammar = (tree_sitter_typescript.language_tsx() if path.endswith(".tsx")
                   else tree_sitter_typescript.language_typescript() if path.endswith(".ts")
                   else tree_sitter_javascript.language())
        root = Parser(Language(grammar)).parse(source).root_node

        def visit(node, enclosing=None, source=source, path=path):
            if node.type == "function_declaration" and not node.has_error:
                enclosing = node
            if node.type == "call_expression" and not node.has_error and enclosing is not None:
                function = node.child_by_field_name("function")
                if function is not None and source[function.start_byte:function.end_byte].decode() == f"api.{method}":
                    name = enclosing.child_by_field_name("name")
                    if name is not None:
                        sites.append((path, name.text.decode(), enclosing.start_point.row + 1, node.start_point.row + 1))
            for child in node.named_children:
                # Do not attribute a nested malformed function to an outer one.
                visit(child, None if child.type == "function_declaration" and child.has_error else enclosing)

        visit(root)
    return list(dict.fromkeys(sites))


def _frontend_request_facts(
    result: AnalysisResult, python_facts: list[ProfileFact]
) -> list[ProfileFact]:
    """Match supported frontend API wrappers to exact Python route declarations."""
    client_sources = _complete_indexed_sources(result, {"javascript", "typescript"})
    client_pattern = re.compile(
        r"(?ms)^\s{0,8}(\w+)\s*:\s*\([^)]*\)\s*=>\s*request(?:<[^>]+>)?\(\s*"
        r"(?:`([^`]*)`|(['\"])(/[^'\"]*)\3)"
        r"(?:\s*,\s*\{\s*method:\s*(['\"])(GET|POST|PUT|PATCH|DELETE)\5)?"
    )

    route_bindings: list[tuple[str, str, str, ProfileFact]] = []
    for fact in python_facts:
        if fact.category != "relationship":
            continue
        route = re.match(r"^Static route binding: ((?:GET|POST|PUT|PATCH|DELETE) .+?) -> (\w+) \((.+)\)\.$", fact.statement)
        if route:
            route_bindings.append((*route.groups(), fact))

    matches: list[ProfileFact] = []
    for client_path, source in client_sources.items():
        if not _is_application_source(client_path):
            continue
        prefix = re.search(r"\bconst\s+API\s*=\s*(['\"])(/[^'\"]*)\1", source)
        transport = re.search(r"fetch\s*\(\s*`\$\{API\}\$\{path\}`", source)
        if not prefix or not transport:
            continue
        for method_match in client_pattern.finditer(source):
            api_method, template_path, _, literal_path, _, explicit_method = method_match.groups()
            relative_path = template_path if template_path is not None else literal_path
            if not relative_path.startswith("/"):
                continue
            http_method = explicit_method or "GET"
            api_path = _normalize_api_route_path(prefix.group(2).rstrip("/") + relative_path)
            route_match = next((
                (route_name, handler, route_path, fact)
                for route_name, handler, route_path, fact in route_bindings
                if route_name.split(" ", 1)[0] == http_method
                and _normalize_api_route_path(route_name.split(" ", 1)[1]) == api_path
            ), None)
            if route_match is None:
                continue
            route_name, route_handler, backend_path, route_fact = route_match
            client_line = source.count("\n", 0, method_match.start()) + 1
            method_end_line = source.count("\n", 0, method_match.end()) + 1
            api_base_line = source.count("\n", 0, prefix.start()) + 1
            transport_line = source.count("\n", 0, transport.start()) + 1
            for caller_path, caller_name, caller_start, caller_line in _frontend_call_sites(result, api_method):
                statement = (
                    f"Static frontend request binding: {caller_path}::{caller_name} "
                    f"-> api.{api_method} ({route_name}) -> {backend_path}::{route_handler}."
                )
                refs = [
                    _evidence(caller_path, caller_start, caller_line),
                    _evidence(client_path, client_line, method_end_line),
                    _evidence(client_path, api_base_line),
                    _evidence(client_path, transport_line),
                    *route_fact.evidence,
                ]
                matches.append(ProfileFact(
                    category="relationship", statement=statement, basis="observed",
                    evidence=_valid_references(result, refs),
                ))
    return matches


def _features_from_route_calls(flow_facts: list[ProfileFact]) -> list[ProfileFact]:
    """Describe API operations only when source shows a route and a local call."""
    routes: list[tuple[str, str, str, ProfileFact]] = []
    calls: list[tuple[str, str, ProfileFact]] = []
    for fact in flow_facts:
        route = re.match(r"^Static route binding: ((?:GET|POST|PUT|PATCH|DELETE) .+?) -> (\w+) \((.+)\)\.$", fact.statement)
        call = re.match(r"^Static direct call: (.+?) -> (.+?)\.$", fact.statement)
        if route and _is_application_source(route.group(3)):
            routes.append((*route.groups(), fact))
        elif call:
            calls.append((*call.groups(), fact))
    features: list[ProfileFact] = []
    for route_name, handler, path, route_fact in routes:
        handler_node = f"{path}::{handler}"
        direct = [fact for caller, target, fact in calls if caller == handler_node]
        if not direct:
            continue
        calls_by_name = []
        for call in direct[:4]:
            target = re.match(r"^Static direct call: .+? -> (.+?)\.$", call.statement)
            if target:
                calls_by_name.append(target.group(1).split("::")[-1])
        if not calls_by_name:
            continue
        call_text = ", ".join(dict.fromkeys(calls_by_name))
        features.append(ProfileFact(
            category="feature",
            statement=f"Static source links {route_name} to {handler}, which directly calls {call_text}.",
            basis="observed",
            evidence=list({
                (reference.path, reference.start_line, reference.end_line): reference
                for fact in [route_fact, *direct[:4]]
                for reference in fact.evidence
            }.values()),
        ))
    return features[:8]


def _navigation_features(result: AnalysisResult) -> list[ProfileFact]:
    """Describe literal JSX navigation without treating it as business behavior."""
    import tree_sitter_javascript
    import tree_sitter_typescript
    from tree_sitter import Language, Parser

    features: list[ProfileFact] = []
    for path, text in _complete_indexed_sources(result, {"javascript", "typescript"}).items():
        if not _is_application_source(path):
            continue
        grammar = (tree_sitter_typescript.language_tsx() if path.endswith(".tsx")
                   else tree_sitter_typescript.language_typescript() if path.endswith(".ts")
                   else tree_sitter_javascript.language())
        root = Parser(Language(grammar)).parse(text.encode()).root_node
        if root.has_error:
            continue
        pending = [root]
        visited = 0
        while pending and visited < 5000 and len(features) < 8:
            node = pending.pop()
            visited += 1
            pending.extend(reversed(node.named_children))
            name = node.child_by_field_name("name")
            if node.type != "jsx_self_closing_element" or name is None or name.text != b"Route":
                continue
            snippet = node.text.decode()
            route = re.search(r"\bpath\s*=\s*(['\"])(/[^'\"]*)\1", snippet)
            component = re.search(r"\belement\s*=\s*\{\s*<([A-Z]\w*)\b", snippet)
            if not route or not component or re.match(r"Mock|Test|Fixture|Demo", component.group(1)):
                continue
            features.append(ProfileFact(
                category="feature", basis="observed",
                statement=_safe_text(f"Client navigation maps {route.group(2)} to {component.group(1)}. This establishes a navigation capability only; the component's business behavior is not verified."),
                evidence=[_evidence(path, node.start_point.row + 1, node.end_point.row + 1)],
            ))
    return features


def build_profile(result: AnalysisResult) -> ProjectProfile:
    """Describe only facts supported by stored files, symbols, or tool output."""
    facts: list[ProfileFact] = []
    by_path: dict[str, list] = defaultdict(list)
    for symbol in result.symbols:
        by_path[symbol.path].append(symbol)
    file_map = {file.path: file for file in result.files}
    docs = [f for f in result.files if any(
        token in f.path.casefold().split("/")[-1].split(".")[0] for token in _DOCS
    )]
    python_comment_lines: dict[str, dict[int, str]] = {}
    complete_python = _complete_python_sources(result)
    for path, source in complete_python.items():
        python_comment_lines[path] = _python_comment_lines(source)
    for chunk in result.chunks:
        if chunk.language.casefold() != "python" or chunk.path in complete_python:
            continue
        local_comments = _python_comment_lines(chunk.text)
        if local_comments:
            python_comment_lines.setdefault(chunk.path, {}).update(
                {
                    chunk.start_line + line_number - 1: comment
                    for line_number, comment in local_comments.items()
                }
            )

    purpose = _purpose_fact(result, [
        doc for doc in docs
        if PurePosixPath(doc.path).name.casefold().split(".", 1)[0] != "contributing"
    ])
    if purpose:
        facts.append(purpose)

    if result.languages:
        summary = ", ".join(f"{name} ({count} files)" for name, count in sorted(result.languages.items(), key=lambda x: -x[1])[:8])
        facts.append(ProfileFact(category="stack", statement=f"Detected languages: {summary}.", basis="observed"))
    for f in result.files:
        basename = f.path.rsplit("/", 1)[-1].casefold()
        if basename in _MANIFESTS:
            chunks = [c for c in result.chunks if c.path == f.path]
            if chunks:
                facts.append(ProfileFact(category="stack", statement=f"Dependency/configuration manifest: {f.path}.", basis="observed",
                    evidence=[_evidence(f.path, chunks[0].start_line, chunks[0].end_line)]))
                dependencies = _manifest_dependencies(f.path, "\n".join(c.text for c in chunks))
                for dependency in dependencies[:30]:
                    facts.append(ProfileFact(category="stack", statement=f"Declared dependency: {_safe_text(dependency)}.", basis="observed",
                        evidence=[_evidence(f.path, chunks[0].start_line, chunks[-1].end_line)]))
        lower = f.path.casefold()
        if (any(part in lower.split("/") for part in ("test", "tests", "__tests__"))
                or basename.startswith("test_") or re.search(r"\.(?:test|spec)\.[^.]+$", basename)):
            facts.append(ProfileFact(category="testing", statement=f"Test-related file detected: {f.path}.", basis="observed",
                evidence=[_evidence(f.path, 1, f.line_count or 1)]))
        if basename in {"dockerfile", "docker-compose.yml", "compose.yml"}:
            facts.append(ProfileFact(category="deployment", statement=f"Deployment/container configuration detected: {f.path}.", basis="observed",
                evidence=[_evidence(f.path, 1, f.line_count or 1)]))
        if ".github/workflows/" in lower:
            facts.append(ProfileFact(category="ci", statement=f"CI workflow detected: {f.path}.", basis="observed",
                evidence=[_evidence(f.path, 1, f.line_count or 1)]))

    entry_patterns = re.compile(r"(^|/)(main|app|server|index|cli|manage|wsgi|asgi|__main__)\.(py|js|jsx|ts|tsx)$", re.I)
    for f in result.files:
        if entry_patterns.search(f.path):
            syms = by_path.get(f.path, [])
            end = max((s.end_line for s in syms), default=f.line_count or 1)
            facts.append(ProfileFact(category="entry_point", statement=f"Conventional entry-point file detected: {f.path}.", basis="inferred",
                evidence=[_evidence(f.path, 1, end)]))

    for path, syms in by_path.items():
        definitions = [s for s in syms if s.kind in {"class", "function", "method"}]
        if definitions:
            names = ", ".join(s.name for s in definitions[:8])
            facts.append(ProfileFact(category="module", statement=f"{path} defines {names}{'…' if len(definitions)>8 else ''}.", basis="observed",
                evidence=[_evidence(path, min(s.start_line for s in definitions), max(s.end_line for s in definitions))]))

    for chunk in result.chunks:
        lower_path = chunk.path.casefold()
        lines = chunk.text.splitlines()
        suffix = PurePosixPath(lower_path).suffix
        is_frontend = suffix in {".js", ".jsx", ".ts", ".tsx"}
        readme_heading: str | None = None
        for offset, line in enumerate(lines):
            line_number = chunk.start_line + offset
            stripped = line.strip()
            application_source = _is_application_source(chunk.path)
            if application_source and re.search(r"@(?:app|router)\.(?:get|post|put|patch|delete|api_route)\s*\(|\b(?:router|app)\.(?:get|post|put|patch|delete)\s*\(", stripped):
                facts.append(ProfileFact(category="api", statement=f"HTTP route declaration detected in {chunk.path}.", basis="observed",
                    evidence=[_evidence(chunk.path, line_number)]))
            elif application_source and is_frontend and re.search(r"<Route\b[^>]*\bpath\s*=|\bpath\s*:\s*['\"]/?[A-Za-z]", stripped):
                facts.append(ProfileFact(category="api", statement=f"Client-side route declaration detected in {chunk.path}; this identifies navigation structure, not a product capability by itself.", basis="observed",
                    evidence=[_evidence(chunk.path, line_number)]))
            if application_source and re.search(r"\bfetch\s*\(|\baxios(?:\.[A-Za-z]+)?\s*\(|\b(?:requests|httpx)\.(?:get|post|put|patch|delete)\s*\(|\bclient\.(?:get|post|put|patch|delete)\s*\(", stripped, re.I):
                facts.append(ProfileFact(category="api", statement=f"Outbound HTTP/API call pattern detected in {chunk.path}.", basis="observed",
                    evidence=[_evidence(chunk.path, line_number)]))
            model_match = re.search(
                r"\bclass\s+([A-Za-z_]\w*)\s*(?:\(([^)]*(?:BaseModel|Base|Model|DeclarativeBase|Document)[^)]*)\)|extends\s+(?:BaseModel|Base|Model|DeclarativeBase|Document))",
                stripped,
            )
            if model_match:
                facts.append(ProfileFact(category="data", statement=f"Data model class detected: {model_match.group(1)} in {chunk.path}.", basis="observed",
                    evidence=[_evidence(chunk.path, line_number)]))
            if suffix in {".ts", ".tsx", ".js", ".jsx"}:
                typed_model = re.search(r"\b(?:interface|type)\s+([A-Za-z_]\w*(?:Model|Schema|Record|Entity))\b", stripped)
                if typed_model:
                    facts.append(ProfileFact(category="data", statement=f"Data-shaped type declaration detected: {typed_model.group(1)} in {chunk.path}.", basis="observed",
                        evidence=[_evidence(chunk.path, line_number)]))
            marker_source = (
                python_comment_lines.get(chunk.path, {}).get(line_number, "")
                if chunk.language.casefold() == "python"
                else stripped
            )
            marker = re.search(r"\b(TODO|FIXME|XXX)\b\s*[:\-]?\s*(.*)", marker_source, re.I)
            if marker:
                detail = marker.group(2).strip()[:120]
                suffix_text = f": {_safe_text(detail)}" if detail else ""
                facts.append(ProfileFact(category="limitation", statement=f"Incomplete-work marker {marker.group(1).upper()} detected in {chunk.path}{suffix_text}.", basis="observed",
                    evidence=[_evidence(chunk.path, line_number)]))
            if lower_path.rsplit("/", 1)[-1].startswith("readme"):
                heading_match = re.match(r"^\s{0,3}#{1,6}\s+(.+)$", line)
                if heading_match:
                    readme_heading = heading_match.group(1).strip()
                elif readme_heading and re.search(r"feature|capabilit|workflow|what it does", readme_heading, re.I):
                    bullet = re.match(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)(.{12,})$", line)
                    if bullet:
                        facts.append(ProfileFact(category="feature", statement=f"Documentation lists this capability: {_safe_text(bullet.group(1).strip()[:220])}", basis="documented",
                            evidence=[_evidence(chunk.path, line_number)]))
            if re.search(r"\b(?:from|import)\s+(?:sqlalchemy|psycopg|sqlite3|prisma|mongoose|typeorm|knex)\b|\b(?:create_engine|mongoose\.connect|PrismaClient)\b", stripped, re.I):
                facts.append(ProfileFact(category="data", statement=f"Database-related dependency or connection reference detected in {chunk.path}.", basis="observed",
                    evidence=[_evidence(chunk.path, line_number)]))
            if re.search(r"\b(?:password_context|bcrypt|argon2|verify_password|csrf|escape|httpOnly|httponly|rate_limit|Depends\(.*get_current_user)\b", stripped, re.I):
                facts.append(ProfileFact(category="security", statement=f"Security-related code construct detected in {chunk.path}; this does not establish that the control is complete or correctly configured.", basis="observed",
                    evidence=[_evidence(chunk.path, line_number)]))
            if lower_path.rsplit("/", 1)[-1].startswith("readme") and re.match(r"^\s{0,3}#{1,4}\s+", line):
                heading = re.sub(r"^\s{0,3}#{1,4}\s+", "", line).strip()
                if re.search(r"feature|capabilit|workflow|what it does", heading, re.I):
                    facts.append(ProfileFact(category="feature", statement=f"Documentation has a feature section titled “{heading[:120]}”. Specific behavior should be checked against implementation evidence.", basis="documented",
                        evidence=[_evidence(chunk.path, line_number)]))

    # Route bindings and direct Python calls are traced only from complete, parsable files.
    python_flow_facts, python_flow_edges = _python_flow_facts(result)
    facts.extend(python_flow_facts)
    facts.extend(_frontend_request_facts(result, python_flow_facts))
    facts.extend(_features_from_route_calls(python_flow_facts))
    facts.extend(_navigation_features(result))

    # Module relationships are reported only when a stored import names a known file/module.
    known = {p.rsplit(".", 1)[0].replace("/", ".") for p in file_map}
    edges: list[tuple[str, str]] = list(python_flow_edges)
    for symbol in result.symbols:
        if symbol.kind != "import":
            continue
        target = symbol.name.replace("\\", "/").removesuffix(".py")
        if target.startswith(("./", "../")):
            parent = PurePosixPath(symbol.path).parent
            target_path = str((parent / target).as_posix())
            parts = []
            for part in target_path.split("/"):
                if part == "..":
                    if parts:
                        parts.pop()
                elif part != ".":
                    parts.append(part)
            target = ".".join(parts)
        else:
            target = target.replace("/", ".")
        match = next((m for m in known if target == m or target.endswith("." + m) or m.endswith("." + target)), None)
        if match:
            source = symbol.path.rsplit(".", 1)[0].replace("/", ".")
            facts.append(ProfileFact(category="relationship", statement=f"{source} imports {match}.", basis="observed",
                evidence=[_evidence(symbol.path, symbol.start_line, symbol.end_line)]))
            edges.append((source, match))

    for finding in result.findings[:200]:
        facts.append(ProfileFact(category="security" if finding.source.casefold() == "bandit" else "limitation",
            statement=f"{finding.source} reported {finding.rule_id}: {finding.title} ({finding.severity}).",
            basis="tool_report", evidence=[_evidence(finding.path, finding.line or 1, finding.end_line or finding.line or 1)]))
    for path, coverage in result.analysis_coverage.items():
        facts.append(ProfileFact(category="limitation", statement=f"Analysis coverage: {path}: {coverage}", basis="tool_report"))

    diagram = None
    if edges:
        labels = sorted({name for edge in edges for name in edge})[:18]
        ids = {name: f"m{i}" for i, name in enumerate(labels)}
        def safe(value: str) -> str:
            return re.sub(r"[^A-Za-z0-9_.-]", "_", value)[:80]

        rows = ["graph TD"] + [f"  {ids[a]}[\"{safe(a)}\"] --> {ids[b]}[\"{safe(b)}\"]" for a, b in edges[:30] if a in ids and b in ids]
        diagram = "\n".join(rows)
    validated_facts = []
    for fact in facts[:500]:
        references = _valid_references(result, fact.evidence)
        if fact.evidence and not references:
            continue
        validated_facts.append(fact.model_copy(update={"evidence": references}))
    return ProjectProfile(version=3, facts=validated_facts, architecture_diagram=diagram)


def _recommendation_flow_context(
    result: AnalysisResult, finding: Finding, facts: list[ProfileFact]
) -> tuple[str, list[ProfileEvidence]]:
    """Attach a bounded, validated route/caller chain when the finding is inside a symbol."""
    if finding.line is None:
        return "", []
    file_map = {item.path: item for item in result.files}
    source_file = file_map.get(finding.path)
    if source_file is None or source_file.line_count is None or not 1 <= finding.line <= source_file.line_count:
        return "", []
    containing = [
        symbol for symbol in result.symbols
        if symbol.path == finding.path
        and symbol.kind in {"function", "method"}
        and 1 <= symbol.start_line <= finding.line <= symbol.end_line <= source_file.line_count
    ]
    if not containing:
        return "", []
    symbol = min(containing, key=lambda item: item.end_line - item.start_line)
    current = f"{symbol.path}::{symbol.name}"
    calls_by_target: dict[str, list[ProfileFact]] = defaultdict(list)
    routes_by_handler: dict[str, list[ProfileFact]] = defaultdict(list)
    call_pattern = re.compile(r"^Static direct call: (.+?) -> (.+?)\.$")
    route_pattern = re.compile(r"^Static route binding: (.+?) -> (\w+) \((.+)\)\.$")
    for fact in facts:
        if fact.category != "relationship" or not fact.evidence:
            continue
        evidence = _valid_references(result, fact.evidence)
        if not evidence:
            continue
        call_match = call_pattern.match(fact.statement)
        if call_match:
            if not relationship_evidence_matches(fact, evidence, result):
                continue
            source, target = call_match.groups()
            calls_by_target[target].append(fact.model_copy(update={"evidence": evidence}))
            continue
        route_match = route_pattern.match(fact.statement)
        if route_match:
            if not relationship_evidence_matches(fact, evidence, result):
                continue
            _, handler, path = route_match.groups()
            routes_by_handler[f"{path}::{handler}"].append(fact.model_copy(update={"evidence": evidence}))

    queue: list[tuple[str, int]] = [(current, 0)]
    visited = {current}
    related: list[ProfileFact] = []
    refs: list[ProfileEvidence] = []
    seen_refs: set[tuple[str, int, int]] = set()
    while queue and len(related) < 12:
        target, depth = queue.pop(0)
        for fact in routes_by_handler.get(target, []):
            related.append(fact)
            for reference in fact.evidence:
                key = reference.path, reference.start_line, reference.end_line
                if key not in seen_refs:
                    seen_refs.add(key)
                    refs.append(reference)
        for fact in calls_by_target.get(target, []):
            related.append(fact)
            match = call_pattern.match(fact.statement)
            if match:
                caller, _ = match.groups()
                for reference in fact.evidence:
                    key = reference.path, reference.start_line, reference.end_line
                    if key not in seen_refs:
                        seen_refs.add(key)
                        refs.append(reference)
                if depth < 4 and caller not in visited:
                    visited.add(caller)
                    queue.append((caller, depth + 1))
            if len(related) >= 12:
                break

    if not related:
        return "", []
    chain = "; ".join(fact.statement.rstrip(".") for fact in related[:8])
    context = (
        f"The finding is within {current}. Related extracted source links are: {chain}. "
        "Review these callers/routes when changing this code; static relationships do not establish runtime reachability."
    )
    return context, refs


def build_recommendations(result: AnalysisResult) -> list[ImprovementRecommendation]:
    """Produce deduplicated, snapshot-grounded review suggestions."""
    recommendations_by_key: dict[tuple[object, ...], ImprovementRecommendation] = {}
    profile_facts = result.project_profile.facts if result.project_profile.version else build_profile(result).facts
    for finding in result.findings[:100]:
        if finding.line is None:
            continue
        bandit = finding.source.casefold() in {"bandit", "repoguardjs"} or finding.rule_id.upper().startswith("B")
        rule_id = finding.rule_id.upper()
        severity = finding.severity.casefold()
        priority = "P1" if severity in {"high", "error", "critical"} else "P2" if severity in {"medium", "warning"} else "P3"
        evidence = _valid_references(result, [_evidence(finding.path, finding.line, finding.end_line or finding.line)])
        if not evidence:
            continue
        flow_context, flow_evidence = _recommendation_flow_context(result, finding, profile_facts)
        evidence = _valid_references(result, [*evidence, *flow_evidence])
        test_area = any(
            part.casefold() in {"test", "tests", "__tests__", "fixture", "fixtures"}
            for part in finding.path.replace("\\", "/").split("/")
        ) or any(part.casefold() in {"demo_repository", "sample_repository", "mocks", "__mocks__"}
                 for part in finding.path.replace("\\", "/").split("/"))
        if rule_id == "B101" and test_area and severity in {"low", "info", "informational"}:
            # Python assert statements are ordinary test assertions in these
            # locations; keep the scanner record, but don't promote it to a fix.
            continue
        context = " This location is in test or fixture code, so review whether it represents shipped behavior before treating it as a production issue." if test_area else ""
        title = f"Review {finding.rule_id} scanner match"
        problem = (
            f"{finding.source} reported {finding.rule_id} at {finding.path}:{finding.line}; "
            "the source context must be reviewed before treating it as a defect."
        )
        sql_context = None
        if rule_id == "B608":
            sql_source = _complete_python_sources(result).get(finding.path)
            if sql_source:
                sql_context = _bounded_vector_sql_context(sql_source, finding.path)
        if rule_id == "B608":
            title = "Review SQL string construction"
            problem = (
                f"Bandit reported {finding.rule_id} at {finding.path}:{finding.line}: matched SQL construction; "
                "the match does not establish that untrusted input reaches the constructed statement."
            )
            why = (
                sql_context[0]
                if sql_context
                else "If an untrusted value is interpolated into SQL, it can change query meaning. The scanner match alone does not prove such a data path."
            )
            change = "Trace each interpolated expression to its source. Keep variable values bound as parameters; if an identifier is dynamic, constrain it to a generated, validated name or a fixed allowlist."
            verification = "Add a focused test showing untrusted values are passed as bound parameters and invalid identifiers are rejected; rerun Bandit B608 and the relevant database tests."
            if sql_context:
                evidence = _valid_references(result, [*evidence, *sql_context[1]])
        elif finding.source == "RepoGuardJS":
            from app.services.javascript_scanner import RULES
            why = "This AST rule identifies a potentially unsafe operation; input trust, sanitization and runtime reachability require manual review."
            change = RULES.get(rule_id, "Review the cited operation and its input sources.")
            verification = "Add safe and unsafe input regression cases for the relevant behavior, rerun the trusted RepoGuardJS scan, and inspect the cited range."
        elif rule_id == "B603":
            title = "Review subprocess arguments"
            problem = f"Bandit {finding.rule_id} flagged a process-launch call at {finding.path}:{finding.line}; command safety depends on the executable and argument sources."
            why = "Subprocess use is not automatically command injection. Review whether the executable is fixed, shell invocation is disabled, and any variable arguments are constrained."
            change = "Prefer a fixed executable with an argument array and shell=False; validate any value that can influence the arguments."
            verification = "Add a test for rejected or safely encoded variable arguments, then rerun Bandit B603 and the relevant process-wrapper tests."
        elif rule_id == "B101":
            title = "Review assert use outside tests"
            problem = f"Bandit {finding.rule_id} found an assert statement at {finding.path}:{finding.line}."
            why = "Python can remove assert statements under optimization. This matters if the assertion is intended to enforce a production security or correctness condition; the scanner does not establish that role."
            change = "If this assertion guards production input or an invariant, replace it with an explicit condition and exception; retain normal assertions in tests."
            verification = "Run the relevant tests and verify the production guard still executes with Python optimization enabled; rerun Bandit B101."
        else:
            why = (
                f"{finding.source} flagged a pattern that may warrant security review; the scanner result alone does not confirm an exploitable vulnerability.{context}"
                if bandit else
                f"This {finding.source} report identifies a code-quality or correctness pattern to review; it is not by itself proof of a runtime defect.{context}"
            )
            change = f"Inspect the cited code against {finding.rule_id} guidance and apply the suggested correction only if it preserves the intended behavior."
            verification = f"Rerun {finding.source} rule {finding.rule_id} on the changed file and run the relevant tests; review the resulting source location."
        recommendation = ImprovementRecommendation(
            priority=priority,
            category="potential_risk" if bandit else "best_practice",
            title=title,
            problem=problem,
            why_it_matters=why + context + (f" {flow_context}" if flow_context else ""),
            recommended_change=change,
            verification=verification,
            evidence=evidence,
        )
        key = (
            recommendation.priority, recommendation.category, recommendation.title.casefold(),
            recommendation.problem.casefold(),
            tuple((item.path, item.start_line, item.end_line) for item in recommendation.evidence),
        )
        recommendations_by_key.setdefault(key, recommendation)

    for language, status in result.analysis_coverage.items():
        if status in {"not_analyzed", "partially_analyzed"}:
            source = next((
                file for file in result.files
                if file.language.casefold() == language.casefold()
                and file.line_count is not None and file.line_count > 0
                and _valid_references(result, [_evidence(file.path, 1, 1)])
            ), None)
            if source is None:
                continue
            recommendation = ImprovementRecommendation(
                priority="P2",
                category="missing_capability",
                title=f"Extend static analysis coverage for {language}",
                problem=f"The saved analysis reports {language} as {status.replace('_', ' ')}.",
                why_it_matters="Findings cannot be interpreted as a clean bill of health for language content that was not scanned.",
                recommended_change=f"Add a suitable non-executing static analyzer for {language} and normalize its output.",
                verification="Add a controlled fixture with a known rule result and confirm the analyzer reports its exact file and line.",
                evidence=[_evidence(source.path, 1, 1)],
            )
            key = (
                recommendation.priority, recommendation.category, recommendation.title.casefold(),
                recommendation.problem.casefold(),
                tuple((item.path, item.start_line, item.end_line) for item in recommendation.evidence),
            )
            recommendations_by_key.setdefault(key, recommendation)

    category_rank = {"potential_risk": 0, "confirmed_defect": 0, "missing_capability": 1, "best_practice": 2}
    recommendations = sorted(
        recommendations_by_key.values(),
        key=lambda item: (item.priority, category_rank[item.category], item.title.casefold(), item.evidence[0].path.casefold()),
    )
    return recommendations[:100]


def _bounded_vector_sql_context(
    source: str, path: str
) -> tuple[str, list[ProfileEvidence]] | None:
    """Recognize the repository's bounded vector-table identifier and bind use."""
    lines = source.splitlines()
    text = "\n".join(lines)
    start = next((i for i, line in enumerate(lines) if re.match(r"\s*def _vector_table\s*\(", line)), None)
    if start is None:
        return None
    end = next((
        i for i in range(start + 1, len(lines))
        if lines[i].strip() and not lines[i].startswith((" ", "\t"))
    ), len(lines))
    helper = "\n".join(lines[start:end])
    if not (
        re.search(r"1\s*<=\s*dimensions\s*<=\s*4096", helper)
        and re.search(r"repoguard_chunk_vectors_\{dimensions\}", helper)
        and re.search(r":[a-zA-Z_]\w*", text)
        and "connection.execute(" in text
    ):
        return None
    explanation = (
        "The indexed source shows this repository generating the table identifier from a dimensions value guarded to 1–4096, "
        "while SQL values use named bind placeholders. This is evidence about the observed pattern only; it does not establish "
        "all callers supply trusted dimensions or prove runtime safety."
    )
    return explanation, [_evidence(path, start + 1, max(start + 1, end))]


def enrich_analysis(result: AnalysisResult) -> AnalysisResult:
    profiled = result.model_copy(update={"project_profile": build_profile(result)})
    return profiled.model_copy(update={"recommendations": build_recommendations(profiled)})
