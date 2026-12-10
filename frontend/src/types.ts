export type FileInfo = {
  path: string;
  size: number;
  language: string;
  line_count?: number | null;
  reason_skipped?: string | null;
};
export type Finding = {
  severity: string;
  rule_id: string;
  title: string;
  message: string;
  path: string;
  line?: number | null;
  end_line?: number | null;
  source: string;
  evidence?: string;
};
export type Symbol = {
  name: string;
  kind: string;
  path: string;
  start_line: number;
  end_line: number;
  summary: string;
};
export type ProfileEvidence = {
  path: string;
  start_line: number;
  end_line: number;
};
export type ProfileFact = {
  category: string;
  statement: string;
  basis: "documented" | "observed" | "inferred" | "tool_report" | "unknown";
  evidence: ProfileEvidence[];
};
export type ImprovementRecommendation = {
  priority: "P0" | "P1" | "P2" | "P3";
  category:
    | "confirmed_defect"
    | "potential_risk"
    | "missing_capability"
    | "best_practice";
  title: string;
  problem: string;
  why_it_matters: string;
  recommended_change: string;
  verification: string;
  evidence: ProfileEvidence[];
};
export type RepositoryGuideItem = {
  order: number;
  path: string;
  role: string;
  reason: string;
  basis: "documented" | "observed" | "inferred";
  evidence: ProfileEvidence[];
};
export type ChangeImpactEdge = {
  source_node: string;
  target_node: string;
  source_file: string;
  target_file: string;
  relationship: "route_binding" | "direct_call" | "frontend_api" | "import";
  impact_basis: "direct_static" | "inferred";
  explanation: string;
  evidence: ProfileEvidence[];
};
export type IntelligenceReport = {
  schema_version: number;
  is_demo: boolean;
  repository_url: string;
  owner: string;
  name: string;
  commit_sha: string;
  default_branch: string;
  analyzed_at: string;
  analysis_status: string;
  file_count: number;
  total_bytes: number;
  duration_ms: number;
  raw_finding_count: number;
  languages: Record<string, number>;
  symbols: Symbol[];
  purpose: ProfileFact | null;
  starting_guide: RepositoryGuideItem[];
  starting_guide_note: string | null;
  facts: ProfileFact[];
  user_interactions: ProfileFact[];
  flow_relationships: ProfileFact[];
  change_impact_edges: ChangeImpactEdge[];
  component_facts: ProfileFact[];
  implemented_features: ProfileFact[];
  verification_needed: ProfileFact[];
  architecture_diagram: string | null;
  findings: IntelligenceFinding[];
  highlight_findings: IntelligenceFinding[];
  additional_finding_count: number;
  recommendations: ImprovementRecommendation[];
  top_recommendations: ImprovementRecommendation[];
  tools: Record<string, string>;
  analysis_coverage: Record<string, string>;
  skipped_files: FileInfo[];
  limitations: string[];
};
export type IntelligenceFinding = Finding & {
  category: "security" | "correctness" | "quality" | "configuration" | "other";
  area:
    | "application"
    | "tests"
    | "fixtures"
    | "generated"
    | "configuration"
    | "unknown";
  evidence_status: "tool_report" | "unverified";
  evidence_valid: boolean;
  review_status: "manual_review_required";
  actionability: "actionable" | "contextual";
  priority: "P1" | "P2" | "P3";
  duplicate_count: number;
  recommended_action: string;
  validation_step: string;
};
export type Analysis = {
  id: string;
  owner: string;
  name: string;
  url: string;
  commit_sha: string;
  default_branch: string;
  analyzed_at: string;
  status: string;
  file_count: number;
  total_bytes: number;
  languages: Record<string, number>;
  files: FileInfo[];
  symbols: Symbol[];
  findings: Finding[];
  skipped: FileInfo[];
  tool_versions: Record<string, string>;
  analysis_coverage: Record<string, string>;
  duration_ms: number;
  embedding_status: string;
  project_profile: {
    version: number;
    facts: ProfileFact[];
    architecture_diagram?: string | null;
  };
  recommendations: ImprovementRecommendation[];
  is_demo: boolean;
};
export type AnalysisSummary = Pick<
  Analysis,
  | "id"
  | "owner"
  | "name"
  | "url"
  | "commit_sha"
  | "analyzed_at"
  | "status"
  | "file_count"
