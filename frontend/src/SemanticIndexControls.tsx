import { useEffect, useState } from "react";
import { api, SemanticIndexStatus } from "./types";

export function SemanticIndexControls({
  id,
  demo,
}: {
  id: string;
  demo: boolean;
}) {
  const [status, setStatus] = useState<SemanticIndexStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (demo) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const value = await api.indexStatus(id);
        if (!active) return;
        setStatus(value);
        if (value.state === "indexing") timer = setTimeout(refresh, 1500);
      } catch (e) {
        if (active) setError((e as Error).message);
      }
    }
    void refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [id, demo, busy]);
  async function act(cancel: boolean) {
    setBusy(true);
    setError("");
    try {
      setStatus(await (cancel ? api.cancelIndex(id) : api.startIndex(id)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (demo) return null;
  return (
    <div className="notice" aria-label="Semantic indexing">
      <strong>
        Semantic index: {status?.state.replaceAll("_", " ") ?? "checking"}
      </strong>
      {status && (
        <>
          <p>
            {status.completed}/{status.eligible} eligible chunks indexed (
            {status.total} total). Lexical retrieval remains available.
          </p>
          <p>{status.message}</p>
          {status.state === "indexing" && (
            <progress
              aria-label="Indexing progress"
              value={status.completed}
              max={Math.max(status.eligible, 1)}
            />
          )}
          <button
            className="outline-button"
            disabled={
              busy ||
              !status.configured ||
              status.state === "indexing" ||
              status.state === "ready"
            }
            onClick={() => void act(false)}
          >
            Start / resume local indexing
          </button>{" "}
          {status.state === "indexing" && (
            <button
              className="outline-button"
              disabled={busy || status.cancel_requested}
              onClick={() => void act(true)}
            >
              {status.cancel_requested
                ? "Stopping after current batch"
                : "Cancel indexing"}
            </button>
          )}
          {status.model && (
            <details>
              <summary>Embedding model</summary>
              <small style={{ overflowWrap: "anywhere" }}>{status.model}</small>
            </details>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
