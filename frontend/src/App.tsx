import { AccountMenu, useAuth } from "./auth";
import { SemanticIndexControls } from "./SemanticIndexControls";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  Link,
  Route,
  Routes,
  useNavigate,
  useParams,
  useLocation,
  useSearchParams,
} from "react-router-dom";
import {
  Activity,
  GitBranch,
  Menu,
  X,
  Layers,
  Terminal,
  ArrowDownToLine,
  ArrowRight,
  BookOpen,
  Bot,
  Braces,
  ChevronRight,
  CircleHelp,
  Clock3,
  Code2,
  FileCode2,
  FolderGit2,
  Github,
  History,
  LayoutDashboard,
  LoaderCircle,
  Search,
  Shield,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import {
  Analysis,
  AnalysisDetail,
  AnalysisSummary,
  api,
  ChangeImpactEdge,
  FileContent,
  IntelligenceReport,
  IntelligenceFinding,
  ProfileFact,
  QuestionAnswer,
} from "./types";

import {
  CopyButton,
  Evidence,
  executionPaths,
  ProjectBriefing,
  RepositoryExplorer,
  WorkflowDiagram,
} from "./workspace";

function describeRequestError(error: unknown, fallback: string): string {
  if (error instanceof TypeError) {
    return "Could not connect to the local RepoGuard API. Check that the backend is running at http://127.0.0.1:8001.";
  }
  return error instanceof Error ? error.message : fallback;
}

function groupHighlightedFindings(findings: IntelligenceFinding[]) {
  const groups = new Map<
    string,
    {
      severity: string;
      category: string;
      source: string;
      ruleId: string;
      path: string;
      area: string;
      items: IntelligenceFinding[];
    }
  >();
  for (const finding of findings) {
    const key = [
      finding.source,
      finding.rule_id,
      finding.path,
      finding.severity,
      finding.category,
      finding.area,
    ].join("\u0000");
    const group = groups.get(key) ?? {
      severity: finding.severity,
      category: finding.category,
      source: finding.source,
      ruleId: finding.rule_id,
      path: finding.path,
      area: finding.area,
      items: [],
    };
    group.items.push(finding);
    groups.set(key, group);
  }
  return [...groups.values()];
}

function orderReportExecutionEdges(edges: ChangeImpactEdge[]) {
  return [
    ...new Map(
      executionPaths(edges)
        .flat()
        .map((edge) => [`${edge.source_node}:${edge.target_node}`, edge]),
    ).values(),
  ];
}

const keyTechnologyNames = [
  "fastapi",
  "django",
  "flask",
  "react",
  "vue",
  "angular",
  "next.js",
  "express",
  "nestjs",
  "vite",
  "pydantic",
  "sqlalchemy",
  "alembic",
  "postgres",
  "pgvector",
  "redis",
  "sqlite",
  "mysql",
  "pytest",
  "ruff",
  "bandit",
  "tree-sitter",
  "rq",
];

function sourceLines(text: string): string[] {
  if (!text) return [];
  const lines = text.split(/\r?\n/);
  if (text.endsWith("\n")) lines.pop();
  return lines;
}

function chunksCoverRange(
  preview: FileContent,
  startLine: number,
  endLine: number,
): boolean {
  let nextLine = startLine;
  const spans = preview.chunks
    .map((chunk) => ({
      start: chunk.start_line,
      end: Math.min(
        chunk.end_line,
        chunk.start_line + sourceLines(chunk.text).length - 1,
      ),
    }))
    .sort((a, b) => a.start - b.start);
  for (const span of spans) {
    if (span.end < nextLine) continue;
    if (span.start > nextLine) return false;
    nextLine = Math.max(nextLine, span.end + 1);
    if (nextLine > endLine) return true;
  }
  return false;
}

function groupObservedFeatures(facts: ProfileFact[]) {
  const groups = new Map<
    string,
    {
      title: string;
      operations: Set<string>;
      evidence: ProfileFact["evidence"];
    }
  >();
  for (const fact of facts) {
    const match = fact.statement.match(
      /^Static source links (GET|POST|PUT|PATCH|DELETE) (\S+) to (.+?), which directly calls (.+)\.$/,
    );
    if (!match) continue;
    const [, method, path, handler, calls] = match;
    let title = "Other traced API operations";
    if (method === "POST" && path === "/api/analyses") {
      title = "Start repository analysis";
    } else if (path === "/api/analyses") {
      title = "Analysis history";
    } else if (/\/file-content$|\/files$/.test(path)) {
      title = "Repository explorer";
    } else if (/\/ask$/.test(path)) {
      title = "Repository Q&A";
    } else if (/\/findings$/.test(path)) {
      title = "Findings review";
    } else if (/\/intelligence-report$|\/report\.(?:md|json)$/.test(path)) {
      title = "Intelligence report and exports";
    }
    const group = groups.get(title) ?? {
      title,
      operations: new Set<string>(),
      evidence: [],
    };
    group.operations.add(`${method} ${path} → ${handler} → ${calls}`);
    const seen = new Set(
      group.evidence.map(
        (reference) =>
          `${reference.path}:${reference.start_line}:${reference.end_line}`,
      ),
    );
    for (const reference of fact.evidence) {
      const key = `${reference.path}:${reference.start_line}:${reference.end_line}`;
      if (!seen.has(key)) {
        seen.add(key);
        group.evidence.push(reference);
      }
    }
    groups.set(title, group);
  }
  return [...groups.values()];
}

function App() {
  const { mode: workspaceMode } = useAuth();
  const [history, setHistory] = useState<AnalysisSummary[]>([]);
  const [demoAvailable, setDemoAvailable] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [url, setUrl] = useState("");
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileNav, setMobileNav] = useState(false);
  const repositoryId = location.pathname.match(/^\/analysis\/([^/]+)/)?.[1];
  const activeView =
    new URLSearchParams(location.search).get("view") ?? "project";
  const selectedRepository = history.find((item) => item.id === repositoryId);
  useEffect(() => {
    setMobileNav(false);
    if (location.hash === "#recent")
      document.getElementById("recent")?.scrollIntoView();
  }, [location]);
  useEffect(() => {
    if (!mobileNav) return;
    const previousFocus =
      document.querySelector<HTMLElement>(".mobile-menu") ??
      (document.activeElement as HTMLElement | null);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const elements = () => [
      ...document.querySelectorAll<HTMLElement>(".sidebar a, .sidebar button"),
    ];
    elements()[0]?.focus();
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMobileNav(false);
        return;
      }
      if (event.key !== "Tab") return;
      const focusable = elements();
      const first = focusable[0];
      const last = focusable.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    };
    document.addEventListener("keydown", handleKey);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener("keydown", handleKey);
      previousFocus?.focus();
    };
  }, [mobileNav]);
  const workspaceLink = (view: string) =>
    `/analysis/${repositoryId}?view=${view}`;

  const refresh = async () => {
    try {
      setHistory(await api.history());
      setHistoryError("");
    } catch (e) {
      setHistoryError(
        describeRequestError(e, "Could not load saved analyses."),
      );
    } finally {
      setHistoryLoading(false);
    }
  };
  useEffect(() => {
    void refresh();
    const updated = () => void refresh();
    window.addEventListener("repoguard-history-updated", updated);
    return () =>
      window.removeEventListener("repoguard-history-updated", updated);
  }, []);
  useEffect(() => {
    void api
      .offlineDemo()
      .then((status) => setDemoAvailable(status.enabled))
      .catch(() => setDemoAvailable(false));
  }, []);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      const parsed = new URL(url.trim());
      if (
        parsed.protocol !== "https:" ||
        !["github.com", "www.github.com"].includes(parsed.hostname) ||
        parsed.username ||
        parsed.password ||
        (parsed.port && parsed.port !== "443") ||
        parsed.search ||
        parsed.hash ||
        !/^\/[A-Za-z0-9-]{1,39}\/[A-Za-z0-9_.-]{1,100}\/?$/.test(
          parsed.pathname,
        )
      )
        throw new Error();
    } catch {
      setError(
        "Enter a public repository URL: https://github.com/owner/repository",
      );
      return;
    }
    setLoading(true);
    try {
      const result = await api.analyze(url);
      setHistory((items) => [result, ...items]);
      setHistoryError("");
      navigate(`/analysis/${result.id}`);
    } catch (e) {
      setError(describeRequestError(e, "Analysis failed"));
    } finally {
      setLoading(false);
    }
  }
  return (
    <div className={`app-shell${mobileNav ? " navigation-open" : ""}`}>
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      {mobileNav && (
        <button
          className="navigation-backdrop"
          aria-label="Close navigation"
          onClick={() => setMobileNav(false)}
        />
      )}
      <aside
        className="sidebar"
        id="workspace-navigation"
        aria-label="Main navigation"
      >
        <Link to="/" className="brand">
          <span className="brand-mark">
            <Shield size={21} />
          </span>
          <span>
            RepoGuard<span className="brand-ai"> AI</span>
            <small>Repository Intelligence Platform</small>
          </span>
        </Link>
        <div className="side-label">WORKSPACE</div>
        <Link
          className={`nav-item ${!repositoryId && !location.hash ? "active" : ""}`}
          to="/"
        >
          <LayoutDashboard size={17} /> Dashboard
        </Link>
        <Link
          className={`nav-item ${location.hash === "#recent" ? "active" : ""}`}
          to="/#recent"
        >
          <History size={17} /> Analysis history
        </Link>
        {repositoryId && (
          <>
            <div className="sidebar-repository">
              <GitBranch size={14} />
              <span>
                {selectedRepository?.name ??
                  (repositoryId === "offline-demo"
                    ? "Offline sample"
                    : "Repository")}
                <small>
                  {selectedRepository?.commit_sha.slice(0, 8) ??
                    "Snapshot workspace"}
                </small>
              </span>
            </div>
            <div className="side-label nav-gap">REPOSITORY INTELLIGENCE</div>
            {[
              ["project", "Project Overview", BookOpen],
              ["architecture", "Architecture", GitBranch],
              ["files", "Repository Explorer", FolderGit2],
              ["findings", "Findings", ShieldAlert],
              ["recommendations", "Improvements", Sparkles],
              ["impact", "Change Impact", Layers],
            ].map(([view, label, Icon]) => {
              const NavIcon = Icon as typeof BookOpen;
              return (
                <Link
                  className={`nav-item ${activeView === view ? "active" : ""}`}
                  to={workspaceLink(view as string)}
                  key={view as string}
                >
                  <NavIcon size={17} />
                  {label as string}
                </Link>
              );
            })}
            <div className="side-label nav-gap">AI WORKSPACE</div>
            <Link
              className={`nav-item ${activeView === "ask" ? "active" : ""}`}
              to={workspaceLink("ask")}
            >
              <Bot size={17} />
              Repository Q&A
            </Link>
            <Link
              className={`nav-item ${activeView === "report" ? "active" : ""}`}
              to={workspaceLink("report")}
            >
              <FileCode2 size={17} />
              Intelligence Report
            </Link>
          </>
        )}
        <div className="side-label nav-gap">TOOLS</div>
        <a
          className="nav-item"
          href={
            workspaceMode === "saas"
              ? "/api/openapi.json"
              : "http://localhost:8001/docs"
          }
          target="_blank"
          rel="noreferrer"
        >
          <BookOpen size={17} /> API reference{" "}
          <ArrowRight size={13} className="nav-external" />
        </a>
        <div className="sidebar-bottom">
          <div className="status-dot" /> <span>Private local workspace</span>
          <Shield size={14} className="version" />
        </div>
      </aside>
      <main className="main" id="main-content" tabIndex={-1}>
        <header className="topbar">
          <button
            type="button"
            className="mobile-menu"
            aria-label={mobileNav ? "Close navigation" : "Open navigation"}
            aria-expanded={mobileNav}
            aria-controls="workspace-navigation"
            onClick={() => setMobileNav((value) => !value)}
          >
            {mobileNav ? <X size={20} /> : <Menu size={20} />}
          </button>
          <div className="breadcrumbs">
            <span>Workspace</span>
            <ChevronRight size={14} />
            <strong>
              {repositoryId
                ? (selectedRepository?.name ?? "Repository workspace")
                : "Dashboard"}
            </strong>
          </div>
          <div className="top-actions">
            <AccountMenu />
            <a
              href="https://github.com"
              target="_blank"
              rel="noreferrer"
              aria-label="GitHub"
            >
              <Github size={18} />
            </a>
          </div>
        </header>
        <Routes>
          <Route
            path="/"
            element={
              <Home
                history={history}
                url={url}
                setUrl={setUrl}
                submit={submit}
                loading={loading}
                error={error}
                historyError={historyError}
                historyLoading={historyLoading}
                refreshHistory={() => void refresh()}
                demoAvailable={demoAvailable}
                openDemo={() => navigate("/analysis/offline-demo")}
              />
            }
          />
          <Route path="/analysis/:id" element={<AnalysisPage />} />
          <Route
            path="*"
            element={
              <Home
                history={history}
                url={url}
                setUrl={setUrl}
                submit={submit}
                loading={loading}
                error={error}
                historyError={historyError}
                historyLoading={historyLoading}
                refreshHistory={() => void refresh()}
                demoAvailable={demoAvailable}
                openDemo={() => navigate("/analysis/offline-demo")}
              />
            }
          />
        </Routes>
      </main>
    </div>
  );
}

