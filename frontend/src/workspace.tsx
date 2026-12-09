import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Braces,
  Check,
  ChevronRight,
  Copy,
  FileCode2,
  Folder,
  GitBranch,
  LoaderCircle,
  Search,
  ShieldCheck,
} from "lucide-react";
import {
  AnalysisDetail,
  api,
  ChangeImpactEdge,
  FileContent,
  FileInfo,
  ProfileEvidence,
} from "./types";

export type OpenSource = (
  path: string,
  start?: number,
  end?: number,
) => Promise<void>;

export function Evidence({
  references,
  openSource,
}: {
  references: ProfileEvidence[];
  openSource: OpenSource;
}) {
  const unique = [
    ...new Map(
      references.map((ref) => [
        `${ref.path}:${ref.start_line}:${ref.end_line}`,
        ref,
      ]),
    ).values(),
  ];
  return (
    <div className="evidence-links">
      {unique.map((ref) => (
        <button
          className="citation-link"
          key={`${ref.path}:${ref.start_line}`}
          onClick={() =>
            void openSource(ref.path, ref.start_line, ref.end_line)
          }
        >
          <FileCode2 size={12} />
          {ref.path}:{ref.start_line}
          {ref.end_line !== ref.start_line ? `–${ref.end_line}` : ""}
        </button>
      ))}
    </div>
  );
}

export function executionPaths(
  edges: ChangeImpactEdge[],
): ChangeImpactEdge[][] {
  const execution = edges.filter((edge) => edge.relationship !== "import");
  let budget = 1500;
  const longest = (
    node: string,
    seen: Set<string>,
    depth: number,
  ): ChangeImpactEdge[] => {
    budget -= 1;
    if (depth >= 6 || seen.has(node) || budget <= 0) return [];
    const nextSeen = new Set([...seen, node]);
    return (
      execution
        .filter(
          (edge) =>
            edge.source_node === node && !nextSeen.has(edge.target_node),
        )
        .map((edge) => [
          edge,
          ...longest(edge.target_node, nextSeen, depth + 1),
        ])
        .sort(
          (a, b) =>
            b.length - a.length ||
            Number(a[0].target_node.split("::").pop()!.startsWith("_")) -
              Number(b[0].target_node.split("::").pop()!.startsWith("_")) ||
            a[0].target_node.localeCompare(b[0].target_node),
        )[0] ?? []
    );
  };
  const clientRoots = execution.filter(
    (edge) => edge.relationship === "frontend_api",
  );
  const roots = [
    ...clientRoots,
    ...execution.filter(
      (edge) =>
        edge.relationship === "route_binding" &&
        !clientRoots.some((client) => client.target_node === edge.source_node),
    ),
  ];
  if (!roots.length)
    roots.push(
      ...execution.filter(
        (edge) =>
          !execution.some((parent) => parent.target_node === edge.source_node),
      ),
    );
  return roots
    .map((edge) => [
      edge,
      ...longest(edge.target_node, new Set([edge.source_node]), 1),
    ])
    .sort(
      (a, b) =>
        Number(b[0].relationship === "frontend_api") -
          Number(a[0].relationship === "frontend_api") ||
        b.length - a.length ||
        a[0].source_node.localeCompare(b[0].source_node),
    )
    .slice(0, 3);
}

function nodeLabel(node: string) {
  if (node.startsWith("route ")) return node.slice(6);
  if (node.startsWith("request "))
    return node.match(/\((.+)\)$/)?.[1] ?? node.slice(8);
  return node.includes("::") ? node.split("::").pop()! : node;
}

