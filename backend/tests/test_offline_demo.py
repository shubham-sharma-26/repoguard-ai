from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import database, main
from app.main import app
from app.schemas import AnalysisResult
from app.services.offline_demo import DEMO_ID, load_offline_demo
from app.services.reporting import source_range_is_indexed


def test_offline_demo_is_hidden_when_not_explicitly_enabled(monkeypatch) -> None:
    monkeypatch.setattr(
        main,
        "settings",
        main.settings.model_copy(update={"offline_demo_enabled": False}),
    )

    with TestClient(app) as client:
        assert client.get("/api/demo").status_code == 404
        assert client.get(f"/api/analyses/{DEMO_ID}").status_code == 404


def test_opt_in_demo_uses_bundled_snapshot_without_polluting_history(tmp_path, monkeypatch) -> None:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'demo-isolation.db'}",
        connect_args={"check_same_thread": False},
    )
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(
        main,
        "settings",
        main.settings.model_copy(update={"offline_demo_enabled": True}),
    )
    monkeypatch.setattr("app.services.rag.configured_llm_provider", lambda _settings: None)
    demo_loads = 0
    real_demo_loader = main.load_offline_demo

    def count_demo_loads():
        nonlocal demo_loads
        demo_loads += 1
        return real_demo_loader()

    monkeypatch.setattr(main, "load_offline_demo", count_demo_loads)

    existing = AnalysisResult(
        id="preexisting-user-snapshot",
        owner="owner",
        name="existing",
        url="https://github.com/owner/existing",
        commit_sha="b" * 40,
        default_branch="main",
        analyzed_at=datetime.now(UTC),
        status="completed",
        file_count=0,
        total_bytes=0,
        languages={},
        files=[],
        symbols=[],
        findings=[],
        chunks=[],
        skipped=[],
        tool_versions={},
        duration_ms=1,
    )
    database.save_analysis(existing.model_dump(mode="json"))

    with TestClient(app) as client:
        advertised = client.get("/api/demo")
        assert advertised.status_code == 200
        assert advertised.json() == {"enabled": True}
        assert demo_loads == 0  # The dashboard availability check does not run scanners.

        detail_response = client.get(f"/api/analyses/{DEMO_ID}")
        assert detail_response.status_code == 200
        assert demo_loads == 1
        detail = detail_response.json()
        assert detail["is_demo"] is True
        assert detail["url"].startswith("offline-demo://")
        assert detail["embedding_status"] == "not_configured"
        assert {file["path"] for file in detail["files"]} >= {
            "README.md",
            "src/demo_app.py",
            "src/service.py",
            "web/client.ts",
        }
        assert any(symbol["name"] == "create_preview" for symbol in detail["symbols"])

        report_response = client.get(f"/api/analyses/{DEMO_ID}/intelligence-report")
        assert report_response.status_code == 200
        report = report_response.json()
        assert report["is_demo"] is True
        assert report["starting_guide"]
        assert report["change_impact_edges"]
        assert any(
            finding["rule_id"] == "B602" and finding["path"] == "src/service.py"
            for finding in report["findings"]
        )
        assert report["recommendations"]

        answer = client.post(
            f"/api/analyses/{DEMO_ID}/ask",
            json={"question": "Where is create_preview defined?"},
        ).json()
        assert answer["generation_mode"] == "local"
        assert answer["provider_status"] == "not_configured"
        assert answer["provider_name"] == "local"
        assert answer["evidence_sufficient"] is True
        assert answer["citations"][0]["path"] == "src/service.py"

        snapshot = load_offline_demo()
        citation = answer["citations"][0]
        assert citation["commit_sha"] == snapshot.commit_sha
        assert source_range_is_indexed(
            snapshot, citation["path"], citation["start_line"], citation["end_line"]
        )

        purpose_answer = client.post(
            f"/api/analyses/{DEMO_ID}/ask",
            json={"question": "What is the best thing in my project?"},
        ).json()
        flow_answer = client.post(
            f"/api/analyses/{DEMO_ID}/ask",
            json={
                "question": "Explain how the preview request flows from the API handler to the service function. "
                "Show the source references."
            },
        ).json()
        assert purpose_answer["evidence_sufficient"] is True
        assert "Repository documentation describes its purpose" in purpose_answer["answer"]
        assert flow_answer["generation_mode"] == "local"
        assert flow_answer["provider_name"] == "local"
        assert flow_answer["evidence_sufficient"] is True
        assert "Route binding:" in flow_answer["answer"]
        assert "Direct-call edge:" in flow_answer["answer"]
        assert "submit_preview" in flow_answer["answer"]
        assert "create_preview" in flow_answer["answer"]
        assert "test_create_preview_returns_output" not in flow_answer["answer"]
        assert "submitPreview" not in flow_answer["answer"]
        assert flow_answer["answer"] != purpose_answer["answer"]
        assert all(
            citation["commit_sha"] == snapshot.commit_sha
            and source_range_is_indexed(
                snapshot, citation["path"], citation["start_line"], citation["end_line"]
            )
            for citation in flow_answer["citations"]
        )

        findings_answer = client.post(
            f"/api/analyses/{DEMO_ID}/ask",
            json={"question": "What static analysis findings were detected?"},
        ).json()
        assert findings_answer["generation_mode"] == "local"
        assert "High: 1" in findings_answer["answer"]
        assert "B602" in findings_answer["answer"]
        assert findings_answer["citations"][0]["path"] == "src/service.py"

        markdown = client.get(f"/api/analyses/{DEMO_ID}/report.md")
        json_report = client.get(f"/api/analyses/{DEMO_ID}/report.json")
        assert markdown.status_code == 200
        assert "not a live GitHub analysis" in markdown.text
        assert json_report.status_code == 200
        assert json_report.json()["is_demo"] is True
        assert json_report.json()["intelligence_report"]["is_demo"] is True
        assert any(
            finding["rule_id"] == "B602"
            for finding in json_report.json()["intelligence_report"]["findings"]
        )

        history = client.get("/api/analyses").json()
        assert [item["id"] for item in history] == ["preexisting-user-snapshot"]

    engine.dispose()