function Home({
  history,
  url,
  setUrl,
  submit,
  loading,
  error,
  historyError,
  historyLoading,
  refreshHistory,
  demoAvailable,
  openDemo,
}: {
  history: AnalysisSummary[];
  url: string;
  setUrl: (v: string) => void;
  submit: (e: FormEvent) => void;
  loading: boolean;
  error: string;
  historyError: string;
  historyLoading: boolean;
  refreshHistory: () => void;
  demoAvailable: boolean;
  openDemo: () => void;
}) {
  const totalFiles = history.reduce((sum, item) => sum + item.file_count, 0);
  const totalFindings = history.reduce(
    (sum, item) => sum + item.findings_count,
    0,
  );
  return (
    <div className="page dashboard-page" id="top">
      <div className="dashboard-intro">
        <span>YOUR WORKSPACE, IN FOCUS</span>
        <span>
          <Shield size={13} /> Evidence over assumptions
        </span>
      </div>
      <section className="hero">
        <div className="eyebrow">
          <Sparkles size={14} /> REPOSITORY INTELLIGENCE
        </div>
        <h1>
          Understand any repository.
          <br />
          <span>Build with confidence.</span>
        </h1>
        <p className="hero-copy">
          Analyze GitHub repositories, understand their architecture, uncover
          potential risks, and explore source code with evidence-grounded AI.
        </p>
        <div className="submit-card">
          <form onSubmit={submit}>
            <div className="input-icon">
              <Github size={18} />
            </div>
            <input
              type="url"
              aria-describedby="repository-url-hint"
              aria-invalid={Boolean(error)}
              autoComplete="url"
              spellCheck={false}
              aria-label="GitHub repository URL"
              placeholder="https://github.com/owner/repository"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              required
            />
            <button disabled={loading}>
              {loading ? (
                <>
                  <LoaderCircle className="spin" size={16} /> Analyzing
                </>
              ) : (
                <>
                  Analyze repository <ArrowRight size={16} />
                </>
              )}
            </button>
          </form>
          {demoAvailable && (
            <div className="offline-demo-prompt">
              <div>
                <strong>Try the offline sample</strong>
                <p>
                  Open a bundled fixture analyzed locally. It uses no GitHub,
                  embeddings, or AI provider and is not saved to your history.
                </p>
              </div>
              <button
                type="button"
                className="outline-button"
                onClick={openDemo}
              >
                Open sample repository <ArrowRight size={14} />
              </button>
            </div>
          )}
          {error && (
            <div className="error-message" role="alert">
              <ShieldAlert size={15} />
              {error}
            </div>
          )}
          <div className="form-hint" id="repository-url-hint">
            <Shield size={13} /> Public repositories only <span>·</span> Pinned
            to a specific commit <span>·</span> No source code execution
          </div>
        </div>
        <div className="hero-visual" aria-label="RepoGuard workflow">
          <div className="visual-top">
            <Terminal size={15} />
            <span>repoguard / intelligence</span>
            <span className="visual-dot" />
          </div>
          <div className="visual-source">
            <Github size={25} />
            <div>
              <strong>Your next codebase</strong>
              <small>Public GitHub repository</small>
            </div>
            <GitBranch size={16} />
          </div>
          <div className="visual-line" />
          <div className="visual-pipeline">
            <span>
              <Braces size={17} />
              Structure
            </span>
            <span>
              <Shield size={17} />
              Findings
            </span>
            <span>
              <Bot size={17} />
              Answers
            </span>
          </div>
          <div className="visual-line" />
          <div className="visual-evidence">
            <FileCode2 size={17} />
            <div>
              <strong>Every insight has a source.</strong>
              <small>Commit-pinned. Evidence-linked. Yours to inspect.</small>
            </div>
          </div>
          <div className="visual-footer">
            <span>STATIC ANALYSIS + SNAPSHOT RAG</span>
            <span>&#8599;</span>
          </div>
        </div>
      </section>
      <section className="stats-row">
        <Stat
          icon={<FolderGit2 />}
          label="Saved analyses"
          value={
            historyError || historyLoading ? "—" : history.length.toString()
          }
          detail={historyError ? "history unavailable" : "saved locally"}
        />
        <Stat
          icon={<FileCode2 />}
          label="Files indexed"
          value={
            historyError || historyLoading ? "—" : totalFiles.toLocaleString()
          }
          detail={historyError ? "history unavailable" : "across analyses"}
        />
        <Stat
          icon={<Braces />}
          label="Extracted symbols"
          value={
            historyError || historyLoading
              ? "—"
              : history
                  .reduce((sum, item) => sum + item.symbol_count, 0)
                  .toLocaleString()
          }
          detail="across saved snapshots"
        />
        <Stat
          icon={<ShieldAlert />}
          label="Static findings"
          value={
            historyError || historyLoading
              ? "—"
              : totalFindings.toLocaleString()
          }
          detail={
            historyError
              ? "history unavailable"
              : "raw records · all scanned areas"
          }
        />
      </section>
      <section id="recent" className="recent-section">
        <div className="section-heading">
          <div>
            <h2>Recent analyses</h2>
            <p>Your repository snapshots, pinned to their analyzed commits.</p>
          </div>
          <span className="count-badge">
            {historyLoading && history.length === 0
              ? "Loading…"
              : historyError && history.length === 0
                ? "Unavailable"
                : `${history.length} ${history.length === 1 ? "analysis" : "analyses"}`}
          </span>
        </div>
        {historyError && (
          <div className="error-message" role="alert">
            <ShieldAlert size={15} />
            Could not load saved analysis history: {historyError}
            <button type="button" onClick={refreshHistory}>
              Retry
            </button>
          </div>
        )}
        {historyLoading && history.length === 0 ? (
          <div className="empty-state" role="status">
            <LoaderCircle className="spin" /> Loading saved analyses…
          </div>
        ) : history.length === 0 && historyError ? null : history.length ===
          0 ? (
          <div className="empty-state">
            <div className="empty-icon">
              <Code2 size={23} />
            </div>
            <strong>Your workspace is ready</strong>
            <p>
              Paste a public GitHub URL above to generate your first repository
              analysis.
            </p>
            <a href="#top" className="text-link">
              Explore the analysis pipeline <ArrowRight size={14} />
            </a>
          </div>
        ) : (
          <div className="repo-list">
            {history.map((item) => (
              <Link
                to={`/analysis/${item.id}`}
                className="repo-row"
                key={item.id}
              >
                <div className="repo-icon">
                  <Github size={19} />
                </div>
                <div className="repo-main">
                  <strong>
                    {item.owner}
                    <span>/</span>
                    {item.name}
                  </strong>
                  <small>
                    <code>{item.commit_sha.slice(0, 8)}</code>
                    <span className="history-status">{item.status}</span>
                    <span>{item.owner}</span>
                  </small>
                </div>
                <div className="repo-meta">
                  <span>
                    <FileCode2 size={14} />
                    {item.file_count} files
                  </span>
                  <span>
                    <ShieldAlert size={14} />
                    {item.findings_count} findings
                  </span>
                  <span>
                    <Clock3 size={14} />
                    {new Date(item.analyzed_at).toLocaleDateString()}
                  </span>
                </div>
                <span className="open-analysis">
                  Open Analysis <ArrowRight className="row-arrow" size={15} />
                </span>
              </Link>
            ))}
          </div>
        )}
      </section>
      <section className="feature-strip">
        <Feature
          icon={<Braces />}
          title="Code structure"
          text="Symbols and file structure extracted from source."
        />
        <Feature
          icon={<ShieldAlert />}
          title="Static analysis"
          text="Ruff and Bandit findings with source references."
        />
        <Feature
          icon={<Bot />}
          title="Evidence-grounded Q&A"
          text="Lexical retrieval with verifiable snapshot citations."
        />
      </section>
      <footer>
        RepoGuard AI <span>·</span> Static analysis supports review; it does not
        prove a repository is secure.
      </footer>
    </div>
  );
}
function Stat({
  icon,
  label,
  value,
  detail,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <div className="stat-card">
      <div className="stat-top">
        <span className="stat-icon">{icon}</span>
        <span>{label}</span>
      </div>
      <strong>{value}</strong>
      <small>{detail}</small>
    </div>
  );
}
function Feature({
  icon,
  title,
  text,
}: {
  icon: React.ReactNode;
  title: string;
  text: string;
}) {
  return (
    <div className="feature">
      <span>{icon}</span>
      <div>
        <strong>{title}</strong>
        <p>{text}</p>
      </div>
    </div>
  );
}

