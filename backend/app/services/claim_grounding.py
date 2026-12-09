"""Conservative structural grounding, not an automated semantic entailment judge."""

import re
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from app.schemas import AnalysisResult, Chunk
from app.services.reporting import build_intelligence_report, source_range_is_indexed


class ClaimRelationship(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_node: str = Field(max_length=500)
    target_node: str = Field(max_length=500)
    relationship: Literal["route_binding", "direct_call", "frontend_api", "import"]


class GeneratedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=1600)
    type: Literal["source_fact", "inference"]
    citations: list[StrictInt] = Field(min_length=1, max_length=10)
    limitation: str = Field(default="", max_length=500)
    symbols: list[str] = Field(default_factory=list, max_length=12)
    relationships: list[ClaimRelationship] = Field(default_factory=list, max_length=4)


class ClaimResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claims: list[GeneratedClaim] = Field(min_length=1, max_length=12)


def definitions(analysis: AnalysisResult) -> dict[str, list[tuple[str, int]]]:
    """Only declarations actually present in stored source, not import mentions."""
    found: dict[str, set[tuple[str, int]]] = {}
    for chunk in analysis.chunks:
        for line, text in enumerate(chunk.text.splitlines(), chunk.start_line):
            match = re.match(r"\s*(?:(?:export|default|async)\s+)*(?:def|class|function)\s+(\w+)", text)
            arrow = re.match(r"\s*(?:export\s+)?(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>", text)
            match = match or arrow
            if match:
                found.setdefault(match.group(1), set()).add((chunk.path, line))
    return {name:sorted(locations) for name,locations in found.items()}


def _covers(refs, path, start, end):
    covered = set()
    for ref in refs:
        if ref["path"] == path:
            covered.update(range(max(start,ref["start_line"]), min(end,ref["end_line"]) + 1))
    return len(covered) == end - start + 1