> & { findings_count: number; symbol_count: number };
export type AnalysisDetail = Omit<Analysis, "chunks">;
export type FileContent = {
  path: string;
  line_count: number | null;
  chunks: { start_line: number; end_line: number; text: string }[];
  truncated: boolean;
};
export type QuestionAnswer = {
  answer: string;
  citations: {
    path: string;
    start_line: number;
    end_line: number;
    commit_sha: string;
  }[];
  mode: string;
  retrieval_mode: "lexical" | "semantic" | "hybrid";
  generation_mode: "llm" | "local" | "none";
  provider_status: "ready" | "not_configured" | "error";
  provider_name: "gemini" | "openai" | "local" | "custom";
  provider_message: string;
  evidence_sufficient: boolean;
};
const API = "/api";
let authGeneration = 0;
const pendingRequests = new Set<AbortController>();
export function resetAuthenticatedRequests() {
  authGeneration += 1;
  for (const controller of pendingRequests) controller.abort();
  pendingRequests.clear();
}
function csrfCookie() {
  return (
    document.cookie
      .split("; ")
      .find(
        (part) =>
          part.startsWith("__Host-repoguard_csrf=") ||
          part.startsWith("dev-repoguard_csrf="),
      )
      ?.split("=")
      .slice(1)
      .join("=") ?? ""
  );
}
export type Account = {
  id: string;
  handle: string;
  plan: string;
  email: string | null;
  email_verified: boolean;
};
export type Usage = {
  plan: string;
  external_ai_enabled: boolean;
  limits: Record<string, number | boolean>;
  counters: {
    metric: string;
    used: number;
    reserved: number;
    limit: number | null;
    resets_at: string;
  }[];
  pending_deletions: string[];
  operations: {
    id: string;
    kind: string;
    state: string;
    duration_ms: number | null;
  }[];
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const generation = authGeneration;
  const controller = new AbortController();
  pendingRequests.add(controller);
  const abort = () => controller.abort();
  init?.signal?.addEventListener("abort", abort, { once: true });
  if (init?.signal?.aborted) controller.abort();
  try {
    const mutation = init?.method && !["GET", "HEAD"].includes(init.method);
    const response = await fetch(`${API}${path}`, {
      ...init,
      signal: controller.signal,
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        ...(mutation
          ? {
              "X-CSRF-Token": csrfCookie(),
              "Idempotency-Key": crypto.randomUUID(),
            }
          : {}),
        ...init?.headers,
      },
    });
    const data = await response.json().catch(() => ({}));
    if (generation !== authGeneration)
      throw new Error("Account changed; previous response discarded.");
    if (response.status === 401)
      window.dispatchEvent(new Event("repoguard-session-expired"));
    if (!response.ok)
      throw new Error(data.detail || `Request failed (${response.status})`);
    if (mutation) window.dispatchEvent(new Event("repoguard-usage-updated"));
    return data as T;
  } finally {
    pendingRequests.delete(controller);
    init?.signal?.removeEventListener("abort", abort);
  }
}
export type SemanticIndexStatus = {
  state:
    | "disabled"
    | "not_indexed"
    | "indexing"
    | "partially_indexed"
    | "ready"
    | "failed"
    | "cancelled";
  completed: number;
  eligible: number;
  total: number;
  configured: boolean;
  model: string | null;
  message: string;
  cancel_requested: boolean;
};
export const api = {
  authConfig: () =>
    request<{
      mode: "local" | "saas";
      external_ai_enabled: boolean;
      email_delivery_available: boolean;
      email_delivery_testing: boolean;
      registration_open: boolean;
    }>("/auth/config"),
  me: () => request<Account>("/auth/me"),
  register: (handle: string, password: string, email?: string) =>
    request<{ message: string }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ handle, password, email }),
    }),
  login: (handle: string, password: string) =>
    request<Account>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ handle, password }),
    }),
  logout: () =>
    request<{ message: string }>("/auth/logout", { method: "POST" }),
  lifecycle: (action: string, body: Record<string, string>) =>
    request<{ message?: string; state?: string }>(`/auth/${action}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  usage: () => request<Usage>("/usage"),
  deleteAnalysis: (id: string) =>
    request<{ state: string; message?: string }>(`/analyses/${id}`, {
      method: "DELETE",
    }),
  indexStatus: (id: string) =>
    request<SemanticIndexStatus>(`/analyses/${id}/index`),
  startIndex: (id: string) =>
    request<SemanticIndexStatus>(`/analyses/${id}/index`, { method: "POST" }),
  cancelIndex: (id: string) =>
    request<SemanticIndexStatus>(`/analyses/${id}/index/cancel`, {
      method: "POST",
    }),
  history: () => request<AnalysisSummary[]>("/analyses"),
  offlineDemo: () => request<{ enabled: boolean }>("/demo"),
  analyze: (url: string) =>
    request<AnalysisSummary>("/analyses", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  detail: (id: string) => request<AnalysisDetail>(`/analyses/${id}`),
  fileContent: (id: string, path: string) =>
    request<FileContent>(
      `/analyses/${id}/file-content?path=${encodeURIComponent(path)}`,
    ),
  ask: (id: string, question: string, allowExternalProcessing = false) =>
    request<QuestionAnswer>(`/analyses/${id}/ask`, {
      method: "POST",
      body: JSON.stringify({
        question,
        allow_external_processing: allowExternalProcessing,
      }),
    }),
  intelligenceReport: (id: string) =>
    request<IntelligenceReport>(`/analyses/${id}/intelligence-report`),
};
