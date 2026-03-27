from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.services.evaluation import run_fixture_eval_suite
from app.services.sessions import SessionStore


def _prepare_generated_report(client: TestClient) -> tuple[str, dict]:
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    demo_response = client.post(f"/api/sessions/{session_id}/load-demo/messy_operations")
    demo_response.raise_for_status()
    actions = demo_response.json()["repair_plan"]["actions"]
    approved = [
        item["action_id"]
        for item in actions
        if item["kind"]
        in {
            "trim_whitespace",
            "normalize_blank_to_null",
            "normalize_category_case",
            "parse_datetime",
        }
    ]
    client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={
            "action_decisions": [
                *[{"action_id": action_id, "decision": "apply"} for action_id in approved],
                *[
                    {"action_id": item["action_id"], "decision": "defer"}
                    for item in actions
                    if item.get("requires_review") and item["action_id"] not in approved
                ],
            ]
        },
    ).raise_for_status()
    client.get(f"/api/sessions/{session_id}/semantic-model").raise_for_status()
    client.post(
        f"/api/sessions/{session_id}/intent",
        json={"prompt": "Monitor SLA risk and incident backlog for leadership this week."},
    ).raise_for_status()
    report_response = client.post(f"/api/sessions/{session_id}/generate-report")
    report_response.raise_for_status()
    return session_id, report_response.json()


def test_wording_only_refinement_preserves_metrics_and_updates_methodology() -> None:
    client = TestClient(app)
    session_id, initial_snapshot = _prepare_generated_report(client)

    initial_metrics = initial_snapshot["computed_report_data"]["metrics"]

    refine_response = client.post(
        f"/api/sessions/{session_id}/refine",
        json={"instruction": "Tighten the summary for executives and emphasize SLA risk.", "scope": "summary"},
    )
    refine_response.raise_for_status()
    payload = refine_response.json()

    assert payload["session"]["stage"] == "report_refined"
    assert payload["computed_report_data"]["metrics"] == initial_metrics
    assert payload["refinement_history"][-1]["recomputed"] is False
    assert payload["rendered_report"]["revision_count"] == 1
    assert payload["rendered_report"]["export_ready"] is (not payload["report_quality_check"]["export_blocked"])
    assert payload["methodology"]["refinement_summary"]


def test_full_report_refinement_recomputes_and_changes_archetype() -> None:
    client = TestClient(app)
    session_id, initial_snapshot = _prepare_generated_report(client)

    initial_archetype = initial_snapshot["report_plan"]["archetype"]

    refine_response = client.post(
        f"/api/sessions/{session_id}/refine",
        json={
            "instruction": "Compare queue performance instead of monitoring current risk.",
            "scope": "full_report",
        },
    )
    refine_response.raise_for_status()
    payload = refine_response.json()

    assert payload["refinement_history"][-1]["recomputed"] is True
    assert payload["report_plan"]["archetype"] != initial_archetype
    assert payload["report_plan"]["archetype"] == "Comparison Report"
    assert payload["intent_brief"]["analysis_type"] == "comparison"
    assert payload["methodology"]["report_plan_summary"]


def test_html_export_returns_renderer_owned_document_and_records_metadata() -> None:
    client = TestClient(app)
    session_id, report_snapshot = _prepare_generated_report(client)
    assert report_snapshot["report_quality_check"]["export_blocked"] is False, report_snapshot["report_quality_check"]

    export_response = client.get(f"/api/sessions/{session_id}/export/html")
    export_response.raise_for_status()

    assert export_response.headers["content-type"].startswith("text/html")
    assert "<!DOCTYPE html>" in export_response.text
    assert report_snapshot["rendered_report"]["title_text"] in export_response.text
    assert "Executive summary" in export_response.text
    assert "<svg" in export_response.text
    assert "Evidence appendix" not in export_response.text
    assert "Formula drilldown" not in export_response.text
    assert "Deterministic boundary" not in export_response.text
    assert "report blueprint" not in export_response.text.lower()
    assert export_response.text.count('class="metric-card"') <= 4
    assert export_response.text.count('class="section-card"') <= 3
    assert "chart-safe payload is not available" not in export_response.text

    session_response = client.get(f"/api/sessions/{session_id}")
    session_response.raise_for_status()
    session_payload = session_response.json()

    assert session_payload["session"]["stage"] == "exported_html"
    assert session_payload["rendered_report"]["export_ready"] is True
    assert {artifact["format"] for artifact in session_payload["rendered_report"]["export_artifacts"]} == {"html"}
    assert any("HTML export" in line for line in session_payload["methodology"]["export_summary"])


def test_pdf_export_creates_artifact_and_updates_methodology() -> None:
    client = TestClient(app)
    session_id, report_snapshot = _prepare_generated_report(client)
    assert report_snapshot["report_quality_check"]["export_blocked"] is False, report_snapshot["report_quality_check"]

    export_response = client.post(f"/api/sessions/{session_id}/export/pdf")
    export_response.raise_for_status()

    assert export_response.headers["content-type"].startswith("application/pdf")
    assert export_response.content.startswith(b"%PDF")

    session_response = client.get(f"/api/sessions/{session_id}")
    session_response.raise_for_status()
    session_payload = session_response.json()

    assert session_payload["session"]["stage"] == "exported_pdf"
    assert session_payload["rendered_report"]["export_ready"] is True
    assert {artifact["format"] for artifact in session_payload["rendered_report"]["export_artifacts"]} == {"html", "pdf"}
    assert any("PDF export" in line for line in session_payload["methodology"]["export_summary"])


def test_html_export_blocks_when_report_qc_fails() -> None:
    client = TestClient(app)
    session_id, _ = _prepare_generated_report(client)

    store = SessionStore(get_settings())
    store.update_fields(
        session_id,
        report_quality_check_json=store.get_snapshot(session_id).report_quality_check.model_copy(
            update={"verdict": "fail", "export_blocked": True}
        ).model_dump_json(),
    )

    export_response = client.get(f"/api/sessions/{session_id}/export/html")
    assert export_response.status_code == 400
    assert "blocked" in export_response.text.lower()


def test_eval_runtime_executes_fixture_suite_and_persists_results() -> None:
    client = TestClient(app)
    session_id = client.post("/api/sessions").json()["session"]["session_id"]

    evaluation_response = client.post(f"/api/sessions/{session_id}/evaluate")
    evaluation_response.raise_for_status()
    payload = evaluation_response.json()

    assert payload["session"]["stage"] == "evaluated"
    assert payload["evaluation_results"]["suite_name"] == "fixture_report_runtime"
    assert len(payload["evaluation_results"]["outcomes"]) >= 6
    assert any(outcome["passed"] for outcome in payload["evaluation_results"]["outcomes"])
    assert payload["methodology"]["evaluation_summary"]


def test_fixture_eval_suite_can_be_scoped_to_selected_dataset() -> None:
    results = run_fixture_eval_suite(get_settings(), dataset_ids=["finance_variance"])

    assert results.suite_name == "fixture_report_runtime"
    assert len(results.outcomes) == 1
    assert results.outcomes[0].case_id == "finance_variance"