function AnalysisPage() {
  const { externalAIEnabled } = useAuth();
  const [allowExternal, setAllowExternal] = useState(false);
  const { id = "" } = useParams();
  useEffect(() => setAllowExternal(false), [id]);
  const [analysis, setAnalysis] = useState<AnalysisDetail | null>(null);
  const [error, setError] = useState("");
  const [searchParams, setSearchParams] = useSearchParams();
  const allowedViews = [
    "overview",
    "project",
    "architecture",
    "impact",
    "files",
    "symbols",
    "findings",
    "recommendations",
    "ask",
    "report",
  ];
  const requestedView = searchParams.get("view") ?? "project";
  const tab = allowedViews.includes(requestedView) ? requestedView : "project";
  const setTab = (view: string) => setSearchParams({ view });
  const [filter, setFilter] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<QuestionAnswer | null>(null);
  const [citationPreview, setCitationPreview] = useState<FileContent | null>(
    null,
  );
  const [citationTarget, setCitationTarget] = useState<{
    path: string;
    startLine?: number;
    endLine?: number;
  } | null>(null);
  const [citationLoading, setCitationLoading] = useState(false);
  const [citationError, setCitationError] = useState("");
  const citationPanelRef = useRef<HTMLDivElement | null>(null);
  const citationRequestId = useRef(0);
  const [asking, setAsking] = useState(false);
  const [submittedQuestion, setSubmittedQuestion] = useState("");
  const [report, setReport] = useState<IntelligenceReport | null>(null);
  const [reportError, setReportError] = useState("");
  const [reportLoading, setReportLoading] = useState(false);
  const [explanationMode, setExplanationMode] = useState<
    "beginner" | "developer"
  >("beginner");
  const [impactSelection, setImpactSelection] = useState("");
  const [findingSeverity, setFindingSeverity] = useState("all");
  const [findingCategory, setFindingCategory] = useState("all");
  const [findingArea, setFindingArea] = useState("all");
  const [showAllFindings, setShowAllFindings] = useState(false);
  useEffect(() => {
    let cancelled = false;
    setAnalysis(null);
    setReport(null);
    setError("");
    setReportError("");
    setReportLoading(false);
    setAnswer(null);
    setSubmittedQuestion("");
    setQuestion("");
    api
      .detail(id)
      .then((value) => {
        if (!cancelled) setAnalysis(value);
      })
      .catch((e) => {
        if (!cancelled)
          setError(describeRequestError(e, "Could not load snapshot."));
      });
    return () => {
      cancelled = true;
    };
  }, [id]);
  useEffect(() => setImpactSelection(""), [id]);
  useEffect(() => {
    citationRequestId.current += 1;
    setCitationLoading(false);
    setCitationPreview(null);
    setCitationTarget(null);
    setCitationError("");
  }, [id]);
  useEffect(() => {
    if (citationPreview || citationError || citationLoading) {
      citationPanelRef.current?.scrollIntoView({ block: "center" });
      if (citationPreview && !citationLoading) {
        citationPanelRef.current
          ?.querySelector<HTMLElement>(".source-line.cited")
          ?.scrollIntoView({ block: "center", inline: "nearest" });
      }
    }
  }, [citationPreview, citationError, citationLoading, citationTarget]);
  useEffect(() => {
    if (
      !(["report", "findings", "architecture", "impact"] as string[]).includes(
        tab,
      ) ||
      report
    )
      return;
    let cancelled = false;
    setReportLoading(true);
    setReportError("");
    api
      .intelligenceReport(id)
      .then((value) => {
        if (!cancelled) setReport(value);
      })
      .catch((e) => {
        if (!cancelled)
          setReportError(describeRequestError(e, "Could not load report."));
      })
      .finally(() => {
        if (!cancelled) setReportLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [id, tab, report]);
  const visibleReportFindings = useMemo(() => {
    const severityRank: Record<string, number> = {
      critical: 0,
      high: 1,
      medium: 2,
      moderate: 2,
      low: 3,
      info: 4,
    };
    return (report?.findings ?? [])
      .filter(
        (finding) =>
          (findingSeverity === "all" ||
            finding.severity.toLowerCase() === findingSeverity) &&
          (findingCategory === "all" || finding.category === findingCategory) &&
          (findingArea === "all" || finding.area === findingArea) &&
          (!filter ||
            `${finding.path} ${finding.rule_id} ${finding.message}`
              .toLowerCase()
              .includes(filter.toLowerCase())),
      )
      .sort(
        (a, b) =>
          (severityRank[a.severity.toLowerCase()] ?? 5) -
            (severityRank[b.severity.toLowerCase()] ?? 5) ||
          Number(b.category === "security") -
            Number(a.category === "security") ||
          Number(b.actionability === "actionable") -
            Number(a.actionability === "actionable") ||
          a.path.localeCompare(b.path) ||
          (a.line ?? 0) - (b.line ?? 0),
      );
  }, [report, findingSeverity, findingCategory, findingArea, filter]);
  const groupedFindings = useMemo(() => {
    const rows = showAllFindings
      ? visibleReportFindings
      : visibleReportFindings.slice(0, 12);
    const groups: {
      severity: string;
      categories: { category: string; items: (typeof rows)[number][] }[];
    }[] = [];
    for (const finding of rows) {
      let severity = groups.at(-1);
      if (!severity || severity.severity !== finding.severity.toLowerCase()) {
        severity = { severity: finding.severity.toLowerCase(), categories: [] };
        groups.push(severity);
      }
      let category = severity.categories.at(-1);
      if (!category || category.category !== finding.category) {
        category = { category: finding.category, items: [] };
        severity.categories.push(category);
      }
      category.items.push(finding);
    }
    return groups;
  }, [showAllFindings, visibleReportFindings]);
  const impactOptions = useMemo(() => {
    const options = new Map<string, string>();
    for (const edge of report?.change_impact_edges ?? []) {
      options.set(`file:${edge.source_file}`, edge.source_file);
      options.set(`file:${edge.target_file}`, edge.target_file);
      for (const node of [edge.source_node, edge.target_node]) {
        if (node.includes("::")) options.set(`symbol:${node}`, node);
      }
    }
    return [...options].sort((a, b) => a[1].localeCompare(b[1]));
  }, [report]);
  const selectedImpactEdges = useMemo(() => {
    if (!report || !impactSelection) return [];
    const [kind, ...parts] = impactSelection.split(":");
    const selected = parts.join(":");
    return report.change_impact_edges.filter((edge) =>
      kind === "symbol"
        ? edge.source_node === selected || edge.target_node === selected
        : edge.source_file === selected || edge.target_file === selected,
    );
  }, [report, impactSelection]);
  const reportExecutionEdges = useMemo(
    () => orderReportExecutionEdges(report?.change_impact_edges ?? []),
    [report],
  );
  const reportStackFacts = useMemo(
    () => report?.facts.filter((fact) => fact.category === "stack") ?? [],
    [report],
  );
  const reportDeclaredDependencies = useMemo(
    () =>
      reportStackFacts.flatMap((fact) => {
        const match = fact.statement.match(/^Declared dependency: (.+)\.$/);
        return match ? [{ name: match[1], fact }] : [];
      }),
    [reportStackFacts],
  );
  const reportKeyDependencies = useMemo(() => {
    const selected = keyTechnologyNames.flatMap((name) => {
      const match = reportDeclaredDependencies.find((item) =>
        item.name.toLocaleLowerCase().includes(name),
      );
      return match ? [match] : [];
    });
    const unique = [
      ...new Map(
        selected.map((item) => [item.name.toLowerCase(), item]),
      ).values(),
    ];
    return (
      unique.length ? unique : reportDeclaredDependencies.slice(0, 4)
    ).slice(0, 10);
  }, [reportDeclaredDependencies]);
  const reportImportFacts = useMemo(
    () =>
      report?.flow_relationships.filter((fact) =>
        fact.statement.includes(" imports "),
      ) ?? [],
    [report],
  );
  const reportExecutionFacts = useMemo(
    () =>
      report?.flow_relationships
        .filter(
          (fact) =>
            fact.statement.startsWith("Static route binding:") ||
            fact.statement.startsWith("Static direct call:") ||
            fact.statement.startsWith("Static frontend request binding:"),
        )
        .sort((left, right) => {
          const rank = (statement: string) =>
            statement.startsWith("Static frontend request binding:")
              ? 0
              : statement.startsWith("Static route binding:")
                ? 1
                : 2;
          return rank(left.statement) - rank(right.statement);
        }) ?? [],
    [report],
  );
  const reportSupplementalFacts = useMemo(() => {
    const selected = new Map<string, ProfileFact>();
    const categoryLimit: Record<string, number> = {
      data: 3,
      security: 2,
      testing: 1,
      ci: 2,
      deployment: 1,
      limitation: 3,
      unknown: 1,
    };
    for (const fact of report?.facts ?? []) {
      if (
        fact.category in categoryLimit &&
        [...selected.values()].filter((item) => item.category === fact.category)
          .length < categoryLimit[fact.category]
      ) {
        selected.set(`${fact.category}:${fact.statement}`, fact);
      }
      if (selected.size >= 10) break;
    }
    return [...selected.values()];
  }, [report]);
  const reportDocumentedFeatures = useMemo(
    () =>
      report?.facts
        .filter(
          (fact) => fact.category === "feature" && fact.basis === "documented",
        )
        .slice(0, 4) ?? [],
    [report],
  );
  const reportFeatureGroups = useMemo(
    () => groupObservedFeatures(report?.implemented_features ?? []),
    [report],
  );
  const findingAreaCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const finding of report?.findings ?? []) {
      counts.set(finding.area, (counts.get(finding.area) ?? 0) + 1);
    }
    return counts;
  }, [report]);
  if (error)
    return (
      <div className="page">
        <div className="error-panel">
          <ShieldAlert />
          {error}
          <Link to="/">Return to workspace</Link>
        </div>
      </div>
    );
  if (!analysis)
    return (
      <div className="loading-view">
        <LoaderCircle className="spin" /> Loading analysis snapshot…
      </div>
    );
  const tabs = [
    ["overview", "Snapshot"],
    ["project", "Project Overview"],
    ["architecture", "Architecture"],
    ["impact", "Change Impact"],
    ["recommendations", "Recommended Improvements"],
    ["files", "Files"],
    ["symbols", "Code structure"],
    ["findings", "Findings"],
    ["ask", "Ask RepoGuard"],
    ["report", "Intelligence report"],
  ];
  const profileSections = [
    { title: "Purpose and stack", categories: ["purpose", "users", "stack"] },
    {
      title: "Observed structure and behavior",
      categories: [
        "entry_point",
        "module",
        "relationship",
        "api",
        "data",
        "feature",
      ],
    },
    {
      title: "Tests and delivery",
      categories: ["testing", "ci", "deployment", "documentation"],
    },
    {
      title: "Security observations and limitations",
      categories: ["security", "limitation", "unknown"],
    },
  ];
  async function openCitation(
    path: string,
    startLine?: number,
    endLine?: number,
  ) {
    const requestId = citationRequestId.current + 1;
    citationRequestId.current = requestId;
    setCitationPreview(null);
    setCitationError("");
    setCitationTarget({ path, startLine, endLine });
    setCitationLoading(true);
    try {
      const preview = await api.fileContent(id, path);
      if (preview.path !== path) {
        throw new Error(
          "The source response did not match the selected citation.",
        );
      }
      if (citationRequestId.current === requestId) {
        setCitationPreview(preview);
      }
    } catch (e) {
      if (citationRequestId.current === requestId) {
        setCitationError(
          describeRequestError(e, "Could not load cited source"),
        );
      }
    } finally {
      if (citationRequestId.current === requestId) {
        setCitationLoading(false);
      }
    }
  }
  async function ask(e: FormEvent) {
    e.preventDefault();
    setSubmittedQuestion(question);
    setAnswer(null);
    setAsking(true);
    try {
      const consent = allowExternal;
      setAllowExternal(false);
      setAnswer(await api.ask(id, question, consent));
    } catch (e) {
      setAnswer({
        answer: describeRequestError(e, "Request failed"),
        citations: [],
        mode: "error",
        retrieval_mode: "lexical",
        generation_mode: "none",
        provider_status: "error",
        provider_name: "local",
        provider_message: "The Q&A request failed.",
        evidence_sufficient: false,
      });
    } finally {
      setAsking(false);
    }
  }
  const citationRangeRequested = Boolean(
    citationTarget?.startLine !== undefined ||
      citationTarget?.endLine !== undefined,
  );
  const citationRangeValid = Boolean(
    citationPreview &&
      citationTarget &&
      citationPreview.path === citationTarget.path &&
      Number.isInteger(citationTarget.startLine) &&
      Number.isInteger(citationTarget.endLine) &&
      citationTarget.startLine! >= 1 &&
      citationTarget.endLine! >= citationTarget.startLine! &&
      citationPreview.line_count !== null &&
      citationTarget.endLine! <= citationPreview.line_count,
  );
  const citationRangeCovered = Boolean(
    citationRangeValid &&
      citationPreview &&
      citationTarget?.startLine &&
      citationTarget.endLine &&
      chunksCoverRange(
        citationPreview,
        citationTarget.startLine,
        citationTarget.endLine,
      ),
  );
  return (
    <div className="page analysis-page">
      <div className="analysis-heading">
        <div>
          <div className="eyebrow">
            <Activity size={14} />
            {analysis.is_demo ? " OFFLINE DEMONSTRATION" : " ANALYSIS SNAPSHOT"}
          </div>
          <h1 className="repo-title">
            <Github size={27} />
            {analysis.owner}
            <span>/</span>
            {analysis.name}
          </h1>
          <a
            className="commit-line"
            href={analysis.is_demo ? undefined : analysis.url}
            target="_blank"
            rel="noreferrer"
          >
            {analysis.is_demo ? "Bundled offline fixture" : analysis.url}{" "}
            <span>·</span> <code>{analysis.commit_sha.slice(0, 12)}</code>{" "}
            <span>·</span> branch: {analysis.default_branch}
          </a>
        </div>
        <div className="download-menu">
          <a className="outline-button" href={`/api/analyses/${id}/report.md`}>
            <ArrowDownToLine size={15} /> Export report
          </a>
          <a className="json-link" href={`/api/analyses/${id}/report.json`}>
            JSON
          </a>
        </div>
      </div>
      {analysis.is_demo && (
        <div className="offline-demo-banner" role="note">
          Offline demonstration data: generated locally from bundled fixture
          source. This is not a live GitHub analysis and is not stored in
          analysis history.
        </div>
      )}
      <div className="snapshot-banner">
        <span className="status-dot" /> Completed <span>·</span>{" "}
        {new Date(analysis.analyzed_at).toLocaleString()} <span>·</span>{" "}
        {(analysis.duration_ms / 1000).toFixed(1)}s <span>·</span> Snapshot{" "}
        <code>{analysis.commit_sha.slice(0, 8)}</code>
      </div>
      <div className="workspace-toolbar">
        <div
          className="explanation-mode"
          role="group"
          aria-label="Explanation detail"
        >
          <span>Explanation</span>
          {(["beginner", "developer"] as const).map((mode) => (
            <button
              key={mode}
              aria-pressed={explanationMode === mode}
              className={explanationMode === mode ? "selected" : ""}
              onClick={() => setExplanationMode(mode)}
            >
              {mode === "beginner" ? "Beginner" : "Developer"}
            </button>
          ))}
        </div>
        <span className="workspace-proof">
          <Shield size={13} /> Snapshot-scoped evidence
        </span>
      </div>
      <div className="tabs" role="tablist" aria-label="Repository views">
        {tabs.map(([key, label]) => (
          <button
            key={key}
            className={tab === key ? "selected" : ""}
            onClick={() => setTab(key)}
            role="tab"
            data-view={key}
            tabIndex={tab === key ? 0 : -1}
            onKeyDown={(event) => {
              if (
                !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)
              )
                return;
              event.preventDefault();
              const index = tabs.findIndex((item) => item[0] === key);
              const next =
                event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? tabs.length - 1
                    : (index +
                        (event.key === "ArrowRight" ? 1 : -1) +
                        tabs.length) %
                      tabs.length;
              setTab(tabs[next][0]);
              requestAnimationFrame(() =>
                document
                  .querySelector<HTMLButtonElement>(
                    `[data-view="${tabs[next][0]}"]`,
                  )
                  ?.focus(),
              );
            }}
            aria-selected={tab === key}
          >
            {label}
            {key === "findings" && (
              <span className="tab-count">
                {report?.findings.length ?? analysis.findings.length}
              </span>
            )}
          </button>
        ))}
      </div>
      {(citationPreview || citationError || citationLoading) && (
        <section
          className="source-preview citation-source-preview"
          ref={citationPanelRef}
          aria-live="polite"
          aria-labelledby="citation-preview-title"
        >
          <div className="preview-heading">
            <FileCode2 size={14} />
            <h3 id="citation-preview-title">Source evidence</h3>
            {citationTarget && <code>{citationTarget.path}</code>}
            <button
              type="button"
              onClick={() => {
                citationRequestId.current += 1;
                setCitationLoading(false);
                setCitationPreview(null);
                setCitationTarget(null);
                setCitationError("");
              }}
              aria-label="Close source evidence"
            >
              ×
            </button>
          </div>
          {citationLoading && (
            <p className="preview-note" role="status">
              Loading source excerpts for {citationTarget?.path}…
            </p>
          )}
          {citationError && (
            <p className="preview-note" role="alert">
              {citationError}
            </p>
          )}
          {citationPreview && citationTarget && !citationLoading && (
            <>
              {citationRangeRequested && (
                <p className="citation-target-note">
                  {!citationRangeValid
                    ? "The cited line range is invalid for this saved file; no lines are highlighted."
                    : citationRangeCovered
                      ? `Cited lines ${citationTarget.startLine}–${citationTarget.endLine} are highlighted below.`
                      : `Cited lines ${citationTarget.startLine}–${citationTarget.endLine} are not present in the stored excerpts.`}
                </p>
              )}
              {citationPreview.chunks.length ? (
                citationPreview.chunks.map((chunk) => (
                  <div
                    className="source-chunk"
                    key={`${chunk.start_line}-${chunk.end_line}`}
                  >
                    <small>
                      Lines {chunk.start_line}–{chunk.end_line}
                    </small>
                    <pre>
                      {sourceLines(chunk.text).map((line, index) => {
                        const lineNumber = chunk.start_line + index;
                        const highlighted = Boolean(
                          citationTarget.path === citationPreview.path &&
                            citationRangeValid &&
                            citationTarget.startLine !== undefined &&
                            citationTarget.endLine !== undefined &&
                            lineNumber >= citationTarget.startLine &&
                            lineNumber <= citationTarget.endLine,
                        );
                        return (
                          <span
                            className={`source-line${highlighted ? " cited" : ""}`}
                            key={lineNumber}
                          >
                            <span className="source-line-number">
                              {lineNumber}
                            </span>
                            <code>{line || " "}</code>
                          </span>
                        );
                      })}
                    </pre>
                  </div>
                ))
              ) : (
                <p className="preview-note">
                  {citationPreview.line_count === 0
                    ? "This source file is empty."
                    : "No text excerpts are available for this file."}
                </p>
              )}
              {citationPreview.truncated && (
                <p className="preview-note">
                  Preview is limited to indexed excerpts from this snapshot.
                </p>
              )}
            </>
          )}
        </section>
      )}
      {tab === "overview" && (
        <>
          <div className="stats-row analysis-stats">
            <Stat
              icon={<FileCode2 />}
              label="Files indexed"
              value={analysis.file_count.toLocaleString()}
              detail={`${(analysis.total_bytes / 1024).toFixed(1)} KB source analyzed`}
            />
            <Stat
              icon={<Braces />}
              label="Symbols extracted"
              value={analysis.symbols.length.toLocaleString()}
              detail="functions · classes · imports"
            />
            <Stat
              icon={<ShieldAlert />}
              label="Raw tool records"
              value={analysis.findings.length.toLocaleString()}
              detail="Ruff + Bandit; test and config files included"
            />
          </div>
          <div className="content-grid">
            <section className="panel language-panel">
              <div className="panel-title">
                <div>
                  <h3>Language distribution</h3>
                  <p>Files classified by extension</p>
                </div>
                <Code2 size={18} />
              </div>
              {Object.entries(analysis.languages)
                .sort((a, b) => b[1] - a[1])
                .slice(0, 10)
                .map(([lang, count]) => (
                  <div className="language-row" key={lang}>
                    <span>{lang}</span>
                    <div className="bar-track">
                      <i
                        style={{
                          width: `${Math.max(2, (count / Math.max(1, analysis.file_count)) * 100)}%`,
                        }}
                      />
                    </div>
                    <b>{count}</b>
                  </div>
                ))}
            </section>
            <section className="panel snapshot-panel">
              <div className="panel-title">
                <div>
                  <h3>Snapshot details</h3>
                  <p>Reproducibility metadata</p>
                </div>
                <CircleHelp size={18} />
              </div>
              <Detail
                label="Pinned commit"
                value={analysis.commit_sha.slice(0, 16)}
              />
              <Detail label="Default branch" value={analysis.default_branch} />
              <Detail
                label="Analysis duration"
                value={`${analysis.duration_ms} ms`}
              />
              <Detail
                label="Skipped files"
                value={`${analysis.skipped.length} (limits or unsupported content)`}
              />
              <Detail
                label="Ruff"
                value={analysis.tool_versions.ruff ?? "unavailable"}
              />
              <Detail
                label="Bandit"
                value={analysis.tool_versions.bandit ?? "unavailable"}
              />
              {Object.entries(analysis.analysis_coverage ?? {}).map(
                ([language, status]) => (
                  <Detail
                    key={language}
                    label={`${language} analysis`}
                    value={status.replaceAll("_", " ")}
                  />
                ),
              )}
            </section>
          </div>
          <div className="notice">
            <Shield size={17} />
            <span>
              <strong>Interpret results with context.</strong> Findings come
              from static tools. No repository code was executed. Absence of
              findings does not establish that code is secure.
            </span>
          </div>
        </>
      )}
      {tab === "project" && (
        <section className="panel table-panel profile-panel project-overview">
          <div className="panel-title">
            <div>
              <h3>Project Overview</h3>
              <p>
                Evidence extracted from this pinned snapshot · profile v
                {analysis.project_profile.version}
              </p>
            </div>
            <button className="outline-button" onClick={() => setTab("ask")}>
              Ask a follow-up
            </button>
          </div>
          <ProjectBriefing analysis={analysis} openSource={openCitation} />
          <details className="complete-evidence">
            <summary>Explore all extracted evidence</summary>
            {analysis.project_profile.facts.length === 0 ? (
              <Empty>
                No profile facts could be derived from the indexed files. Check
                supported file coverage or ask about a specific symbol.
              </Empty>
            ) : (
              <div className="profile-sections">
                {profileSections.map((section) => {
                  const facts = analysis.project_profile.facts.filter((fact) =>
                    section.categories.includes(fact.category),
                  );
                  if (facts.length === 0) return null;
                  return (
                    <section key={section.title}>
                      <h4>{section.title}</h4>
                      <div className="profile-facts">
                        {facts.map((fact, i) => (
                          <article
                            className="profile-fact"
                            key={`${fact.category}-${i}`}
                          >
                            <div className="profile-fact-heading">
                              <span className="symbol-kind">
                                {fact.category.replaceAll("_", " ")}
                              </span>
                              <small>{fact.basis}</small>
                            </div>
                            <p>
                              {explanationMode === "beginner"
                                ? `${fact.basis === "documented" ? "The repository documentation states: " : fact.basis === "observed" ? "Source inspection shows: " : fact.basis === "inferred" ? "The available source suggests: " : "The analysis reports: "}${fact.statement}`
                                : fact.statement}
                            </p>
                            {fact.evidence.map((ref, j) => (
                              <button
                                className="citation-link"
                                key={`${ref.path}-${j}`}
                                onClick={() =>
                                  void openCitation(
                                    ref.path,
                                    ref.start_line,
                                    ref.end_line,
                                  )
                                }
                              >
                                {ref.path}:{ref.start_line}-{ref.end_line}
                              </button>
                            ))}
                          </article>
                        ))}
                      </div>
                    </section>
                  );
                })}
                {analysis.project_profile.architecture_diagram && (
                  <details className="diagram-detail">
                    <summary>Observed import relationships</summary>
                    <pre>{analysis.project_profile.architecture_diagram}</pre>
                    <small>
                      Edges represent syntactically extracted imports between
                      indexed modules, not a runtime call graph.
                    </small>
                  </details>
                )}
              </div>
            )}
          </details>
          <div className="notice">
            <CircleHelp size={17} />
            <span>
              Documented claims are labeled “documented”; syntax and metadata
              observations are labeled “observed” or “inferred”. The profile
              does not execute repository code.
            </span>
          </div>
        </section>
      )}
      {(tab === "architecture" || tab === "impact") && (
        <section className="panel table-panel intelligence-workspace">
          <div className="panel-title">
            <div>
              <div className="eyebrow">SOURCE-LINKED INTELLIGENCE</div>
              <h3>
                {tab === "architecture"
                  ? "Architecture & working"
                  : "Change Impact"}
              </h3>
              <p>
                {tab === "architecture"
                  ? "Follow connected paths through the source, one validated relationship at a time."
                  : "Review known callers, routes and dependencies before making a change."}
              </p>
            </div>
            <GitBranch size={23} />
          </div>
          {reportLoading && (
            <div className="loading-view" role="status">
              <LoaderCircle className="spin" />
              Loading validated relationships…
            </div>
          )}
          {reportError && (
            <p className="error-message" role="alert">
              {reportError}
            </p>
          )}
          {report && (
            <>
              {tab === "architecture" ? (
                <WorkflowDiagram
                  edges={report.change_impact_edges}
                  openSource={openCitation}
                />
              ) : (
                <>
                  <label className="impact-select-label">
                    Select a file or function
                    <select
                      value={impactSelection}
                      onChange={(event) =>
                        setImpactSelection(event.target.value)
                      }
                    >
                      <option value="">Choose a component…</option>
                      {impactOptions.map(([value, label]) => (
                        <option value={value} key={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                  {impactSelection ? (
                    <div className="impact-grid">
                      {selectedImpactEdges.map((edge, i) => (
                        <article className="flow-step" key={i}>
                          <span>
                            {edge.relationship === "route_binding"
                              ? "Related route"
                              : edge.relationship === "import"
                                ? "Import dependency · inferred impact"
                                : edge.target_node ===
                                      impactSelection.slice(7) ||
                                    edge.target_file ===
                                      impactSelection.slice(5)
                                  ? "Known caller"
                                  : "Known dependency"}
                          </span>
                          <p>
                            {edge.source_node} &rarr; {edge.target_node}
                          </p>
                          <small>{edge.explanation}</small>
                          <Evidence
                            references={edge.evidence}
                            openSource={openCitation}
                          />
                        </article>
                      ))}
                    </div>
                  ) : (
                    <div className="inline-empty">
                      <Layers />
                      Select a component to inspect its supported connections.
                    </div>
                  )}
                  <p className="muted-copy">
                    This bounded static view cannot establish complete impact or
                    runtime reachability.
                  </p>
                </>
              )}
              <details className="complete-evidence">
                <summary>
                  Complete validated graph · {report.change_impact_edges.length}{" "}
                  relationships
                </summary>
                {report.change_impact_edges.map((edge, i) => (
                  <div className="graph-inventory" key={i}>
                    <span className="evidence-badge">
                      {edge.relationship === "import"
                        ? "Import · not a call"
                        : edge.relationship.replaceAll("_", " ")}
                    </span>
                    <p>
                      {edge.source_node} &rarr; {edge.target_node}
                    </p>
                    <Evidence
                      references={edge.evidence}
                      openSource={openCitation}
                    />
                  </div>
                ))}
              </details>
            </>
          )}
        </section>
      )}
      {tab === "recommendations" && (
        <section className="panel table-panel profile-panel recommendations-panel">
          <div className="panel-title">
            <div>
              <h3>Recommended Improvements</h3>
              <p>
                Review suggestions derived from saved analyzer output and
                detected coverage.
              </p>
            </div>
            <span className="count-badge">
              {analysis.recommendations.length} suggestions
            </span>
          </div>
          <p className="muted-copy">
            P0 means an independently verified critical defect; this automated
            profile does not assign P0. P1 and P2 reflect tool severity, while
            P3 is a lower severity review item. Tool reports are not confirmed
            vulnerabilities.
          </p>
          {analysis.recommendations.length === 0 ? (
            <Empty>
              No code-specific recommendations are supported by this snapshot.
              This does not mean the repository has no issues.
            </Empty>
          ) : (
            <div className="profile-facts">
              {analysis.recommendations.map((item, i) => (
                <article
                  className="profile-fact recommendation recommendation-card"
                  key={`${item.title}-${i}`}
                >
                  <div className="profile-fact-heading">
                    <span
                      className={`priority-badge ${item.priority.toLowerCase()}`}
                    >
                      {item.priority}
                    </span>
                    <strong>{item.title}</strong>
                    <small>{item.category.replaceAll("_", " ")}</small>
                  </div>
                  <p>{item.problem}</p>
                  <p>
                    <b>Why it matters:</b> {item.why_it_matters}
                  </p>
                  <p>
                    <b>Recommended change:</b> {item.recommended_change}
                  </p>
                  <p>
                    <b>Verify:</b> {item.verification}
                  </p>
                  {item.evidence.map((ref, j) => (
                    <button
                      className="citation-link"
                      key={`${ref.path}-${j}`}
                      onClick={() =>
                        void openCitation(
                          ref.path,
                          ref.start_line,
                          ref.end_line,
                        )
                      }
                    >
                      {ref.path}:{ref.start_line}-{ref.end_line}
                    </button>
                  ))}
                </article>
              ))}
            </div>
          )}
        </section>
      )}
      {tab === "report" && (
        <section className="panel table-panel intelligence-report">
          {reportLoading && (
            <div className="empty-state">
              <LoaderCircle className="spin" /> Preparing snapshot report…
            </div>
          )}
          {reportError && (
            <div className="error-panel">
              {reportError}
              <button
                className="outline-button"
                onClick={() => {
                  setReportError("");
                  setReportLoading(true);
                  void api
                    .intelligenceReport(id)
                    .then(setReport)
                    .catch((e) =>
                      setReportError(
                        describeRequestError(e, "Could not load report."),
                      ),
                    )
                    .finally(() => setReportLoading(false));
                }}
              >
                Retry
              </button>
            </div>
          )}
          {report && (
            <>
              <nav
                className="report-navigation screen-only"
                aria-label="Report sections"
              >
                {[
                  "Overview",
                  "Architecture",
                  "Codebase",
                  "Risks",
                  "Next actions",
                ].map((label, index) => (
                  <a href={`#report-section-${index + 1}`} key={label}>
                    <span>0{index + 1}</span>
                    {label}
                  </a>
                ))}
              </nav>
              <section
                id="report-section-1"
                className="report-page report-page-overview"
              >
                <h4 className="report-page-title">01 · Project overview</h4>
                <div className="panel-title report-actions">
                  <div>
                    <small className="report-brand">RepoGuard AI</small>
                    <h3>
                      {report.owner}/{report.name} · Intelligence report
                    </h3>
                    <p>
                      Snapshot <code>{report.commit_sha.slice(0, 12)}</code> ·
                      generated from persisted analysis evidence
                    </p>
                  </div>
                  <button
                    className="outline-button"
                    onClick={() => window.print()}
                  >
                    <ArrowDownToLine size={15} /> Print / Save as PDF
                  </button>
                  <a
                    className="outline-button"
                    href={`/api/analyses/${id}/report.md`}
                  >
                    Markdown
                  </a>
                  <a
                    className="outline-button"
                    href={`/api/analyses/${id}/report.json`}
                  >
                    JSON
                  </a>
                </div>
                <div className="report-section">
                  <h4>What this project does</h4>
                  <p>
                    {report.purpose
                      ? `In plain language: ${report.purpose.statement}`
                      : "This snapshot does not provide enough evidence to explain the project purpose."}
                  </p>
                  {report.purpose?.evidence.map((ref, i) => (
                    <button
                      className="citation-link"
                      key={`${ref.path}-${i}`}
                      onClick={() =>
                        void openCitation(
                          ref.path,
                          ref.start_line,
                          ref.end_line,
                        )
                      }
                    >
                      {ref.path}:{ref.start_line}-{ref.end_line}
                    </button>
                  ))}
                </div>
                <div className="report-section report-overview-meta">
                  <h4>Repository snapshot</h4>
                  <p>
                    <b>Repository:</b> {report.owner}/{report.name} ·{" "}
                    <b>Owner:</b> {report.owner}
                  </p>
                  <p>
                    <b>URL:</b>{" "}
                    <a
                      href={report.repository_url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {report.repository_url}
                    </a>
                  </p>
                  <p>
                    <b>Commit:</b> <code>{report.commit_sha}</code> ·{" "}
                    <b>Branch:</b> {report.default_branch || "not recorded"}
                  </p>
                  <p>
                    <b>Analyzed:</b>{" "}
                    {new Date(report.analyzed_at).toLocaleString()} ·{" "}
                    <b>Snapshot:</b> {id}
                    {report.is_demo ? " · Offline demonstration" : ""}
                  </p>
                  <p>
                    <b>Languages:</b>{" "}
                    {Object.entries(report.languages)
                      .map(([language, count]) => `${language} (${count})`)
                      .join(", ") || "not established"}
                  </p>
                </div>
                <div className="report-section">
                  <h4>Technology and main features</h4>
                  <div className="screen-only">
                    {reportStackFacts.slice(0, 8).map((fact, index) => (
                      <article
                        className="report-fact"
                        key={`overview-stack-${index}`}
                      >
                        <p>
                          {explanationMode === "beginner"
                            ? `Technology observed or documented: ${fact.statement}`
                            : fact.statement}
                        </p>
                        {fact.evidence.map((ref, refIndex) => (
                          <button
                            className="citation-link"
                            key={`${ref.path}-${refIndex}`}
                            onClick={() =>
                              void openCitation(
                                ref.path,
                                ref.start_line,
                                ref.end_line,
                              )
                            }
                          >
                            {ref.path}:{ref.start_line}-{ref.end_line}
                          </button>
                        ))}
                      </article>
                    ))}
                    {reportStackFacts.length > 8 && (
                      <details className="report-stack-details">
                        <summary>
                          Show all {reportStackFacts.length} manifest, language,
                          and dependency facts
                        </summary>
                        {reportStackFacts.slice(8).map((fact, index) => (
                          <article
                            className="report-fact"
                            key={`overview-stack-additional-${index}`}
                          >
                            <p>{fact.statement}</p>
                            {fact.evidence.map((ref, refIndex) => (
                              <button
                                className="citation-link"
                                key={`${ref.path}-${refIndex}`}
                                onClick={() =>
                                  void openCitation(
                                    ref.path,
                                    ref.start_line,
                                    ref.end_line,
                                  )
                                }
                              >
                                {ref.path}:{ref.start_line}-{ref.end_line}
                              </button>
                            ))}
                          </article>
                        ))}
                      </details>
                    )}
                  </div>
                  <article className="report-fact print-only technology-summary">
                    <p>
                      <b>Languages:</b>{" "}
                      {Object.entries(report.languages)
                        .map(([language, count]) => `${language} (${count})`)
                        .join(", ") || "not established"}
                    </p>
                    <p>
                      <b>Key declared dependencies:</b>{" "}
                      {reportKeyDependencies
                        .map((item) => item.name)
                        .join(", ") ||
                        "not established from the saved manifest evidence"}
                      {reportDeclaredDependencies.length >
                        reportKeyDependencies.length &&
                        `; ${reportDeclaredDependencies.length - reportKeyDependencies.length} other declared dependencies remain in the interactive report and JSON`}
                    </p>
                    <p>
                      <b>Recorded analyzers and parsers:</b>{" "}
                      {Object.entries(report.tools)
                        .map(([tool, version]) => `${tool} ${version}`)
                        .join(", ") || "none recorded"}
                    </p>
                    {[
                      ...reportKeyDependencies.flatMap(
                        (item) => item.fact.evidence,
                      ),
                    ]
                      .slice(0, 8)
                      .map((ref, index) => (
                        <button
                          className="citation-link"
                          key={`${ref.path}-${ref.start_line}-${index}`}
                          onClick={() =>
                            void openCitation(
                              ref.path,
                              ref.start_line,
                              ref.end_line,
                            )
                          }
                        >
                          {ref.path}:{ref.start_line}-{ref.end_line}
                        </button>
                      ))}
                  </article>
                  {reportFeatureGroups.map((group) => (
                    <article
                      className="report-fact"
                      key={`overview-feature-${group.title}`}
                    >
                      <strong>{group.title}</strong>
                      <ul>
                        {[...group.operations].slice(0, 4).map((operation) => (
                          <li key={operation}>{operation}</li>
                        ))}
                      </ul>
                      <p>
                        Observed static route and direct-call evidence; this
                        does not prove runtime success.
                      </p>
                      {group.evidence.slice(0, 6).map((ref, refIndex) => (
                        <button
                          className="citation-link"
                          key={`${ref.path}-${ref.start_line}-${refIndex}`}
                          onClick={() =>
                            void openCitation(
                              ref.path,
                              ref.start_line,
                              ref.end_line,
                            )
                          }
                        >
                          {ref.path}:{ref.start_line}-{ref.end_line}
                        </button>
                      ))}
                    </article>
                  ))}
                  {reportDocumentedFeatures.length > 0 && (
                    <article className="report-fact documented-feature-summary">
                      <strong>
                        Documented capabilities · not source-verified
                      </strong>
                      <ul>
                        {reportDocumentedFeatures.slice(0, 4).map((fact) => (
                          <li key={fact.statement}>{fact.statement}</li>
                        ))}
                      </ul>
                      {[
                        ...new Map(
                          reportDocumentedFeatures
                            .flatMap((fact) => fact.evidence)
                            .map((reference) => [
                              `${reference.path}:${reference.start_line}:${reference.end_line}`,
                              reference,
                            ]),
                        ).values(),
                      ]
                        .slice(0, 6)
                        .map((ref, refIndex) => (
                          <button
                            className="citation-link"
                            key={`${ref.path}-${ref.start_line}-${refIndex}`}
                            onClick={() =>
                              void openCitation(
                                ref.path,
                                ref.start_line,
                                ref.end_line,
                              )
                            }
                          >
                            {ref.path}:{ref.start_line}-{ref.end_line}
                          </button>
                        ))}
                    </article>
                  )}
                  {!report.facts.some((fact) => fact.category === "stack") &&
                    !report.implemented_features.length &&
                    !reportDocumentedFeatures.length && (
                      <p>
                        The snapshot does not establish a technology stack or
                        implemented feature list.
                      </p>
                    )}
                </div>
              </section>
              <section
                id="report-section-2"
                className="report-page report-page-architecture"
              >
                <h4 className="report-page-title">
                  02 · Architecture and working
                </h4>
                <div className="report-section">
                  <h4>Evidence-backed application workflows</h4>
                  <WorkflowDiagram
                    edges={report.change_impact_edges}
                    openSource={openCitation}
                  />
                </div>
                <div className="report-section">
                  <h4>Where to start reading</h4>
                  {report.starting_guide.length ? (
                    <div className="architecture-flow">
                      {report.starting_guide.map((item) => (
                        <article
                          className="flow-step"
                          key={`${item.order}-${item.path}`}
                        >
                          <span>
                            {item.order}. {item.role} · {item.basis}
                          </span>
                          <p>
                            {explanationMode === "beginner"
                              ? `Start with ${item.path} because ${item.reason}`
                              : item.reason}
                          </p>
                          {item.evidence.map((ref, i) => (
                            <button
                              className="citation-link"
                              key={`${ref.path}-${i}`}
                              onClick={() =>
                                void openCitation(
                                  ref.path,
                                  ref.start_line,
                                  ref.end_line,
                                )
                              }
                            >
                              {ref.path}:{ref.start_line}-{ref.end_line}
                            </button>
                          ))}
                        </article>
                      ))}
                    </div>
                  ) : (
                    <p>
                      No file had enough validated structural evidence to
                      recommend a starting point.
                    </p>
                  )}
                  {report.starting_guide_note && (
                    <small>{report.starting_guide_note}</small>
                  )}
                </div>
                <div className="report-section screen-only">
                  <ReportFactSection
                    title="Detailed API and interaction evidence"
                    facts={report.user_interactions}
                    openCitation={openCitation}
                    empty="The snapshot does not establish a user-facing interaction flow."
                    mode={explanationMode}
                  />
                </div>
                <div className="report-section screen-only">
                  <h4>Main processing flow</h4>
                  {reportExecutionFacts.length ? (
                    <div className="architecture-flow">
                      {reportExecutionFacts.slice(0, 12).map((fact, i) => (
                        <article
                          className="flow-step"
                          key={`${fact.statement}-${i}`}
                        >
                          <span>
                            {fact.basis === "inferred"
                              ? "Inferred relationship"
                              : fact.statement.startsWith(
                                    "Static route binding:",
                                  )
                                ? explanationMode === "beginner"
                                  ? "Route connected to handler"
                                  : "Python route binding"
                                : fact.statement.startsWith(
                                      "Static frontend request binding:",
                                    )
                                  ? "Frontend request matches backend route"
                                  : explanationMode === "beginner"
                                    ? "Handler calls local code"
                                    : "Python direct call"}
                          </span>
                          <p>
                            {explanationMode === "beginner" &&
                            fact.statement.startsWith("Static route binding:")
                              ? `The source connects this web route to a handler: ${fact.statement.slice("Static route binding: ".length)}`
                              : explanationMode === "beginner" &&
                                  fact.statement.startsWith(
                                    "Static direct call:",
                                  )
                                ? `This function directly calls another local function: ${fact.statement.slice("Static direct call: ".length)}`
                                : explanationMode === "beginner" &&
                                    fact.statement.startsWith(
                                      "Static frontend request binding:",
                                    )
                                  ? `The frontend helper sends a request whose method and path match this backend handler in source: ${fact.statement.slice("Static frontend request binding: ".length)}`
                                  : fact.statement}
                          </p>
                          {fact.evidence.map((ref, j) => (
                            <button
                              className="citation-link"
                              key={`${ref.path}-${j}`}
                              onClick={() =>
                                void openCitation(
                                  ref.path,
                                  ref.start_line,
                                  ref.end_line,
                                )
                              }
                            >
                              {ref.path}:{ref.start_line}-{ref.end_line}
                            </button>
                          ))}
                        </article>
                      ))}
                      {reportExecutionFacts.length > 12 && (
                        <small>
                          {reportExecutionFacts.length - 12} additional
                          validated route/call relationships remain available in
                          Change Impact and JSON.
                        </small>
                      )}
                    </div>
                  ) : (
                    <p>
                      The available source does not establish an end-to-end
                      processing flow. No diagram is shown in place of missing
                      evidence.
                    </p>
                  )}
                  <small>
                    These are static source relationships, not a runtime call
                    graph. Python route bindings and direct calls are traced
                    only when indexed source is complete; dynamic dispatch and
                    JavaScript/TypeScript call chains are not resolved.
                  </small>
                </div>
                <div className="report-section screen-only">
                  <h4>Dependencies visible from imports</h4>
                  {reportImportFacts.length ? (
                    <>
                      {reportImportFacts.slice(0, 6).map((fact, index) => (
                        <article
                          className="flow-step"
                          key={`import-${index}-${fact.statement}`}
                        >
                          <span>Static import · not proof of invocation</span>
                          <p>{fact.statement}</p>
                          {fact.evidence.map((reference, referenceIndex) => (
                            <button
                              className="citation-link"
                              key={`${reference.path}-${referenceIndex}`}
                              onClick={() =>
                                void openCitation(
                                  reference.path,
                                  reference.start_line,
                                  reference.end_line,
                                )
                              }
                            >
                              {reference.path}:{reference.start_line}-
                              {reference.end_line}
                            </button>
                          ))}
                        </article>
                      ))}
                      {reportImportFacts.length > 6 && (
                        <small>
                          {reportImportFacts.length - 6} additional imports are
                          available in Change Impact and JSON.
                        </small>
                      )}
                    </>
                  ) : (
                    <p>No local import relationships were resolved.</p>
                  )}
                </div>
                <div className="report-section interactive-impact">
                  <h4>Change impact</h4>
                  <p>
                    Select a file or extracted function to inspect known static
                    relationships that may matter if it changes.
                  </p>
                  <label className="impact-select-label">
                    Source file or function
                    <select
                      value={impactSelection}
                      onChange={(event) =>
                        setImpactSelection(event.target.value)
                      }
                      disabled={!impactOptions.length}
                    >
                      <option value="">Choose a file or function</option>
                      {impactOptions.map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                  {!impactOptions.length ? (
                    <p>
                      The snapshot has no validated route, direct-call, or
                      resolvable local-import relationships for impact analysis.
                    </p>
                  ) : impactSelection && selectedImpactEdges.length ? (
                    <div className="architecture-flow">
                      {selectedImpactEdges.map((edge, i) => {
                        const [kind, ...parts] = impactSelection.split(":");
                        const selected = parts.join(":");
                        const isSymbol = kind === "symbol";
                        const incoming = isSymbol
                          ? edge.target_node === selected
                          : edge.target_file === selected &&
                            edge.source_file !== selected;
                        const direction =
                          edge.source_file === edge.target_file && !isSymbol
                            ? "Within selected file"
                            : incoming
                              ? "Known caller or route"
                              : "Known dependency";
                        return (
                          <article
                            className="flow-step"
                            key={`${edge.relationship}-${edge.source_node}-${edge.target_node}-${i}`}
                          >
                            <span>
                              {direction} ·{" "}
                              {edge.impact_basis === "direct_static"
                                ? "Observed static link"
                                : "Inferred impact"}
                            </span>
                            <p>
                              {explanationMode === "beginner"
                                ? `${edge.source_node} connects to ${edge.target_node}. ${edge.explanation}`
                                : `${edge.relationship}: ${edge.source_node} → ${edge.target_node}. ${edge.explanation}`}
                            </p>
                            {edge.evidence.map((ref, j) => (
                              <button
                                className="citation-link"
                                key={`${ref.path}-${j}`}
                                onClick={() =>
                                  void openCitation(
                                    ref.path,
                                    ref.start_line,
                                    ref.end_line,
                                  )
                                }
                              >
                                {ref.path}:{ref.start_line}-{ref.end_line}
                              </button>
                            ))}
                          </article>
                        );
                      })}
                    </div>
                  ) : impactSelection ? (
                    <p>
                      No validated relationship was found for this selection.
                      The analysis may be incomplete or the dependency may be
                      dynamic.
                    </p>
                  ) : (
                    <p>
                      Select an item to see its known incoming and outgoing
                      relationships.
                    </p>
                  )}
                  <small>
                    This is a bounded static view of extracted relationships,
                    not a complete dependency graph or proof of runtime impact.
                  </small>
                </div>
                <div className="report-section screen-only">
                  <h4>Known static relationships</h4>
                  {reportExecutionEdges.length ? (
                    reportExecutionEdges.slice(0, 16).map((edge, index) => (
                      <article
                        className="flow-step"
                        key={`print-impact-${edge.source_node}-${edge.target_node}-${index}`}
                      >
                        <strong>
                          {edge.impact_basis === "direct_static"
                            ? "Observed static link"
                            : "Inferred dependency"}{" "}
                          · {edge.relationship}
                        </strong>
                        <p>
                          {edge.source_node} → {edge.target_node}.{" "}
                          {edge.explanation}
                        </p>
                        <p>
                          {edge.evidence
                            .map(
                              (reference) =>
                                `${reference.path}:${reference.start_line}-${reference.end_line}`,
                            )
                            .join("; ")}
                        </p>
                      </article>
                    ))
                  ) : (
                    <p>
                      No validated route or direct-call relationships were
                      available.
                    </p>
                  )}
                  {reportExecutionEdges.length > 16 && (
                    <p>
                      {reportExecutionEdges.length - 16} additional route or
                      direct-call relationships are available in Change Impact
                      and JSON.
                    </p>
                  )}
                  <small>
                    Static relationships help guide review; they do not prove
                    runtime execution or complete impact.
                  </small>
                </div>
                <div className="print-only report-section">
                  <h4>Static imports (dependencies, not calls)</h4>
                  {reportImportFacts.length ? (
                    reportImportFacts.slice(0, 6).map((fact, index) => (
                      <p key={`print-import-${index}`}>
                        {fact.statement}{" "}
                        {fact.evidence
                          .map(
                            (reference) =>
                              `${reference.path}:${reference.start_line}-${reference.end_line}`,
                          )
                          .join("; ")}
                      </p>
                    ))
                  ) : (
                    <p>No local imports were resolved.</p>
                  )}
                  {reportImportFacts.length > 6 && (
                    <small>
                      {reportImportFacts.length - 6} additional imports remain
                      available in the interactive report and JSON export.
                    </small>
                  )}
                </div>
              </section>
              <section
                id="report-section-3"
                className="report-page report-page-codebase"
              >
                <h4 className="report-page-title">03 · Codebase analysis</h4>
                <ReportFactSection
                  title="Important components and their roles"
                  facts={report.component_facts.filter(
                    (fact) =>
                      fact.category === "module" || fact.category === "data",
                  )}
                  limit={8}
                  openCitation={openCitation}
                  empty="No component responsibilities could be established from the indexed files."
                  mode={explanationMode}
                />
                <div className="report-section screen-only">
                  <ReportFactSection
                    title="Complete implemented-behavior evidence"
                    facts={report.implemented_features}
                    limit={8}
                    openCitation={openCitation}
                    empty="No feature was classified as observed in implementation. Documentation claims are not treated as proof that behavior works."
                    mode={explanationMode}
                  />
                  {reportDocumentedFeatures.length > 0 && (
                    <ReportFactSection
                      title="Full documented-capability evidence"
                      facts={reportDocumentedFeatures}
                      limit={4}
                      openCitation={openCitation}
                      empty="No documentation-only capabilities were detected."
                      mode={explanationMode}
                    />
                  )}
                </div>
                <ReportFactSection
                  title="Needs verification or appears incomplete"
                  facts={report.verification_needed}
                  limit={5}
                  openCitation={openCitation}
                  empty="No specific limitation marker was extracted. Runtime behavior and completeness remain unverified."
                  mode={explanationMode}
                />

                <div className="report-section">
                  <h4>Snapshot size and extracted structure</h4>
                  <p>
                    {report.file_count} files ·{" "}
                    {(report.total_bytes / 1024).toFixed(1)} KB ·{" "}
                    {report.symbols.length} extracted symbols
                  </p>
                  <div className="screen-only">
                    {Object.entries(report.tools).map(([tool, version]) => (
                      <span className="report-chip" key={tool}>
                        {tool}: {version}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="report-section analysis-coverage-summary">
                  <h4>Analysis coverage by capability</h4>
                  <p>
                    <b>Syntax and structure extraction:</b>{" "}
                    {report.symbols.length} symbols were extracted with the
                    recorded language parsers. Structural extraction does not
                    mean that a language was security-scanned.
                  </p>
                  <p>
                    <b>Security and static analysis:</b>{" "}
                    {Object.entries(report.analysis_coverage)
                      .map(
                        ([language, coverage]) =>
                          `${language}: ${coverage.replaceAll("_", " ")}`,
                      )
                      .join(" · ") || "coverage was not recorded"}
                    . A language marked not analyzed has no scanner result in
                    this snapshot.
                  </p>
                  <p>
                    <b>Q&amp;A and embeddings:</b> local lexical source
                    retrieval is separate from static analysis; snapshot
                    embedding status is{" "}
                    {analysis.embedding_status.replaceAll("_", " ")}. An
                    embedding status describes retrieval support, not security
                    coverage.
                  </p>
                </div>
                <div className="report-section">
                  <h4>Selected supporting evidence</h4>
                  {reportSupplementalFacts.length ? (
                    reportSupplementalFacts.map((fact, i) => (
                      <article
                        className="report-fact"
                        key={`${fact.category}-${i}`}
                      >
                        <strong>
                          {fact.category === "testing"
                            ? "Test evidence · not a product capability"
                            : `${fact.category.replaceAll("_", " ")} · ${fact.basis}`}
                        </strong>
                        <p>
                          {fact.category === "testing"
                            ? "This evidence describes tests or fixtures; it does not establish that the tested behavior is active in the application."
                            : explanationMode === "beginner"
                              ? `${fact.basis === "documented" ? "Documentation says: " : fact.basis === "observed" ? "Observed in source: " : "Assessment: "}${fact.statement}`
                              : fact.statement}
                        </p>
                        {fact.evidence.map((ref, j) => (
                          <button
                            className="citation-link"
                            key={`${ref.path}-${j}`}
                            onClick={() =>
                              void openCitation(
                                ref.path,
                                ref.start_line,
                                ref.end_line,
                              )
                            }
                          >
                            {ref.path}:{ref.start_line}-{ref.end_line}
                          </button>
                        ))}
                      </article>
                    ))
                  ) : (
                    <Empty>
                      No additional high-value profile evidence was available.
                    </Empty>
                  )}
                  {report.facts.length > reportSupplementalFacts.length && (
                    <small>
                      The report selects distinct evidence over full symbol,
                      dependency, and test-file inventories. Complete profile
                      facts remain in JSON and the corresponding explorer tabs.
                    </small>
                  )}
                </div>
              </section>
              <section
                id="report-section-4"
                className="report-page report-page-findings"
              >
                <h4 className="report-page-title">04 · Issues and risks</h4>
                <div className="report-section">
                  <h4>Findings and recommendations</h4>
                  <p>
                    {report.findings.length} unique static tool findings
                    (identical repeats combined) ·{" "}
                    {report.recommendations.length} evidence-supported
                    recommendations. Test, fixture, generated, and configuration
                    findings remain visible with their file area.
                  </p>
                  <p>
                    {findingAreaCounts.get("application") ?? 0} application ·{" "}
                    {findingAreaCounts.get("tests") ?? 0} test ·{" "}
                    {findingAreaCounts.get("fixtures") ?? 0} fixture ·{" "}
                    {findingAreaCounts.get("configuration") ?? 0} configuration
                    · {findingAreaCounts.get("generated") ?? 0} generated
                    findings. Contextual findings remain reviewable in the full
                    Findings tab and JSON.
                  </p>
                  {report.highlight_findings.slice(0, 10).map((finding, i) => (
                    <p
                      className="report-finding screen-only"
                      key={`${finding.path}-${finding.rule_id}-${i}`}
                    >
                      <b>
                        {finding.severity.toUpperCase()} · {finding.category} ·{" "}
                        {finding.title}
                      </b>
                      <br />
                      {finding.path}
                      {finding.line ? `:${finding.line}` : ""} —{" "}
                      {finding.message}
                      <br />
                      <small>{finding.area} · manual review required</small>
                    </p>
                  ))}
                  {report.findings.length > 10 && (
                    <button
                      className="outline-button screen-only"
                      onClick={() => setTab("findings")}
                    >
                      Review all {report.findings.length} findings and filters
                    </button>
                  )}
                </div>
                <div className="print-only report-section">
                  <h4>Priority findings</h4>
                  {groupHighlightedFindings(report.highlight_findings).map(
                    (group) => (
                      <article
                        className="intelligence-finding-card print-finding-group"
                        key={`print-${group.source}-${group.ruleId}-${group.path}-${group.severity}-${group.area}`}
                      >
                        <strong>
                          {group.severity.toUpperCase()} · {group.category} ·{" "}
                          {group.ruleId} · {group.area}
                        </strong>
                        <p>
                          {group.items.length === 1
                            ? group.items[0].title
                            : `${group.items.length} distinct findings under this rule and file`}
                        </p>
                        <p>
                          {group.path} ·{" "}
                          {group.items
                            .map((finding) =>
                              finding.line
                                ? `${finding.line}${finding.end_line && finding.end_line !== finding.line ? `-${finding.end_line}` : ""}`
                                : "line unavailable",
                            )
                            .join(", ")}
                          {group.items.length > 1
                            ? " (all distinct locations retained)"
                            : ""}{" "}
                          · {group.source} · manual review required
                        </p>
                        {[
                          ...new Set(
                            group.items.map((finding) => finding.message),
                          ),
                        ].map((message) => (
                          <p key={message}>{message}</p>
                        ))}
                        <p>{group.items[0].recommended_action}</p>
                      </article>
                    ),
                  )}
                  {report.additional_finding_count > 0 && (
                    <p>
                      {report.additional_finding_count} additional contextual or
                      lower-priority findings remain available in the full
                      Findings tab and JSON export. All critical/high and
                      application security findings are included in report
                      highlights.
                    </p>
                  )}
                </div>
              </section>
              <section
                id="report-section-5"
                className="report-page report-page-recommendations"
              >
                <h4 className="report-page-title">
                  05 · Recommendations and conclusion
                </h4>
                <div className="report-section">
                  <h4>Three suggested next actions</h4>
                  {report.top_recommendations.length ? (
                    report.top_recommendations.map((item, i) => (
                      <article
                        className="report-fact"
                        key={`${item.title}-${i}`}
                      >
                        <strong>
                          {item.priority} · {item.title}
                        </strong>
                        <p>{item.problem}</p>
                        <p>
                          <b>Why it matters:</b> {item.why_it_matters}
                        </p>
                        <p>
                          <b>Next step:</b> {item.recommended_change}
                        </p>
                        <p>
                          <b>Verify by:</b> {item.verification}
                        </p>
                        {item.evidence.slice(0, 4).map((ref, j) => (
                          <button
                            className="citation-link"
                            key={`${ref.path}-${j}`}
                            onClick={() =>
                              void openCitation(
                                ref.path,
                                ref.start_line,
                                ref.end_line,
                              )
                            }
                          >
                            {ref.path}:{ref.start_line}-{ref.end_line}
                          </button>
                        ))}
                        {item.evidence.length > 4 && (
                          <small>
                            {item.evidence.length - 4} additional validated
                            source locations remain in the full recommendation
                            data and JSON export.
                          </small>
                        )}
                      </article>
                    ))
                  ) : (
                    <p>
                      No prioritized next actions are supported by this
                      snapshot.
                    </p>
                  )}
                  {report.recommendations.length >
                    report.top_recommendations.length && (
                    <p>
                      {report.recommendations.length -
                        report.top_recommendations.length}{" "}
                      additional evidence-backed recommendations remain
                      available in Recommended Improvements and JSON.
                    </p>
                  )}
                </div>
                <div className="report-section">
                  <h4>Limitations and verification</h4>
                  <ul>
                    {report.limitations.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                  <p>
                    Analysis status: {report.analysis_status}. This report
                    describes static inspection and does not certify security or
                    runtime behavior.
                  </p>
                </div>
                <p className="report-disclaimer">
                  Generated by RepoGuard AI · {report.owner}/{report.name} ·{" "}
                  {report.commit_sha.slice(0, 12)}. Static inspection does not
                  certify runtime behavior or complete security.
                </p>
              </section>
            </>
          )}
        </section>
      )}
      {tab === "files" && (
        <div className="panel table-panel">
          <div className="panel-title">
            <div>
              <h3>Repository files</h3>
              <p>Paths from the pinned repository snapshot</p>
            </div>
            <span className="count-badge">{analysis.files.length} files</span>
          </div>
          <FileList analysisId={id} files={analysis.files} />
        </div>
      )}
      {tab === "symbols" && (
        <div className="panel table-panel">
          <div className="panel-title">
            <div>
              <h3>Code structure</h3>
              <p>
                Python AST and JavaScript/TypeScript syntax symbols with source
                lines
              </p>
            </div>
            <span className="count-badge">
              {analysis.symbols.length} symbols
            </span>
          </div>
          {analysis.symbols.length === 0 ? (
            <Empty>
              No symbols were extracted from supported Python, JavaScript, or
              TypeScript files. Unsupported and malformed files are skipped
              safely.
            </Empty>
          ) : (
            <div className="symbol-list">
              {analysis.symbols.map((s, i) => (
                <div
                  className="symbol-row"
                  key={`${s.path}-${s.start_line}-${i}`}
                >
                  <span className={`symbol-kind ${s.kind}`}>{s.kind}</span>
                  <strong>{s.name}</strong>
                  <code>
                    {s.path}:{s.start_line}-{s.end_line}
                  </code>
                  {s.summary && <small>{s.summary}</small>}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      {tab === "findings" && (
        <div className="panel table-panel">
          <div className="panel-title">
            <div>
              <h3>Static analysis findings</h3>
              <p>
                Tool reports are review signals, not confirmed defects. Test,
                fixture, generated, and configuration findings are identified
                separately.
              </p>
            </div>
            <div className="filter-box">
              <Search size={15} />
              <input
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="Filter path or rule"
              />
            </div>
          </div>
          {report && (
            <div className="severity-counts">
              {["high", "medium", "low", "info"].map((severity) => (
                <button
                  type="button"
                  aria-pressed={findingSeverity === severity}
                  className={`severity-total severity-${severity}`}
                  key={severity}
                  onClick={() =>
                    setFindingSeverity(
                      findingSeverity === severity ? "all" : severity,
                    )
                  }
                >
                  <span>{severity}</span>
                  <strong>
                    {
                      report.findings.filter(
                        (item) => item.severity.toLowerCase() === severity,
                      ).length
                    }
                  </strong>
                </button>
              ))}
            </div>
          )}
          <div className="finding-filters" aria-label="Finding filters">
            <label>
              Severity
              <select
                value={findingSeverity}
                onChange={(event) => setFindingSeverity(event.target.value)}
              >
                <option value="all">All</option>
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
                <option value="info">Info</option>
              </select>
            </label>
            <label>
              Category
              <select
                value={findingCategory}
                onChange={(event) => setFindingCategory(event.target.value)}
              >
                <option value="all">All</option>
                <option value="security">Security</option>
                <option value="correctness">Correctness</option>
                <option value="quality">Code quality</option>
                <option value="configuration">Configuration</option>
                <option value="other">Other</option>
              </select>
            </label>
            <label>
              File area
              <select
                value={findingArea}
                onChange={(event) => setFindingArea(event.target.value)}
              >
                <option value="all">All areas</option>
                <option value="application">Application</option>
                <option value="tests">Tests</option>
                <option value="fixtures">Fixtures</option>
                <option value="generated">Generated</option>
                <option value="configuration">Configuration</option>
                <option value="unknown">Unverified path</option>
              </select>
            </label>
          </div>
          {reportLoading && (
            <div className="answer-loading" role="status">
              <LoaderCircle className="spin" size={16} /> Classifying findings
              from this saved snapshot…
            </div>
          )}
          {reportError && (
            <div className="error-panel" role="alert">
              {reportError}
              <button
                className="outline-button"
                onClick={() => {
                  setReportError("");
                  setReportLoading(true);
                  void api
                    .intelligenceReport(id)
                    .then(setReport)
                    .catch((e) =>
                      setReportError(
                        describeRequestError(e, "Could not load findings."),
                      ),
                    )
                    .finally(() => setReportLoading(false));
                }}
              >
                Retry
              </button>
            </div>
          )}
          {!reportLoading && report && visibleReportFindings.length === 0 ? (
            <Empty>
              No findings match the selected filters.{" "}
              {Object.entries(report.analysis_coverage)
                .map(
                  ([language, coverage]) =>
                    `${language}: ${coverage.replaceAll("_", " ")}`,
                )
                .join(" · ")}
            </Empty>
          ) : report && !reportLoading ? (
            <>
              <p className="finding-summary" aria-live="polite">
                Showing{" "}
                {showAllFindings
                  ? visibleReportFindings.length
                  : Math.min(12, visibleReportFindings.length)}{" "}
                of {visibleReportFindings.length} matching findings (
                {report.findings.length} total). Security reports are retained
                in the full list.
              </p>
              <div className="finding-list">
                {groupedFindings.map((severityGroup) => (
                  <section
                    className="finding-group"
                    key={severityGroup.severity}
                  >
                    <h4>{severityGroup.severity.toUpperCase()} severity</h4>
                    {severityGroup.categories.map((categoryGroup) => (
                      <div key={categoryGroup.category}>
                        <h5>{categoryGroup.category}</h5>
                        {categoryGroup.items.map((finding, i) => (
                          <article
                            className="intelligence-finding-card"
                            key={`${finding.source}-${finding.rule_id}-${finding.path}-${finding.line}-${i}`}
                          >
                            <div className="finding-card-heading">
                              <span
                                className={`severity ${finding.severity.toLowerCase()}`}
                              >
                                {finding.severity.toUpperCase()}
                              </span>
                              <strong>{finding.title}</strong>
                              <span className="finding-tag">
                                {finding.area}
                              </span>
                              <span
                                className={`finding-tag ${finding.actionability}`}
                              >
                                {finding.actionability === "actionable"
                                  ? "Prioritized review"
                                  : "Contextual"}
                              </span>
                            </div>
                            <p>{finding.message}</p>
                            <p className="finding-provenance">
                              {finding.source} · {finding.rule_id} ·{" "}
                              {finding.evidence_status === "tool_report"
                                ? "Tool reported; manual review required"
                                : "Source location could not be validated"}
                              {finding.duplicate_count > 1
                                ? ` · ${finding.duplicate_count} identical records combined`
                                : ""}
                            </p>
                            {finding.evidence_valid ? (
                              <button
                                className="citation-link"
                                onClick={() =>
                                  void openCitation(
                                    finding.path,
                                    finding.line ?? undefined,
                                    finding.end_line ??
                                      finding.line ??
                                      undefined,
                                  )
                                }
                              >
                                {finding.path}:{finding.line}
                                {finding.end_line &&
                                finding.end_line !== finding.line
                                  ? `-${finding.end_line}`
                                  : ""}
                              </button>
                            ) : (
                              <p className="finding-provenance">
                                Unverified location: {finding.path}
                                {finding.line ? `:${finding.line}` : ""}. No
                                source citation is offered.
                              </p>
                            )}
                            <details>
                              <summary>Suggested review and validation</summary>
                              <p>{finding.recommended_action}</p>
                              <p>
                                <strong>Validate:</strong>{" "}
                                {finding.validation_step}
                              </p>
                            </details>
                          </article>
                        ))}
                      </div>
                    ))}
                  </section>
                ))}
              </div>
              {visibleReportFindings.length > 12 && (
                <button
                  className="outline-button"
                  onClick={() => setShowAllFindings((value) => !value)}
                >
                  {showAllFindings
                    ? "Show concise list"
                    : `Show all ${visibleReportFindings.length} findings`}
                </button>
              )}
            </>
          ) : !reportLoading && !reportError ? (
            <Empty>No findings are available for this snapshot.</Empty>
          ) : null}
        </div>
      )}
      {tab === "ask" && (
        <div className="chat-layout">
          <section className="panel chat-panel">
            <div className="panel-title">
              <div>
                <h3>
                  <Bot size={18} /> Ask about this repository
                </h3>
                <p>
                  Retrieval is restricted to this pinned snapshot. Relevant,
                  redacted excerpts are sent to the configured provider only
                  when you ask a question; local fallback needs no key.
                </p>
              </div>
            </div>
            <SemanticIndexControls
              key={analysis.id}
              id={analysis.id}
              demo={analysis.is_demo}
            />
            {!answer && !asking && (
              <div className="chat-empty">
                <div className="bot-orb">
                  <Sparkles size={21} />
                </div>
                <strong>Ask a question about the code</strong>
                <p>
                  Try “Where are the main classes defined?” or “Find code
                  related to authentication.”
                </p>
              </div>
            )}
            {submittedQuestion && (
              <div className="user-message">
                <span>YOU</span>
                <p>{submittedQuestion}</p>
              </div>
            )}
            {asking && (
              <div className="answer-loading" role="status">
                <LoaderCircle className="spin" size={16} />
                Searching this saved repository snapshot…
              </div>
            )}
            {answer && (
              <div
                className={`answer-box${answer.evidence_sufficient ? "" : " insufficient"}`}
                aria-live="polite"
              >
                <div className="answer-label">
                  <Sparkles size={14} /> REPOGUARD RESPONSE
                </div>
                <div className="rag-badges" aria-live="polite">
                  <span>Retrieval: {answer.retrieval_mode}</span>
                  <span>
                    Generation: {answer.generation_mode.replaceAll("_", " ")}
                  </span>
                  <span>
                    Provider:{" "}
                    {answer.generation_mode === "none"
                      ? "Answer rejected · citations not trusted"
                      : answer.provider_status === "ready"
                        ? answer.generation_mode === "llm"
                          ? `${answer.provider_name === "custom" ? "AI" : answer.provider_name} used`
                          : `${answer.provider_name === "custom" ? "AI" : answer.provider_name} configured · local answer`
                        : answer.provider_status === "error"
                          ? `${answer.provider_name === "custom" ? "AI provider" : answer.provider_name} unavailable · local fallback`
                          : "Local fallback"}
                  </span>
                  {!answer.evidence_sufficient && (
                    <span>Insufficient evidence</span>
                  )}
                </div>
                <small
                  className={`provider-message${answer.provider_status === "error" ? " provider-message-error" : ""}`}
                  role="status"
                  aria-live="polite"
                >
                  {answer.provider_message}
                </small>
                <CopyButton text={answer.answer} label="Copy answer" />
                <AnswerBody text={answer.answer} />
                {answer.citations.length > 0 && (
                  <div className="citation-section">
                    <strong>Supporting sources</strong>
                    <div className="citations">
                      {answer.citations.map((c, i) => (
                        <button
                          type="button"
                          className="citation-link"
                          key={`${c.path}-${c.start_line}-${i}`}
                          onClick={() =>
                            void openCitation(c.path, c.start_line, c.end_line)
                          }
                        >
                          <FileCode2 size={14} />
                          <code>
                            {c.path}:{c.start_line}-{c.end_line}
                          </code>
                          <small>{c.commit_sha.slice(0, 8)}</small>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
            {externalAIEnabled && (
              <label className="notice">
                <input
                  type="checkbox"
                  checked={allowExternal}
                  onChange={(event) => setAllowExternal(event.target.checked)}
                />{" "}
                Send this question and bounded, redacted repository evidence to
                the configured external AI provider. Redaction may miss
                sensitive content; provider retention terms apply. Leave
                unchecked to use local generation. Consent applies only to this
                question.
              </label>
            )}
            <form className="ask-form" onSubmit={ask}>
              <input
                aria-label="Question about repository"
                maxLength={1000}
                placeholder="Ask a question about this codebase…"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                required
                minLength={3}
              />
              <button disabled={asking} aria-label="Send repository question">
                {asking ? (
                  <LoaderCircle className="spin" size={16} />
                ) : (
                  <ArrowRight size={17} />
                )}
              </button>
            </form>
          </section>
          <aside className="panel prompt-panel">
            <h3>Suggested questions</h3>
            {[
              "What does this repository do?",
              "Explain the architecture.",
              "Where should I start reading the code?",
              "What static analysis findings were detected?",
              "What improvements should I prioritize?",
            ].map((q) => (
              <button key={q} onClick={() => setQuestion(q)}>
                {q}
                <ArrowRight size={14} />
              </button>
            ))}
            <p>
              <Shield size={14} /> Repository content is treated as untrusted
              input. Provider availability is reported with each answer.
            </p>
          </aside>
        </div>
      )}
    </div>
  );
}
function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div className="detail-row">
      <span>{label}</span>
      <code>{value}</code>
    </div>
  );
}
function Empty({ children }: { children: React.ReactNode }) {
  return (
    <div className="inline-empty">
      <Code2 size={20} />
      {children}
    </div>
  );
}

function AnswerBody({ text }: { text: string }) {
  const lines = text.split("\n");
  const blocks: React.ReactNode[] = [];
  const inline = (value: string) =>
    value
      .split(/(`[^`]+`)/g)
      .map((part, i) =>
        part.startsWith("`") && part.endsWith("`") ? (
          <code key={i}>{part.slice(1, -1)}</code>
        ) : (
          part
        ),
      );
  let index = 0;
  while (index < lines.length) {
    const line = lines[index].trim();
    if (line.startsWith("```")) {
      const start = index++;
      const code: string[] = [];
      while (index < lines.length && !lines[index].trim().startsWith("```"))
        code.push(lines[index++]);
      index += 1;
      blocks.push(
        <div className="answer-code" key={start}>
          <CopyButton text={code.join("\n")} label="Copy code" />
          <pre>
            <code>{code.join("\n")}</code>
          </pre>
        </div>,
      );
    } else if (line.startsWith("- ")) {
      const start = index;
      const items: string[] = [];
      while (index < lines.length && lines[index].trim().startsWith("- "))
        items.push(lines[index++].trim().slice(2));
      blocks.push(
        <ul key={start}>
          {items.map((item, i) => (
            <li key={i}>{inline(item)}</li>
          ))}
        </ul>,
      );
    } else {
      if (line) blocks.push(<p key={index}>{inline(line)}</p>);
      index += 1;
    }
  }
  return <div className="answer-body">{blocks}</div>;
}

function FileList({
  analysisId,
  files,
}: {
  analysisId: string;
  files: Analysis["files"];
}) {
  return <RepositoryExplorer analysisId={analysisId} files={files} />;
}
function ReportFactSection({
  title,
  facts,
  limit = 30,
  empty,
  openCitation,
  mode,
}: {
  title: string;
  facts: ProfileFact[];
  limit?: number;
  empty: string;
  openCitation: (
    path: string,
    startLine?: number,
    endLine?: number,
  ) => Promise<void>;
  mode: "beginner" | "developer";
}) {
  return (
    <div className="report-section">
      <h4>{title}</h4>
      {facts.length ? (
        facts.slice(0, limit).map((fact, i) => (
          <article
            className="report-fact"
            key={`${fact.category}-${fact.statement}-${i}`}
          >
            <strong>
              {fact.category.replaceAll("_", " ")} · {fact.basis}
            </strong>
            <p>
              {mode === "beginner"
                ? `${fact.basis === "documented" ? "Documentation says (not runtime-verified): " : fact.basis === "observed" ? "Observed in source: " : fact.basis === "inferred" ? "This is an inference: " : "Not verified: "}${fact.statement}`
                : fact.statement}
            </p>
            {fact.evidence.map((ref, j) => (
              <button
                className="citation-link"
                key={`${ref.path}-${j}`}
                onClick={() =>
                  void openCitation(ref.path, ref.start_line, ref.end_line)
                }
              >
                {ref.path}:{ref.start_line}-{ref.end_line}
              </button>
            ))}
          </article>
        ))
      ) : (
        <p>{empty}</p>
      )}
      {facts.length > limit && (
        <small>
          {facts.length - limit} additional records remain available in the
          corresponding explorer and JSON export.
        </small>
      )}
    </div>
  );
}

export default App;
