import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import anyio
import httpx
import pytest
from test_semantic_retrieval import snapshot

from app.core.config import Settings
from app.schemas import AnalysisResult, ChangeImpactEdge, Chunk, FileInfo, ProfileEvidence
from app.services import analyzer, claim_grounding, rag
from app.services.claim_grounding import expand_evidence, validate_claim_response


def fixture():
    source = [Chunk(path="timed.py",language="Python",start_line=1,end_line=2,
                    text="class TimestampSigner:\n    pass"),
              Chunk(path="timed.py",language="Python",start_line=3,end_line=4,
                    text="class TimedSerializer:\n    pass")]
    a = snapshot(source)
    a.files = [FileInfo(path="timed.py",size=80,language="Python",line_count=4)]
    refs = [{"index":1,"path":"timed.py","start_line":1,"end_line":2,"commit_sha":a.commit_sha}]
    return a,refs


def claim(text="TimestampSigner is declared here.", **kwargs):
    return {"text":text,"type":"source_fact","citations":[1],**kwargs}


def test_structured_claims_keep_supported_information_and_omit_missing_definition():
    a,refs = fixture()
    answer,used,audit = validate_claim_response({"claims":[claim(),claim("TimedSerializer expires tokens.")]},a,refs)
    assert "Source fact:" in answer and "TimestampSigner" in answer
    assert "TimedSerializer" not in answer
    assert "definition_not_cited:TimedSerializer" in audit[1]["reasons"]
    assert used == refs
    assert all(row["semantic_support"] == "requires_human_review" for row in audit)


@pytest.mark.parametrize("bad", [{"text":"bad","type":"source_fact"},claim(citations=[]),
                                 claim(citations=[True]),claim(citations=[99]),claim(citations=[1,1])])
def test_missing_or_invalid_claim_citations_do_not_discard_other_valid_claims(bad):
    a,refs = fixture()
    answer,_,audit = validate_claim_response({"claims":[claim(),bad]},a,refs)
    assert "TimestampSigner" in answer and any(row["reasons"] for row in audit)


@pytest.mark.parametrize("text", ["ImaginarySigner encrypts messages.","`invented_function()` returns data."])
def test_invented_named_entities_are_not_allowed(text):
    a,refs = fixture()
    with pytest.raises(ValueError,match="No structurally"):
        validate_claim_response({"claims":[claim(text)]},a,refs)


def test_inference_requires_qualification_and_legacy_output_remains_compatible():
    a,refs = fixture()
    with pytest.raises(ValueError):
        validate_claim_response({"claims":[claim(type="inference")]},a,refs)
    answer,_,_ = validate_claim_response({"claims":[claim(type="inference",limitation="Static source does not prove deployed behavior.")]},a,refs)
    assert "Inference:" in answer and "Limitation:" in answer
    answer,_,audit = validate_claim_response({"answer":"A declaration is present.","citations":[1]},a,refs)
    assert answer == "A declaration is present."
    assert audit[0]["type"] == "legacy_untyped"


@pytest.mark.parametrize("update", [{"commit_sha":"b"*40},{"path":"other.py"},
                                   {"end_line":99},{"path":"../timed.py"}])
def test_snapshot_manifest_and_complete_line_coverage_are_checked(update):
    a,refs = fixture()
    refs[0].update(update)
    with pytest.raises(ValueError):
        validate_claim_response({"claims":[claim()]},a,refs)


def test_imported_class_without_definition_is_not_supported_by_reference():
    a,refs = fixture()
    a.chunks[0].text = "from other import TimedSerializer\n# mention only"
    with pytest.raises(ValueError):
        validate_claim_response({"claims":[claim("TimedSerializer expires signatures.")]},a,refs)


def test_route_method_and_declaration_are_required():
    a,refs = fixture()
    a.chunks[0].text = '@app.post("/api/items")\ndef create(): pass'
    answer,_,_ = validate_claim_response({"claims":[claim("POST /api/items accepts data.")]},a,refs)
    assert "POST /api/items" in answer
    with pytest.raises(ValueError):
        validate_claim_response({"claims":[claim("DELETE /api/items deletes data.")]},a,refs)


def test_relationships_require_exact_graph_edge_and_cited_ranges(monkeypatch):
    a,refs = fixture()
    edge = ChangeImpactEdge(source_node="timed.py::one",target_node="timed.py::two",
                            source_file="timed.py",target_file="timed.py",relationship="direct_call",
                            impact_basis="direct_static",explanation="static",evidence=[ProfileEvidence(
                                path="timed.py",start_line=1,end_line=2)])
    monkeypatch.setattr(claim_grounding,"build_intelligence_report",lambda _: SimpleNamespace(change_impact_edges=[edge]))
    relation = {"source_node":edge.source_node,"target_node":edge.target_node,"relationship":edge.relationship}
    answer,_,_ = validate_claim_response({"claims":[claim("The first operation calls the second.",relationships=[relation])]},a,refs)
    assert "calls" in answer
    relation["target_node"] = "invented"
    with pytest.raises(ValueError):
        validate_claim_response({"claims":[claim("The first operation calls the second.",relationships=[relation])]},a,refs)


def test_evidence_expands_only_saved_definition_and_honors_budget():
    a,_ = fixture()
    selected = expand_evidence(a,"Explain TimedSerializer",a.chunks[:1],80)
    assert any("class TimedSerializer" in c.text for c in selected)
    assert sum(len(c.text) for c in selected) <= 80
    assert all(c.path == "timed.py" and c.end_line <= 4 for c in selected)
    other = a.model_copy(update={"id":"other","chunks":[a.chunks[0]]})
    selected = expand_evidence(other,"Explain TimedSerializer",other.chunks,80)
    assert all("TimedSerializer" not in c.text for c in selected)
    assert expand_evidence(a,"Explain TimedSerializer",a.chunks[:1],1) == []


