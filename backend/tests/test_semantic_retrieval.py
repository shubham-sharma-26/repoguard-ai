import json
import sqlite3
from types import SimpleNamespace

import anyio
import pytest

from app.core.config import Settings
from app.schemas import AnalysisResult, Chunk, FileInfo, Symbol
from app.services import local_embeddings, rag
from app.services.embedding_index import index_snapshots
from app.services.retrieval_evaluation import metrics, percentile


def snapshot(chunks, ident="a"):
    return AnalysisResult(id=ident, owner="public", name="fixture", url="https://github.com/public/fixture",
                          commit_sha=ident * 40, default_branch="main", analyzed_at="2026-01-01T00:00:00Z",
                          status="completed", file_count=len(chunks), total_bytes=100,
                          languages={"Python":len(chunks)}, files=[FileInfo(path=c.path, size=10,
                          language="Python", line_count=c.end_line) for c in chunks], symbols=[], findings=[],
                          chunks=chunks, skipped=[], tool_versions={}, duration_ms=1)


def chunk(path="src/run.py", text="def operation(): return 1", vector=None, model="unit"):
    return Chunk(path=path, language="Python", start_line=1, end_line=1,
                 text=text, embedding=vector, embedding_model=model if vector else None)


def settings(**updates):
    return Settings(_env_file=None,
                    **{"openai_api_key":None, "gemini_api_key":None,
                       "rag_provider":"local", "rag_embedding_model":"unit",
                       "rag_embedding_dimensions":2, **updates})


def test_generation_and_embedding_selection_are_independent():
    cfg = settings(rag_provider="openai", openai_api_key="mock", embedding_provider="none")
    assert rag.configured_provider(cfg) is None
    assert isinstance(rag.configured_llm_provider(cfg), rag.OpenAIProvider)
    cfg = cfg.model_copy(update={"rag_provider":"gemini", "embedding_provider":"openai"})
    assert isinstance(rag.configured_provider(cfg), rag.OpenAIProvider)
    cfg = cfg.model_copy(update={"embedding_provider":"auto"})
    assert rag.configured_provider(cfg) is None  # Legacy Gemini behavior.
    cfg = cfg.model_copy(update={"embedding_provider":"local"})
    assert isinstance(rag.configured_provider(cfg), local_embeddings.LocalEmbeddingProvider)


def test_gemini_generation_can_use_independent_local_query_embeddings(monkeypatch):
    calls = []
    class Generator:
        async def generate(self, system, user):
            return '{"answer":"Source fact: operation returns 1.","citations":[1]}'
    class Embedder:
        embedding_model = "unit"
        dimensions = 2
        async def embed_query(self, question):
            calls.append(question)
            return [[1.0, 0.0]]
    monkeypatch.setattr(rag, "configured_llm_provider", lambda _: Generator())
    monkeypatch.setattr(rag, "configured_provider", lambda _: Embedder())
    a = snapshot([chunk(vector=[1.0, 0.0])])
    result = anyio.run(lambda: rag.answer_question(a, "How does operation return its result?",
                        settings=settings(rag_provider="gemini", embedding_provider="local")))
    assert calls and result["generation_mode"] == "llm"
    assert result["provider_name"] == "gemini" and result["retrieval_mode"] == "hybrid"


def test_local_model_lazy_load_is_cached_and_batches_queries_correctly(monkeypatch, tmp_path):
    loaded = []
    batches = []
    class Runtime:
        def __init__(self, directory):
            loaded.append(directory)
        def encode(self, texts):
            batches.append(texts)
            return [[3.0, 4.0] for _ in texts]
    monkeypatch.setattr(local_embeddings, "_Runtime", Runtime)
    monkeypatch.setattr(local_embeddings, "_runtimes", {})
    p = local_embeddings.LocalEmbeddingProvider(tmp_path)
    p.dimensions = 2
    assert not loaded
    assert anyio.run(p.embed, ["document"] * 5) == [[.6, .8]] * 5
    assert [len(b) for b in batches] == [4, 1]
    assert p.encode_query("question") == [.6, .8]
    assert batches[-1] == [local_embeddings.QUERY_PREFIX + "question"]
    second = local_embeddings.LocalEmbeddingProvider(tmp_path)
    second.load()
    assert len(loaded) == 1
    with pytest.raises(rag.ProviderError):
        p.encode_documents(["x"] * 65)


