"""Trusted, conservative AST checks. Never loads repository configuration or code."""

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Parser

from app.schemas import Finding

RULES = {
    "RGA-JS-001": "Potential dynamic code execution; review input trust and replace eval/Function with explicit parsing or dispatch.",
    "RGA-JS-002": "Potential unsafe HTML insertion; review sanitization and prefer textContent or escaped rendering.",
    "RGA-JS-003": "Potential dynamic shell command; review input trust and prefer execFile with explicit arguments and no shell.",
}


def scan_javascript(files):
    findings = []
    coverage = {}
    for language, suffixes in (("JavaScript", (".js", ".jsx")), ("TypeScript", (".ts", ".tsx"))):
        sources = [(p, t) for p, t in files if p.endswith(suffixes)]
        parsed = 0
        limited = False
        for path, text in sources[:100]:
            if len(findings) >= 5000:
                limited = True
                break
            grammar = (
                tree_sitter_typescript.language_tsx()
                if path.endswith(".tsx")
                else tree_sitter_typescript.language_typescript()
                if path.endswith(".ts")
                else tree_sitter_javascript.language()
            )
            root = Parser(Language(grammar)).parse(text.encode("utf-8")).root_node
            if root.has_error:
                continue  # No findings inferred from a recovered/incomplete parse.
            parsed += 1
            stack = [root]
            nodes = []
            while stack:
                node = stack.pop()
                nodes.append(node)
                stack.extend(reversed(node.named_children))
            # Only explicit ES module named imports from the Node builtin are bound.
            shell = set()
            for node in nodes:
                if node.type != "import_statement":
                    continue
                src = node.child_by_field_name("source")
                if src is None or src.text.decode().strip("\"'") not in {
                    "child_process",
                    "node:child_process",
                }:
                    continue
                import_nodes = list(node.named_children)
                while import_nodes:
                    child = import_nodes.pop()
                    import_nodes.extend(child.named_children)
                    if child.type != "import_specifier":
                        continue
                    name = child.child_by_field_name("name")
                    alias = child.child_by_field_name("alias") or name
                    if name is not None and name.text in {b"exec", b"execSync"}:
                        shell.add(alias.text.decode())
            for node in nodes:
                if len(findings) >= 5000:
                    limited = True
                    break
                rule = None
                if node.type in {"call_expression", "new_expression"}:
                    callee = node.child_by_field_name("function") or node.child_by_field_name(
                        "constructor"
                    )
                    args = node.child_by_field_name("arguments")
                    first = (
                        args.named_children[0] if args is not None and args.named_children else None
                    )
                    if callee is not None and callee.type == "identifier":
                        name = callee.text.decode()
                        if name in {"eval", "Function"}:
                            rule = "RGA-JS-001"
                        elif name in shell and first is not None and first.type != "string":
                            rule = "RGA-JS-003"
                elif node.type == "assignment_expression":
                    left, right = (
                        node.child_by_field_name("left"),
                        node.child_by_field_name("right"),
                    )
                    if left is not None and left.type == "member_expression" and right is not None:
                        prop = left.child_by_field_name("property")
                        if (
                            prop is not None
                            and prop.text in {b"innerHTML", b"outerHTML"}
                            and right.type != "string"
                        ):
                            rule = "RGA-JS-002"
                if rule:
                    findings.append(
                        Finding(
                            path=path,
                            line=node.start_point.row + 1,
                            end_line=node.end_point.row + 1,
                            severity="medium",
                            rule_id=rule,
                            source="RepoGuardJS",
                            title=RULES[rule].split(";")[0],
                            message=RULES[rule],
                            evidence="",
                            status="potential_risk",
                        )
                    )
        coverage[language] = (
            "no_supported_files"
            if not sources
            else "analyzed_limited_rules"
            if parsed == len(sources) and not limited
            else "partially_analyzed"
        )
    unique = {(f.path, f.line, f.end_line, f.rule_id, f.source): f for f in findings}
    return list(unique.values()), coverage
