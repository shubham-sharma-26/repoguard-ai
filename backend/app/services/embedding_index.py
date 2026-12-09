"""Resumable local indexing for an isolated evaluation database, never production history."""

import hashlib
import json
import math
import sqlite3

from app.services.rag import ProviderError, _redact_sensitive_content


def chunk_key(analysis, chunk, model, dimensions):
    text = _redact_sensitive_content(chunk.text[:8000])
    identity = [analysis.id, analysis.commit_sha, chunk.path, chunk.start_line,
                chunk.end_line, model, dimensions, "redacted-char8000-v1", text]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest(), text


def index_snapshots(analyses, provider, database):
    updated = {}
    hits = 0
    encoded = 0
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE IF NOT EXISTS embedding_cache "
                   "(cache_key TEXT PRIMARY KEY, model TEXT NOT NULL, vector TEXT NOT NULL)")
        for alias, analysis in analyses.items():
            chunks = list(analysis.chunks)
            if len(chunks) > 2000:
                raise ProviderError("Snapshot exceeds local evaluation indexing bound.")
            for offset in range(0, len(chunks), 4):
                pending = []
                for index in range(offset, min(offset + 4, len(chunks))):
                    chunk = chunks[index]
                    key, text = chunk_key(analysis, chunk, provider.embedding_model, provider.dimensions)
                    row = db.execute("SELECT vector FROM embedding_cache WHERE cache_key=? AND model=?",
                                     (key, provider.embedding_model)).fetchone()
                    vector = json.loads(row[0]) if row else None
                    if vector is not None and (len(vector) != provider.dimensions or
                                               any(not math.isfinite(v) for v in vector)):
                        vector = None
                    if vector is None:
                        pending.append((index, key, text))
                    else:
                        hits += 1
                        chunks[index] = chunk.model_copy(update={"embedding":vector,
                                                                 "embedding_model":provider.embedding_model})
                if pending:
                    vectors = provider.encode_documents([p[2] for p in pending])
                    if len(vectors) != len(pending) or any(
                        len(v) != provider.dimensions or any(not math.isfinite(x) for x in v)
                        for v in vectors
                    ):
                        raise ProviderError("Local index rejected incompatible vectors.")
                    for (index, key, _), vector in zip(pending, vectors, strict=True):
                        chunks[index] = chunks[index].model_copy(update={
                            "embedding":vector, "embedding_model":provider.embedding_model})
                        db.execute("INSERT OR REPLACE INTO embedding_cache VALUES (?,?,?)",
                                   (key, provider.embedding_model, json.dumps(vector)))
                        encoded += 1
                    db.commit()  # Successful batches survive a later failed batch.
            result = analysis.model_copy(update={"chunks":chunks, "embedding_status":"ready"})
            db.execute("UPDATE snapshots SET payload=? WHERE id=?",
                       (result.model_dump_json(), result.id))
            db.commit()  # A snapshot becomes ready only after all its chunks validate.
            updated[alias] = result
    count = sum(len(a.chunks) for a in updated.values())
    return updated, {"cache_hits":hits, "encoded_chunks":encoded, "indexed_chunks":count,
                     "dimensions":provider.dimensions,
                     "raw_float32_vector_bytes":count * provider.dimensions * 4}
