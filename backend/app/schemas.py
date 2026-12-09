from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AnalyzeRequest(BaseModel):
    url: str = Field(max_length=500)


class FileInfo(BaseModel):
    path: str
    size: int
    language: str
    line_count: int | None = None
    reason_skipped: str | None = None


class Symbol(BaseModel):
    name: str
    kind: Literal["function", "class", "method", "import", "definition"]
    path: str
    start_line: int
    end_line: int
    summary: str = ""


class Finding(BaseModel):
    severity: str
    rule_id: str
    title: str
    message: str
    path: str
    line: int | None = None
    end_line: int | None = None
    source: str
    evidence: str = ""
    status: str = "detected"


class Chunk(BaseModel):
    path: str
    language: str
    start_line: int
    end_line: int
    symbol: str | None = None
    text: str
    embedding: list[float] | None = None
    embedding_model: str | None = None


class ProfileEvidence(BaseModel):
    path: str
    start_line: int
    end_line: int


class ProfileFact(BaseModel):
    category: Literal[
        "purpose", "users", "feature", "stack", "entry_point", "module", "relationship",
        "api", "data", "testing", "ci", "deployment", "documentation", "security",
        "limitation", "unknown",
    ]
    statement: str
    basis: Literal["documented", "observed", "inferred", "tool_report", "unknown"]
    evidence: list[ProfileEvidence] = Field(default_factory=list)


class ProjectProfile(BaseModel):
    version: int = 0
    facts: list[ProfileFact] = Field(default_factory=list)
    architecture_diagram: str | None = None


class ImprovementRecommendation(BaseModel):
    priority: Literal["P0", "P1", "P2", "P3"]
    category: Literal["confirmed_defect", "potential_risk", "missing_capability", "best_practice"]
    title: str
    problem: str
    why_it_matters: str
    recommended_change: str
    verification: str
    evidence: list[ProfileEvidence] = Field(default_factory=list)


class RepositoryGuideItem(BaseModel):
    order: int
    path: str
    role: str
    reason: str
    basis: Literal["documented", "observed", "inferred"]
    evidence: list[ProfileEvidence] = Field(default_factory=list)


class ChangeImpactEdge(BaseModel):
    source_node: str
    target_node: str
    source_file: str
    target_file: str
    relationship: Literal["route_binding", "direct_call", "frontend_api", "import"]
    impact_basis: Literal["direct_static", "inferred"]
    explanation: str
    evidence: list[ProfileEvidence] = Field(default_factory=list)


class IntelligenceFinding(Finding):
    """Finding context for triage; tool output is never promoted to a verified defect."""

    category: Literal["security", "correctness", "quality", "configuration", "other"] = "other"
    area: Literal["application", "tests", "fixtures", "generated", "configuration", "unknown"] = "unknown"
    evidence_status: Literal["tool_report", "unverified"] = "tool_report"
    evidence_valid: bool = False
    review_status: Literal["manual_review_required"] = "manual_review_required"
    actionability: Literal["actionable", "contextual"] = "contextual"
    priority: Literal["P1", "P2", "P3"] = "P3"
    duplicate_count: int = 1
    recommended_action: str = "Review the reported source location in context before changing code."
    validation_step: str = "Rerun the named analyzer and relevant tests after any change."


class IntelligenceReport(BaseModel):
    """Canonical, snapshot-scoped report shared by interactive and export views."""

    schema_version: int = 1
    is_demo: bool = False
    repository_url: str
    owner: str
    name: str
    commit_sha: str
    default_branch: str
    analyzed_at: datetime
    analysis_status: str
    file_count: int
    total_bytes: int
    duration_ms: int
    raw_finding_count: int = 0
    languages: dict[str, int]
    symbols: list[Symbol] = Field(default_factory=list)
    purpose: ProfileFact | None = None
    starting_guide: list[RepositoryGuideItem] = Field(default_factory=list)
    starting_guide_note: str | None = None
    facts: list[ProfileFact] = Field(default_factory=list)
    user_interactions: list[ProfileFact] = Field(default_factory=list)
    flow_relationships: list[ProfileFact] = Field(default_factory=list)
    change_impact_edges: list[ChangeImpactEdge] = Field(default_factory=list)
    component_facts: list[ProfileFact] = Field(default_factory=list)
    implemented_features: list[ProfileFact] = Field(default_factory=list)
    verification_needed: list[ProfileFact] = Field(default_factory=list)
    architecture_diagram: str | None = None
    findings: list[IntelligenceFinding] = Field(default_factory=list)
    highlight_findings: list[IntelligenceFinding] = Field(default_factory=list)
    additional_finding_count: int = 0
    recommendations: list[ImprovementRecommendation] = Field(default_factory=list)
    top_recommendations: list[ImprovementRecommendation] = Field(default_factory=list)
    tools: dict[str, str] = Field(default_factory=dict)
    analysis_coverage: dict[str, str] = Field(default_factory=dict)
    skipped_files: list[FileInfo] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class AnalysisResult(BaseModel):
    id: str
    owner: str
    name: str
    url: str
    commit_sha: str
    default_branch: str
    analyzed_at: datetime
    status: str
    file_count: int
    total_bytes: int
    languages: dict[str, int]
    files: list[FileInfo]
    symbols: list[Symbol]
    findings: list[Finding]
    chunks: list[Chunk]
    skipped: list[FileInfo]
    tool_versions: dict[str, str]
    analysis_coverage: dict[str, str] = Field(default_factory=dict)
    duration_ms: int
    embedding_status: str = "not_configured"
    project_profile: ProjectProfile = Field(default_factory=ProjectProfile)
    recommendations: list[ImprovementRecommendation] = Field(default_factory=list)
    is_demo: bool = False


class AnalysisSummary(BaseModel):
    id: str
    owner: str
    name: str
    url: str
    commit_sha: str
    analyzed_at: datetime
    status: str
    file_count: int
    findings_count: int
    symbol_count: int


class AnalysisView(BaseModel):
    id: str
    owner: str
    name: str
    url: str
    commit_sha: str
    default_branch: str
    analyzed_at: datetime
    status: str
    file_count: int
    total_bytes: int
    languages: dict[str, int]
    files: list[FileInfo]
    symbols: list[Symbol]
    findings: list[Finding]
    skipped: list[FileInfo]
    tool_versions: dict[str, str]
    analysis_coverage: dict[str, str] = Field(default_factory=dict)
    duration_ms: int
    embedding_status: str = "not_configured"
    project_profile: ProjectProfile = Field(default_factory=ProjectProfile)
    recommendations: list[ImprovementRecommendation] = Field(default_factory=list)
    is_demo: bool = False


class QuestionRequest(BaseModel):
    allow_external_processing: bool = False
    question: str = Field(min_length=3, max_length=1000)


class Citation(BaseModel):
    path: str
    start_line: int
    end_line: int
    commit_sha: str


class Answer(BaseModel):
    answer: str
    citations: list[Citation]
    mode: str = "lexical"
    retrieval_mode: str = "lexical"
    generation_mode: str = "local"
    provider_status: str = "not_configured"
    provider_name: Literal["gemini", "openai", "local", "custom"] = "local"
    provider_message: str = "AI provider is not configured."
    evidence_sufficient: bool = False