@pytest.mark.parametrize("vector", [[1], [float("nan"), 1], [0, 0]])
def test_local_model_rejects_invalid_vectors(monkeypatch, vector):
    p = local_embeddings.LocalEmbeddingProvider()
    p.dimensions = 2
    monkeypatch.setattr(p, "load", lambda: SimpleNamespace(encode=lambda _: [vector]))
    with pytest.raises(rag.ProviderError, match="inference failed"):
        p.encode_query("question")


def test_unavailable_local_model_degrades_to_lexical_without_loading_for_old_snapshots(monkeypatch):
    class Broken:
        embedding_model = "unit"
        dimensions = 2
        async def embed_query(self, question):
            raise rag.ProviderError("Safe local failure")
    monkeypatch.setattr(rag, "configured_provider", lambda _: Broken())
    a = snapshot([chunk(vector=[1.0, 0.0])])
    result = anyio.run(lambda: rag.answer_question(a, "Where is operation implemented?",
                        settings=settings(embedding_provider="local")))
    assert result["retrieval_mode"] == "lexical"
    assert result["provider_status"] == "error"
    assert result["citations"][0]["commit_sha"] == a.commit_sha
    a.chunks[0].embedding = None
    result = anyio.run(lambda: rag.answer_question(a, "Where is operation implemented?",
                        settings=settings(embedding_provider="local")))
    assert result["retrieval_mode"] == "lexical"
    assert result["provider_status"] == "not_configured"


def test_explicit_ranking_modes_and_fusion():
    a = snapshot([chunk("a.py", "operation operation operation", [0, 1]),
                  chunk("b.py", "different content", [1, 0]),
                  chunk("c.py", "operation", [.8, .6])])
    cfg = settings(rag_retrieved_chunks=3)
    lexical, _ = rag._retrieve(a, "operation", None, cfg, retrieval_mode="lexical")
    semantic, _ = rag._retrieve(a, "operation", [1, 0], cfg, retrieval_mode="semantic")
    hybrid, _ = rag._retrieve(a, "operation", [1, 0], cfg, retrieval_mode="hybrid")
    assert lexical[0].path == "a.py" and semantic[0].path == "b.py"
    assert hybrid[0].path == "c.py"  # Appears in both rankings; highest combined reciprocal rank.
    with pytest.raises(rag.ProviderError):
        rag._retrieve(a, "operation", None, cfg, retrieval_mode="semantic")


def test_semantic_rejects_model_dimension_and_snapshot_mismatches():
    a = snapshot([chunk("valid.py", "ok", [1, 0]),
                  chunk("wrong.py", "no", [1, 0], "wrong"),
                  chunk("dimension.py", "no", [1, 0, 0])])
    selected, _ = rag._retrieve(a, "nothing", [1, 0], settings(), retrieval_mode="semantic")
    assert [c.path for c in selected] == ["valid.py"]
    b = snapshot([chunk("other.py", "other", [1, 0])], "b")
    assert b.id != a.id
    assert "other.py" not in [c.path for c in selected]
    with pytest.raises(rag.ProviderError):
        rag._retrieve(a, "anything", [1, 0, 0], settings(), retrieval_mode="semantic")