def test_provider_contract_renders_existing_api_shape_and_falls_back(monkeypatch):
    a,_ = fixture()
    class Provider:
        async def generate(self, system, user):
            assert "claims" in system
            payload = json.loads(user)
            assert len(user) <= 14500
            assert payload["commit_sha"] == a.commit_sha
            return json.dumps({"claims":[claim("TimestampSigner is a source declaration.")]})
    cfg = Settings(_env_file=None,rag_provider="local",embedding_provider="none")
    result = anyio.run(lambda: rag.answer_question(a,"Explain TimestampSigner implementation",provider=Provider(),settings=cfg))
    assert result["generation_mode"] == "llm"
    assert "claims" not in result and "answer" in result and result["citations"]
    class Broken:
        async def generate(self, system, user):
            raise rag.ProviderTimeout("safe failure")
    result = anyio.run(lambda: rag.answer_question(a,"Explain TimestampSigner implementation",provider=Broken(),settings=cfg))
    assert result["generation_mode"] == "local" and result["provider_status"] == "error"


@pytest.mark.parametrize("error", [rag.ProviderError("safe"),TimeoutError()])
def test_embedding_failure_preserves_successful_core_analysis(monkeypatch,tmp_path,error):
    archive = BytesIO()
    with ZipFile(archive,"w") as z:
        z.writestr("root/app.py","def run():\n    return 1\n")
    sha = "a"*40
    def respond(request):
        if request.url.host == "codeload.github.com":
            return httpx.Response(200,content=archive.getvalue())
        if "/commits/" in request.url.path:
            return httpx.Response(200,json={"sha":sha})
        if "/zipball/" in request.url.path:
            return httpx.Response(302,headers={"Location":f"https://codeload.github.com/example/repo/legacy.zip/{sha}"})
        return httpx.Response(200,json={"default_branch":"main"})
    monkeypatch.setattr(analyzer,"PinnedGitHubTransport",lambda _:httpx.MockTransport(respond))
    monkeypatch.setattr(analyzer,"configured_provider",lambda _:object())
    monkeypatch.setattr(analyzer,"get_settings",lambda:Settings(_env_file=None,rag_provider="local"))
    async def fail(*args):
        raise error
    monkeypatch.setattr(rag,"embed_chunks",fail)
    monkeypatch.setattr(analyzer,"_static_findings",lambda _: ([],{}))
    result = anyio.run(analyzer.analyze_repository,"https://github.com/example/repo")
    assert result.status == "completed" and result.embedding_status == "not_indexed"
    assert result.chunks and result.symbols and result.commit_sha == sha
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app import database

    engine = create_engine(f"sqlite:///{tmp_path / 'isolated.db'}")
    monkeypatch.setattr(database,"engine",engine)
    monkeypatch.setattr(database,"SessionLocal",sessionmaker(engine,expire_on_commit=False))
    database.save_analysis(result.model_dump(mode="json"))
    assert database.get_analysis(result.id)["status"] == "completed"
    assert database.get_analysis(result.id)["embedding_status"] == "not_indexed"
    engine.dispose()


def test_partial_source_line_never_counts_as_expanded_evidence():
    a,_ = fixture()
    selected = expand_evidence(a,"Explain TimestampSigner",a.chunks,24)
    assert all(c.text in ("class TimestampSigner:","class TimedSerializer:") for c in selected)
    clipped = a.chunks[0].model_copy(update={"text":"class Timestamp", "end_line":1})
    assert expand_evidence(a,"Explain this declaration",[clipped],100) == []


def test_gemini_claim_json_schema_is_sdk_compatible_without_network():
    from google.genai.types import GenerateContentConfig

    config = GenerateContentConfig(response_mime_type="application/json",
                                   response_json_schema=claim_grounding.ClaimResponse.model_json_schema())
    assert "claims" in config.response_json_schema["properties"]


def test_recorded_itsdangerous_response_omits_uncited_timedserializer_behavior():
    recorded = json.loads((Path(__file__).parent / "fixtures/recorded_itsdangerous_claims.json").read_text(encoding="utf-8"))
    a = AnalysisResult.model_validate(recorded["analysis"])
    answer,_,audit = validate_claim_response(recorded["response"],a,recorded["references"])
    assert "TimedSerializer" not in answer
    assert "base64" in answer or "serializing" in answer
    assert any("definition_not_cited:TimedSerializer" in row["reasons"] for row in audit)


def test_one_hop_graph_expansion_stays_in_snapshot_and_ignores_import_only_edges(monkeypatch):
    a,_ = fixture()
    edge = ChangeImpactEdge(source_node="timed.py::one",target_node="foreign.py::two",
        source_file="timed.py",target_file="foreign.py",relationship="direct_call",
        impact_basis="direct_static",explanation="fixture",evidence=[
            ProfileEvidence(path="foreign.py",start_line=1,end_line=2)])
    monkeypatch.setattr(claim_grounding,"build_intelligence_report",lambda _:SimpleNamespace(change_impact_edges=[edge]))
    selected = expand_evidence(a,"Explain architecture workflow",a.chunks[:1],100)
    assert all(c.path != "foreign.py" for c in selected)