export function WorkflowDiagram({
  edges,
  openSource,
}: {
  edges: ChangeImpactEdge[];
  openSource: OpenSource;
}) {
  const paths = useMemo(() => executionPaths(edges), [edges]);
  const hasClient = edges.some((edge) => edge.relationship === "frontend_api");
  return (
    <div className="workflow-diagram">
      <p className="workflow-disclosure">
        <GitBranch size={15} />
        {hasClient
          ? "Source-linked requests and backend processing"
          : "Longest supported backend paths. A frontend connection is not established by this snapshot."}
      </p>
      {paths.length ? (
        paths.map((path, index) => (
          <article className="workflow-card" key={path[0].source_node}>
            <div className="workflow-heading">
              <span className="workflow-number">0{index + 1}</span>
              <strong>
                {path[0].relationship === "frontend_api"
                  ? "Client → backend workflow"
                  : nodeLabel(path[0].source_node)}
              </strong>
              <span className="evidence-badge">STATIC EVIDENCE</span>
            </div>
            <ol className="workflow-nodes">
              {[
                path[0].source_node,
                ...path.map((edge) => edge.target_node),
              ].map((node, i) => (
                <li key={`${node}-${i}`}>
                  {i > 0 && (
                    <ArrowRight
                      className="workflow-connector"
                      size={16}
                      aria-hidden="true"
                    />
                  )}
                  <div
                    className={`workflow-node node-${node.startsWith("request ") ? "client" : node.startsWith("route ") ? "route" : "function"}`}
                  >
                    <small>
                      {node.startsWith("request ")
                        ? "Client request"
                        : node.startsWith("route ")
                          ? "HTTP route"
                          : i > 0 &&
                              path[i - 1]?.relationship === "route_binding"
                            ? "Handler"
                            : "Function"}
                    </small>
                    <code>{nodeLabel(node)}</code>
                    {node.includes("::") && !node.startsWith("request ") && (
                      <span>{node.split("::")[0]}</span>
                    )}
                  </div>
                </li>
              ))}
            </ol>
            <Evidence
              references={path.flatMap((edge) => edge.evidence).slice(0, 8)}
              openSource={openSource}
            />
            <details className="workflow-details">
              <summary>Inspect {path.length} validated connections</summary>
              {path.map((edge, i) => (
                <div key={i}>
                  <code>
                    {edge.source_node} → {edge.target_node}
                  </code>
                  <p>{edge.explanation}</p>
                  <Evidence
                    references={edge.evidence}
                    openSource={openSource}
                  />
                </div>
              ))}
            </details>
          </article>
        ))
      ) : (
        <div className="inline-empty">
          <GitBranch />
          No execution path is supported by the indexed evidence. Imports remain
          available separately.
        </div>
      )}
      <p className="muted-copy">
        Static connections guide source review. They do not establish runtime
        execution, successful requests, or a complete call graph. The full
        validated graph remains available in Change Impact and JSON.
      </p>
    </div>
  );
}

