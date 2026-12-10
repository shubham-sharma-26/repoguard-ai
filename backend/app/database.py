import json
import logging
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    Table,
    Text,
    bindparam,
    create_engine,
    event,
    inspect,
    select,
)
from sqlalchemy import text as sql_text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from app.core.config import get_settings

logger = logging.getLogger("repoguard.database")


class Base(DeclarativeBase):
    pass


class AnalysisRecord(Base):
    __tablename__ = "analysis_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner: Mapped[str] = mapped_column(String(100), index=True)
    name: Mapped[str] = mapped_column(String(100), index=True)
    commit_sha: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    payload: Mapped[str] = mapped_column(Text)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (Index("ix_analysis_runs_user_date", "user_id", "analyzed_at"),)


def _database_url() -> str:
    return get_settings().database_url or "sqlite:///./repoguard.db"


def _make_engine():
    settings = get_settings()
    url = _database_url()
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    pool_options = {}
    if url.startswith("postgresql"):
        timeout_seconds = max(1, min(90, int(settings.rag_request_timeout)))
        connect_args = {
            "connect_timeout": timeout_seconds,
            "options": f"-c statement_timeout={timeout_seconds * 1000}",
        }
        pool_options = {"pool_size": 5, "max_overflow": 0, "pool_timeout": 5, "pool_recycle": 1800}
        if settings.deployment_profile == "render_free":
            import certifi

            # Direct Neon connections: two request sessions plus one work lease.
            connect_args = {"connect_timeout": 10, "sslmode": "verify-full", "sslrootcert": certifi.where(),
                            "options": "-c statement_timeout=15000 -c lock_timeout=5000"}
            pool_options = {"pool_size": 3, "max_overflow": 0, "pool_timeout": 5, "pool_recycle": 240}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True, **pool_options)


engine = _make_engine()
SessionLocal = sessionmaker(engine, expire_on_commit=False)


@event.listens_for(Engine, "connect")
def _foreign_keys(connection, _):
    import sqlite3

    if isinstance(connection, sqlite3.Connection):
        connection.execute("PRAGMA foreign_keys=ON")


def init_db() -> None:
    from app.saas.context import runtime

    cfg = runtime.get() or get_settings()
    if cfg.deployment_mode == "saas":
        return  # Schema readiness is checked at startup, never migrated by a request.
    if not inspect(engine).has_table("analysis_runs"):
        # Local history keeps its original schema; no SaaS tables are auto-created.
        metadata = MetaData()
        Table(
            "analysis_runs",
            metadata,
            *[
                column._copy()
                for column in AnalysisRecord.__table__.columns
                if column.name not in {"user_id", "deleted_at"}
            ],
        ).create(engine)


def _lock_active_owner(connection, user):
    if user is None:
        return
    from app.saas.models import User

    if engine.dialect.name == "sqlite":
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    active = connection.execute(select(User.id).where(
        User.id == user["id"], User.status == "active", User.deletion_requested_at.is_(None)
    ).with_for_update()).first()
    if not active:
        raise RuntimeError("Account no longer active; persistence refused.")


def save_analysis(payload: dict) -> None:
    from app.saas.context import principal

    init_db()
    user = principal.get()
    from app.saas.context import runtime

    cfg = runtime.get() or get_settings()
    if cfg.deployment_profile == "render_free":
        from app.cloud import require_lease

        require_lease()
        if len(json.dumps(payload).encode("utf-8")) > 4_000_000:
            raise ValueError("Snapshot exceeds the free beta storage limit.")
    if (runtime.get() or get_settings()).deployment_mode == "saas" and user is None:
        raise RuntimeError("Authenticated storage context is required.")
    columns = "id, owner, name, commit_sha, status, analyzed_at, payload"
    values = ":id, :owner, :name, :commit_sha, :status, :analyzed_at, :payload"
    parameters = {key: payload[key] for key in ("id", "owner", "name", "commit_sha", "status")}
    parameters.update(
        analyzed_at=datetime.fromisoformat(payload["analyzed_at"].replace("Z", "+00:00")),
        payload=json.dumps(payload),
    )
    if user:
        columns += ", user_id"
        values += ", :user_id"
        parameters["user_id"] = user["id"]
    with engine.begin() as connection:
        _lock_active_owner(connection, user)
        connection.execute(
            sql_text(f"INSERT INTO analysis_runs ({columns}) VALUES ({values})").bindparams(
                bindparam("analyzed_at", type_=DateTime(timezone=True))
            ),
            parameters,
        )
    if engine.dialect.name == "postgresql":
        try:
            _save_postgres_vectors(payload)
        except Exception as exc:
            logger.warning(
                "pgvector storage unavailable (%s); persisted snapshot remains usable",
                type(exc).__name__,
            )


def _vector_table(dimensions: int) -> str:
    if not 1 <= dimensions <= 4096:
        raise ValueError("Unsupported embedding dimensions")
    return f"repoguard_chunk_vectors_{dimensions}"


