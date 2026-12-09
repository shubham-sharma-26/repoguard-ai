"""Source-range retrieval metrics; these do not measure factual entailment."""

import math

from app.schemas import Chunk


def metrics(chunks: list[Chunk], evidence: list[dict], answerable: bool) -> dict:
    if not answerable:
        return {"returned": len(chunks), "recall": None, "precision": None, "rr": None,
                "all_evidence": None}
    relevant = [any(c.path == e["path"] and c.start_line <= e["end_line"]
                    and c.end_line >= e["start_line"] for e in evidence) for c in chunks]
    covered = 0
    for e in evidence:
        lines = set()
        for c in chunks:
            if c.path == e["path"]:
                lines.update(range(max(c.start_line, e["start_line"]),
                                   min(c.end_line, e["end_line"]) + 1))
        covered += len(lines) == e["end_line"] - e["start_line"] + 1
    return {"returned": len(chunks), "recall": covered / len(evidence),
            "precision": sum(relevant) / len(chunks) if chunks else 0.0,
            "rr": next((1 / i for i, hit in enumerate(relevant, 1) if hit), 0.0),
            "all_evidence": covered == len(evidence)}


def percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank quantile, including for small samples."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]