export function ProjectBriefing({
  analysis,
  openSource,
}: {
  analysis: AnalysisDetail;
  openSource: OpenSource;
}) {
  const facts = analysis.project_profile.facts;
  const purpose = facts.find((fact) => fact.category === "purpose");
  const capabilities = facts
    .filter((fact) => fact.category === "feature")
    .slice(0, 6);
  const dependencies = facts
    .filter(
      (fact) =>
        fact.category === "stack" &&
        fact.statement.startsWith("Declared dependency:"),
    )
    .slice(0, 12);
  return (
    <div className="briefing">
      <article className="briefing-purpose">
        <div className="eyebrow">
          <ShieldCheck size={14} /> REPOSITORY BRIEFING
        </div>
        <h2>{analysis.name}</h2>
        <p>
          {purpose?.statement ??
            "The indexed documentation does not establish a reliable project purpose. Explore the implementation and validated source relationships below."}
        </p>
        {purpose && (
          <>
            <span className="evidence-badge">{purpose.basis} purpose</span>
            <Evidence references={purpose.evidence} openSource={openSource} />
          </>
        )}
      </article>
      <div className="briefing-grid">
        <article className="briefing-card">
          <h3>
            <Braces size={17} /> Technology
          </h3>
          <div className="technology-chips">
            {Object.entries(analysis.languages).map(([language, count]) => (
              <span key={language}>
                {language}
                <small>{count}</small>
              </span>
            ))}
          </div>
          {dependencies.length > 0 && (
            <details>
              <summary>Declared dependencies</summary>
              {dependencies.map((fact, i) => (
                <div key={i}>
                  <p>{fact.statement}</p>
                  <Evidence
                    references={fact.evidence}
                    openSource={openSource}
                  />
                </div>
              ))}
            </details>
          )}
        </article>
        <article className="briefing-card">
          <h3>
            <ShieldCheck size={17} /> Analysis coverage
          </h3>
          {Object.entries(analysis.analysis_coverage).map(([name, status]) => (
            <div className="coverage-line" key={name}>
              <span>{name}</span>
              <span
                className={
                  status === "analyzed" ? "coverage-pass" : "coverage-limited"
                }
              >
                {status.replaceAll("_", " ")}
              </span>
            </div>
          ))}
          <p className="muted-copy">
            {analysis.skipped.length} skipped or limited entries. Structural
            parsing is distinct from security scanning.
          </p>
        </article>
      </div>
      <article className="briefing-card">
        <h3>Main capabilities</h3>
        {capabilities.length ? (
          <div className="capability-grid">
            {capabilities.map((fact, i) => (
              <div key={i}>
                <span className="evidence-badge">{fact.basis}</span>
                <p>{fact.statement}</p>
                <Evidence references={fact.evidence} openSource={openSource} />
              </div>
            ))}
          </div>
        ) : (
          <p className="muted-copy">
            No application capabilities could be reliably established.
            Navigation and component names alone do not prove implemented
            business behavior.
          </p>
        )}
      </article>
    </div>
  );
}

export function CopyButton({
  text,
  label = "Copy",
}: {
  text: string;
  label?: string;
}) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1800);
    return () => window.clearTimeout(timer);
  }, [copied]);
  return (
    <button
      type="button"
      className="copy-button"
      aria-label={label}
      onClick={() => {
        void navigator.clipboard
          .writeText(text)
          .then(() => {
            setCopied(true);
            setFailed(false);
          })
          .catch(() => setFailed(true));
      }}
    >
      {copied ? <Check size={14} /> : <Copy size={14} />}
      {copied ? "Copied" : failed ? "Copy unavailable" : label}
    </button>
  );
}