def _ensure_vector_table(dimensions: int) -> str:
    table = _vector_table(dimensions)
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
        connection.exec_driver_sql(
            f"CREATE TABLE IF NOT EXISTS {table} ("
            "analysis_id VARCHAR(36) NOT NULL, commit_sha VARCHAR(40) NOT NULL, "
            "chunk_index INTEGER NOT NULL, path TEXT NOT NULL, start_line INTEGER NOT NULL, "
            "end_line INTEGER NOT NULL, embedding_model VARCHAR(200) NOT NULL, "
            f"embedding vector({dimensions}) NOT NULL, "
            "PRIMARY KEY (analysis_id, commit_sha, chunk_index))"
        )
        connection.exec_driver_sql(
            f"CREATE INDEX IF NOT EXISTS ix_{table}_snapshot_model "
            f"ON {table} (analysis_id, commit_sha, embedding_model)"
        )
        if dimensions <= 2000:
            connection.exec_driver_sql(
                f"CREATE INDEX IF NOT EXISTS ix_{table}_cosine "
                f"ON {table} USING hnsw (embedding vector_cosine_ops)"
            )
    return table


def _save_postgres_vectors(payload: dict) -> None:
    chunks = payload.get("chunks", [])
    if not chunks:
        return
    embedded = [
        (index, chunk)
        for index, chunk in enumerate(chunks)
        if chunk.get("embedding") and chunk.get("embedding_model")
    ]
    if not embedded:
        return
    dimensions = len(embedded[0][1]["embedding"])
    table = _ensure_vector_table(dimensions)
    statement = sql_text(
        f"INSERT INTO {table} (analysis_id, commit_sha, chunk_index, path, start_line, "
        "end_line, embedding_model, embedding) VALUES (:analysis_id, :commit_sha, "
        ":chunk_index, :path, :start_line, :end_line, :embedding_model, "
        "CAST(:embedding AS vector)) ON CONFLICT (analysis_id, commit_sha, chunk_index) "
        "DO UPDATE SET path=EXCLUDED.path, start_line=EXCLUDED.start_line, "
        "end_line=EXCLUDED.end_line, embedding_model=EXCLUDED.embedding_model, "
        "embedding=EXCLUDED.embedding"
    )
    with engine.begin() as connection:
        from app.saas.context import principal

        user = principal.get()
        _lock_active_owner(connection, user)
        if user and not connection.execute(select(AnalysisRecord.id).where(
            AnalysisRecord.id == payload["id"], AnalysisRecord.user_id == user["id"],
            AnalysisRecord.deleted_at.is_(None), AnalysisRecord.commit_sha == payload["commit_sha"]
        )).first():
            raise RuntimeError("Snapshot no longer active; vector persistence refused.")
        for index, chunk in embedded:
            if len(chunk["embedding"]) != dimensions:
                continue
            connection.execute(
                statement,
                {
                    "analysis_id": payload["id"],
                    "commit_sha": payload["commit_sha"],
                    "chunk_index": index,
                    "path": chunk["path"],
                    "start_line": chunk["start_line"],
                    "end_line": chunk["end_line"],
                    "embedding_model": chunk["embedding_model"],
                    "embedding": "["
                    + ",".join(str(float(value)) for value in chunk["embedding"])
                    + "]",
                },
            )


def search_snapshot_vectors(
    analysis_id: str,
    commit_sha: str,
    embedding_model: str,
    query_vector: list[float],
    limit: int,
) -> dict[int, float] | None:
    """Return scoped cosine scores, or None when pgvector is not available/configured."""
    if engine.dialect.name != "postgresql":
        return None
    dimensions = len(query_vector)
    table = _vector_table(dimensions)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                sql_text(
                    f"SELECT chunk_index, 1 - (embedding <=> CAST(:query AS vector)) AS score "
                    f"FROM {table} WHERE analysis_id=:analysis_id AND commit_sha=:commit_sha "
                    "AND embedding_model=:embedding_model "
                    "ORDER BY embedding <=> CAST(:query AS vector) LIMIT :limit"
                ),
                {
                    "query": "[" + ",".join(str(float(value)) for value in query_vector) + "]",
                    "analysis_id": analysis_id,
                    "commit_sha": commit_sha,
                    "embedding_model": embedding_model,
                    "limit": max(1, min(limit, 20)),
                },
            )
            return {int(row.chunk_index): float(row.score) for row in rows}
    except Exception as exc:
        logger.info(
            "pgvector query unavailable (%s); using snapshot cosine fallback", type(exc).__name__
        )
        return None


def get_analysis(analysis_id: str) -> dict | None:
    from app.saas.context import principal

    init_db()
    user = principal.get()
    from app.saas.context import runtime

    if (runtime.get() or get_settings()).deployment_mode == "saas" and user is None:
        raise RuntimeError("Authenticated storage context is required.")
    predicate = " AND user_id=:user_id AND deleted_at IS NULL" if user else ""
    with engine.connect() as connection:
        row = connection.execute(
            sql_text("SELECT payload FROM analysis_runs WHERE id=:id" + predicate),
            {"id": analysis_id, "user_id": user["id"] if user else None},
        ).first()
        return json.loads(row[0]) if row else None


def list_analyses(limit: int = 50) -> list[dict]:
    from app.saas.context import principal

    init_db()
    user = principal.get()
    from app.saas.context import runtime

    if (runtime.get() or get_settings()).deployment_mode == "saas" and user is None:
        raise RuntimeError("Authenticated storage context is required.")
    predicate = " WHERE user_id=:user_id AND deleted_at IS NULL" if user else ""
    with engine.connect() as connection:
        rows = connection.execute(
            sql_text(
                "SELECT payload FROM analysis_runs"
                + predicate
                + " ORDER BY analyzed_at DESC LIMIT :limit"
            ),
            {"limit": limit, "user_id": user["id"] if user else None},
        )
        return [json.loads(row[0]) for row in rows]


# Register account metadata without creating tables or altering local history.
from app.saas import models as _saas_models  # noqa: E402, F401