def _claim_reasons(claim, refs, analysis, declared, graph):
    reasons = []
    if not claim.text.strip():
        reasons.append("empty_claim")
    inspected_text = claim.text + " " + claim.limitation
    names = set(claim.symbols)
    names.update(name for name in declared if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", inspected_text))
    # Catch obvious invented class/function references even when omitted from metadata.
    names.update(re.findall(r"\b[A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9_]*)+\b", inspected_text))
    names.update(re.findall(r"`([A-Za-z_]\w*)\(\)`", inspected_text))
    brand = re.sub(r"[^a-z0-9]", "", analysis.name.casefold())
    names = {name for name in names if re.sub(r"[^a-z0-9]", "", name.casefold()) != brand}
    for name in sorted(names):
        if not any(_covers(refs,path,line,line) for path,line in declared.get(name, [])):
            reasons.append(f"definition_not_cited:{name}")
    routes = re.findall(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[\w/{}/.:-]+)", claim.text)
    routes += [(None,path) for path in re.findall(r"`(/[\w/{}/.:-]+)`", claim.text)]
    for method,route in routes:
        route = route.rstrip(".:")
        snippets = []
        for chunk in analysis.chunks:
            lines = chunk.text.splitlines()
            snippets.extend(text for line,text in enumerate(lines,chunk.start_line)
                            if _covers(refs,chunk.path,line,line))
        declaration = (r"(?:@?[\w.]+\." + (method.casefold() if method else r"\w+") + r"\("
                       + ("" if method else r"|\bpath\s*=") + r")\s*['\"]" + re.escape(route) + r"['\"]")
        if not any(re.search(declaration, text)
                   for text in snippets):
            reasons.append("route_declaration_not_cited")
    if re.search(r"\b(calls|invokes|routes to|imports|delegates to)\b", inspected_text) and not claim.relationships:
        reasons.append("relationship_not_declared")
    if claim.relationships and re.search(r"\b(runtime|deployed|production)\b", claim.text) and claim.type != "inference":
        reasons.append("static_graph_does_not_prove_runtime")
    for relation in claim.relationships:
        matches = [edge for edge in graph if edge.source_node == relation.source_node
                   and edge.target_node == relation.target_node and edge.relationship == relation.relationship]
        if not any(edge.evidence and all(_covers(refs,e.path,e.start_line,e.end_line) for e in edge.evidence)
                   for edge in matches):
            reasons.append("relationship_not_validated_in_cited_graph")
    return reasons


def validate_claim_response(result: dict, analysis: AnalysisResult, references: list[dict]):
    """Return rendered text, used refs and an internal human-reviewable structural audit."""
    allowed = {r["index"]:r for r in references}
    structured = "claims" in result
    audit = []
    if structured:
        if set(result) != {"claims"} or not isinstance(result["claims"],list) or not 1 <= len(result["claims"]) <= 12:
            raise ValueError("Invalid structured claim response")
        claims = []
        for ordinal,raw in enumerate(result["claims"],1):
            try:
                claims.append((ordinal,GeneratedClaim.model_validate(raw)))
            except ValidationError:
                audit.append({"claim_index":ordinal,"text":"Invalid claim omitted", "type":"unknown", "citations":[],
                              "structural_status":"insufficient_evidence", "reasons":["invalid_claim_schema"],
                              "semantic_support":"not_assessed"})
    else:
        text, ids = result.get("answer"), result.get("citations")
        if not isinstance(text,str) or not text.strip() or len(text) > 8000:
            raise ValueError("Invalid legacy answer")
        if not isinstance(ids,list) or not ids or any(type(i) is not int or i not in allowed for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("Invalid legacy citations")
        claims = []
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            inline = [int(n) for group in re.findall(r"\[([0-9, ]+)\]", sentence)
                      for n in group.replace(" ","").split(",")]
            claims.append((len(claims)+1,GeneratedClaim(text=sentence, type="source_fact", citations=inline or ids)))
    declared = definitions(analysis)
    graph = build_intelligence_report(analysis).change_impact_edges if any(c.relationships for _,c in claims) else []
    rendered = []
    used = []
    for ordinal,claim in claims:
        refs = [allowed[i] for i in claim.citations if i in allowed]
        valid = (len(refs) == len(claim.citations) == len(set(claim.citations)) and all(
            ref.get("commit_sha") == analysis.commit_sha
            and not PurePosixPath(ref["path"]).is_absolute()
            and ".." not in PurePosixPath(ref["path"]).parts and "\\" not in ref["path"]
            and source_range_is_indexed(analysis,ref["path"],ref["start_line"],ref["end_line"])
            for ref in refs
        ))
        reasons = _claim_reasons(claim,refs,analysis,declared,graph) if valid else ["invalid_citation_or_snapshot"]
        if claim.type == "inference" and not claim.limitation.strip():
            reasons.append("inference_missing_limitation")
        audit.append({"claim_index":ordinal,"text":claim.text,"type":claim.type if structured else "legacy_untyped","citations":claim.citations,
                      "structural_status":"potentially_unsupported" if reasons else "structurally_validated",
                      "reasons":reasons,"semantic_support":"requires_human_review"})
        if reasons:
            continue
        text = claim.text
        if structured:
            text = ("Source fact: " if claim.type == "source_fact" else "Inference: ") + text
            text += " " + " ".join(f"[{i}]" for i in claim.citations)
            if claim.limitation.strip():
                text += " Limitation: " + claim.limitation.strip()
        rendered.append(text)
        used.extend(i for i in claim.citations if i not in used)
    if not rendered:
        raise ValueError("No structurally supported claims remain")
    if any(row["reasons"] for row in audit):
        rendered.append("Evidence limitation: some assertions were omitted because their cited definitions or relationships could not be validated.")
    answer = "\n\n".join(rendered) if structured else " ".join(rendered)
    if len(answer) > 8000:
        raise ValueError("Rendered answer exceeds bound")
    return answer,[allowed[i] for i in used],sorted(audit,key=lambda row:row["claim_index"])


def expand_evidence(analysis: AnalysisResult, question: str, chunks: list[Chunk], budget: int) -> list[Chunk]:
    """Reserve bounded space for named declarations and one-hop validated neighbors."""
    declared = definitions(analysis)
    wanted = [(name,loc) for name,locations in declared.items()
              if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question)
              for loc in locations]
    proposals = []
    for _,(path,line) in wanted[:6]:
        proposals.extend(c for c in analysis.chunks if c.path == path and c.start_line <= line <= c.end_line)
    if re.search(r"\b(architecture|workflow|persistence|security|data flow)\b", question, re.I):
        edges = build_intelligence_report(analysis).change_impact_edges
        selected = {c.path for c in chunks}
        for edge in edges:
            if edge.relationship == "import" or not {edge.source_file,edge.target_file}.intersection(selected):
                continue
            for ref in edge.evidence:
                proposals.extend(c for c in analysis.chunks if c.path == ref.path
                                 and c.start_line <= ref.start_line <= c.end_line)
            if len(proposals) >= 6:
                break
    # Expansion precedes original chunks only when there is specific evidence to add.
    unique = set()
    result = []
    remaining = budget
    for c in [*proposals[:3], *chunks]:
        key = (c.path,c.start_line)
        if key in unique or remaining <= 0 or len(result) >= 10:
            continue
        unique.add(key)
        text = c.text[:min(4000 if c in proposals else 8000,remaining)]
        lines = text.splitlines()
        saved = next((item for item in analysis.chunks
                      if item.path == c.path and item.start_line == c.start_line), None)
        if saved is None:
            continue
        original = saved.text.splitlines()
        if len(lines) > len(original) or any(line != original[i] for i,line in enumerate(lines[:-1])):
            continue
        if lines and lines[-1] != original[len(lines)-1]:
            lines = lines[:-1]
        if not lines:
            continue
        text = "\n".join(lines)
        end = min(c.end_line,c.start_line+len(lines)-1)
        if not source_range_is_indexed(analysis,c.path,c.start_line,end):
            continue
        result.append(c.model_copy(update={"text":text,"end_line":end}))
        remaining -= len(text)
    return result