def test_index_cache_is_model_and_snapshot_aware_and_resumes_partial_failure(tmp_path):
    dbpath = tmp_path / "evaluation.db"
    a = snapshot([chunk(f"{i}.py") for i in range(5)])
    with sqlite3.connect(dbpath) as db:
        db.execute("CREATE TABLE snapshots (id TEXT PRIMARY KEY, payload TEXT)")
        db.execute("INSERT INTO snapshots VALUES (?,?)", (a.id, a.model_dump_json()))
    class Provider:
        embedding_model = "unit"
        dimensions = 2
        calls = 0
        fail = True
        def encode_documents(self, texts):
            self.calls += 1
            if self.fail and self.calls == 2:
                raise rag.ProviderError("bounded failure")
            return [[1, 0] for _ in texts]
    p = Provider()
    with pytest.raises(rag.ProviderError):
        index_snapshots({"a":a}, p, dbpath)
    with sqlite3.connect(dbpath) as db:
        assert db.execute("SELECT count(*) FROM embedding_cache").fetchone()[0] == 4
        assert json.loads(db.execute("SELECT payload FROM snapshots").fetchone()[0])["embedding_status"] != "ready"
    p.fail = False
    result, meta = index_snapshots({"a":a}, p, dbpath)
    assert meta["cache_hits"] == 4 and meta["encoded_chunks"] == 1
    _, meta = index_snapshots(result, p, dbpath)
    assert meta["cache_hits"] == 5 and meta["encoded_chunks"] == 0
    p.embedding_model = "revision-two"
    _, meta = index_snapshots(result, p, dbpath)
    assert meta["encoded_chunks"] == 5
    b = a.model_copy(update={"id":"b", "commit_sha":"b" * 40})
    _, meta = index_snapshots({"b":b}, p, dbpath)
    assert meta["encoded_chunks"] == 5


def test_metrics_require_full_gold_ranges_and_separate_unanswerable():
    gold = [{"path":"a.py", "start_line":1, "end_line":4}]
    chunks = [Chunk(path="a.py", language="Python", start_line=1, end_line=2, text="a\nb"),
              Chunk(path="a.py", language="Python", start_line=3, end_line=4, text="c\nd")]
    assert metrics(chunks[:1], gold, True)["recall"] == 0
    assert metrics(chunks, gold, True)["recall"] == 1
    assert metrics(chunks, gold, True)["rr"] == 1
    assert metrics([], gold, True)["precision"] == 0
    assert metrics(chunks, [], False)["recall"] is None
    assert percentile([1, 2, 3, 4, 5], .95) == 5


def test_metric_precision_and_reciprocal_rank_use_retrieved_order():
    gold = [{"path":"gold.py", "start_line":1, "end_line":1},
            {"path":"second.py", "start_line":1, "end_line":1}]
    result = metrics([chunk("noise.py"), chunk("gold.py")], gold, True)
    assert result["recall"] == .5
    assert result["precision"] == .5
    assert result["rr"] == .5
    assert result["all_evidence"] is False


def test_benchmark_loader_refuses_missing_snapshot_and_changed_gold(tmp_path):
    from scripts.evaluate_retrieval import load_snapshots

    a = snapshot([chunk()])
    benchmark = {"snapshots":{"a":{"analysis_id":a.id, "commit_sha":a.commit_sha}},
                 "cases":[]}
    destination = tmp_path / "evaluation.db"
    with pytest.raises(ValueError, match="unavailable"):
        load_snapshots(benchmark, [], destination)
    with sqlite3.connect(destination) as db:
        db.execute("INSERT INTO snapshots VALUES (?,?)", (a.id, a.model_dump_json()))
    benchmark["cases"] = [{"id":"case", "snapshot":"a", "evidence":[{
        "path":a.chunks[0].path, "start_line":1, "end_line":1, "sha256":"wrong"}]}]
    with pytest.raises(ValueError, match="hash mismatch"):
        load_snapshots(benchmark, [], destination)


def test_opt_in_symbol_boost_prefers_definition_without_removing_tests_or_docs():
    a = snapshot([chunk("tests/test.py", "special_name " * 3),
                  chunk("impl.py", "def special_name(): return 1"),
                  chunk("README.md", "special_name usage")])
    a.symbols = [Symbol(name="special_name", kind="function", path="impl.py",
                        start_line=1, end_line=1)]
    default, _ = rag._retrieve(a, "Explain special_name", None, settings())
    improved, _ = rag._retrieve(a, "Explain special_name", None, settings(), symbol_boost=True)
    assert default[0].path == "tests/test.py"
    assert improved[0].path == "impl.py"
    assert {c.path for c in default} == {c.path for c in improved}