// Tokens are React text nodes, never HTML from an analyzed repository.
function CodeLine({ text }: { text: string }) {
  const tokens = text.split(
    /("[^"\n]*"|'[^'\n]*'|\b(?:const|let|function|return|import|from|export|async|await|def|class|if|else|try|except|True|False|None|true|false|null)\b|\b\d+\b)/g,
  );
  return (
    <>
      {tokens.map((token, i) => (
        <span
          key={i}
          className={
            /^["']/.test(token)
              ? "code-string"
              : /^(?:const|let|function|return|import|from|export|async|await|def|class|if|else|try|except|True|False|None|true|false|null)$/.test(
                    token,
                  )
                ? "code-keyword"
                : /^\d+$/.test(token)
                  ? "code-number"
                  : undefined
          }
        >
          {token}
        </span>
      ))}
    </>
  );
}

export function RepositoryExplorer({
  analysisId,
  files,
}: {
  analysisId: string;
  files: FileInfo[];
}) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [preview, setPreview] = useState<FileContent | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const sequence = useRef(0);
  useEffect(() => {
    sequence.current += 1;
    setSelected(null);
    setPreview(null);
    setError("");
    setLoading(false);
  }, [analysisId]);
  const filtered = files.filter((file) =>
    file.path.toLowerCase().includes(query.toLowerCase()),
  );
  async function openFile(path: string) {
    const id = ++sequence.current;
    setSelected(path);
    setPreview(null);
    setError("");
    setLoading(true);
    try {
      const data = await api.fileContent(analysisId, path);
      if (data.path !== path)
        throw new Error("Source response did not match the selected file.");
      if (id === sequence.current) setPreview(data);
    } catch (e) {
      if (id === sequence.current)
        setError(e instanceof Error ? e.message : "Could not load source.");
    } finally {
      if (id === sequence.current) setLoading(false);
    }
  }
  function tree(prefix = "", depth = 0): React.ReactNode {
    const entries = new Map<
      string,
      { path: string; directory: boolean; file: FileInfo }
    >();
    for (const file of filtered) {
      if (!file.path.startsWith(prefix)) continue;
      const rest = file.path.slice(prefix.length);
      const name = rest.split("/")[0];
      entries.set(name, {
        path: prefix + name,
        directory: rest.includes("/"),
        file,
      });
    }
    return [...entries]
      .sort(
        (a, b) =>
          Number(b[1].directory) - Number(a[1].directory) ||
          a[0].localeCompare(b[0]),
      )
      .map(([name, entry]) =>
        entry.directory ? (
          <details
            key={entry.path}
            className="tree-directory"
            open={query ? true : undefined}
          >
            <summary>
              <ChevronRight size={12} />
              <Folder size={14} />
              {name}
            </summary>
            <div className="tree-children">
              {depth < 40 && tree(entry.path + "/", depth + 1)}
            </div>
          </details>
        ) : (
          <button
            key={entry.path}
            type="button"
            className={`file-row tree-file ${selected === entry.path ? "selected" : ""}`}
            aria-current={selected === entry.path ? "true" : undefined}
            onClick={() => void openFile(entry.path)}
            title={entry.path}
          >
            <FileCode2 size={14} />
            <span>{name}</span>
            <small>{entry.file.language}</small>
          </button>
        ),
      );
  }
  return (
    <div className="explorer-layout">
      <nav className="explorer-tree" aria-label="Repository file tree">
        <div className="filter-box file-search">
          <Search size={15} />
          <input
            aria-label="Search files"
            placeholder="Find a file…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
        <small className="tree-count">
          {filtered.length} files · snapshot source
        </small>
        <div className="file-list">{tree()}</div>
        {!filtered.length && (
          <p className="muted-copy">No files match your search.</p>
        )}
      </nav>
      <section
        className="source-preview explorer-source"
        aria-label="Selected source file"
      >
        <div className="preview-heading">
          <FileCode2 size={15} />
          <code>{selected ?? "Source preview"}</code>
          {preview && (
            <CopyButton
              text={preview.chunks.map((chunk) => chunk.text).join("\n")}
              label="Copy source"
            />
          )}
        </div>
        {loading ? (
          <p className="preview-note" role="status">
            <LoaderCircle className="spin" size={16} /> Loading snapshot
            excerpts…
          </p>
        ) : error ? (
          <p className="error-message" role="alert">
            {error}
            <button onClick={() => selected && void openFile(selected)}>
              Retry
            </button>
          </p>
        ) : preview ? (
          <>
            <div className="source-scroll">
              {preview.chunks.map((chunk) => (
                <div className="source-chunk" key={chunk.start_line}>
                  <small>
                    Lines {chunk.start_line}–{chunk.end_line}
                  </small>
                  <pre>
                    {chunk.text.split(/\r?\n/).map((line, i, lines) =>
                      i === lines.length - 1 && !line ? null : (
                        <span className="source-line" key={i}>
                          <span className="source-line-number">
                            {chunk.start_line + i}
                          </span>
                          <code>
                            <CodeLine text={line || " "} />
                          </code>
                        </span>
                      ),
                    )}
                  </pre>
                </div>
              ))}
            </div>
            {!preview.chunks.length && (
              <p className="preview-note">
                {preview.line_count === 0
                  ? "This file is empty."
                  : "No indexed excerpts are available for this file."}
              </p>
            )}
            {preview.truncated && (
              <p className="preview-note">
                Showing bounded excerpts from the saved snapshot.
              </p>
            )}
          </>
        ) : (
          <div className="explorer-empty">
            <Braces size={34} />
            <h3>Your code, in context.</h3>
            <p>
              Select a file to inspect its saved source.
              <br />
              Repository code is never executed.
            </p>
            <kbd>Snapshot-scoped · Read only</kbd>
          </div>
        )}
      </section>
    </div>
  );
}
