from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import polars as pl
import pytest
from fastapi.testclient import TestClient

from app.api import routes as api_routes
from app.config import get_settings
from app.main import app
from app.models.contracts import (
    AiRuntimeMetadata,
    ModuleAiUsageSummary,
    ReportBrief,
    ReportContract,
    ReportFilterSelection,
    ReportGenerationRun,
    ReportQualityCheck,
    ReportQualityCheckItem,
    StoryboardBlock,
)
from app.services import ai_runtime, intent, methodology, profiling, provider_runtime, report_compute, report_contract_planner as report_contract_planner_service, report_follow_up as report_follow_up_service, report_planning, report_quality, report_rendering, report_visual_registry, report_writer, semantic, sessions as sessions_service
from app.services.sessions import SessionStore
from app.services.report_contract_planner import FixtureReportContractPlanner
from backend.tests.helpers import dataset_path, load_manifest, sample_dataset_path


class _StubHttpxResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = payload if isinstance(payload, str) else json.dumps(payload)

    def json(self) -> object:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _report_writer_test_request() -> report_writer.ReportWriterRequest:
    return report_writer.ReportWriterRequest(
        session_id="report-writer-session",
        audience="executive",
        report_mode="executive",
        operator_question="How long are patients waiting before a provider sees them?",
        decision_summary="Summarize average wait time and the patient groups carrying the longest delays.",
        story_title="ED Wait Time Review",
        story_subtitle="Executive wait-time summary",
        archetype="Executive Summary",
        quality_notes=["Keep the executive summary concise and grounded in deterministic facts."],
        sections=[
            report_writer.ReportWriterSectionFact(
                section_id="wait-time-overview",
                title="Average time to provider",
                section_type="hero_kpi",
                question_answered="How long are patients waiting before a provider sees them?",
                why_this_section_exists="It answers the primary question directly.",
                audience_fit="executive",
                relevance_score=0.97,
                relevance_reason="Wait time is the main access KPI for this report.",
                visual_strategy="kpi_card",
                metric_focus=["avg_time_to_provider"],
                key_facts=[
                    "Average time to provider is 47.8 minutes.",
                    "The longest waits are concentrated in two patient segments.",
                ],
                caveats=["18 encounters were excluded because provider_seen_datetime was missing."],
            )
        ],
    )


def _report_writer_success_payload() -> dict[str, object]:
    return {
        "output": [
            {
                "content": [
                    {
                        "type": "output_text",
                        "text": json.dumps(
                            {
                                "report_mode": "executive",
                                "executive_thesis": "ED waits are elevated enough to merit targeted operational review.",
                                "audience_summary": "Leadership needs the overall wait signal and the highest-risk segments.",
                                "executive_summary": [
                                    "Average time to provider is 47.8 minutes.",
                                    "Two patient segments account for the longest delays.",
                                ],
                                "sections": [
                                    {
                                        "section_id": "wait-time-overview",
                                        "title": "Average time to provider",
                                        "section_type": "hero_kpi",
                                        "question_answered": "How long are patients waiting before a provider sees them?",
                                        "why_this_section_exists": "It answers the primary question directly.",
                                        "audience_fit": "executive",
                                        "relevance_score": 0.97,
                                        "relevance_reason": "Wait time is the main access KPI for this report.",
                                        "visual_strategy": "kpi_card",
                                        "metric_focus": ["avg_time_to_provider"],
                                        "narrative_goal": "Summarize the overall wait-time signal for leaders.",
                                        "narrative_paragraphs": [
                                            "Average time to provider is 47.8 minutes, which is elevated for an executive access review.",
                                        ],
                                        "insight_claims": ["ED wait time is materially elevated."],
                                        "quality_notes": ["Grounded in deterministic wait-time calculations."],
                                    }
                                ],
                                "quality_notes": ["Narrative stayed inside the deterministic metric boundary."],
                            }
                        ),
                    }
                ]
            }
        ]
    }


def _report_writer_ollama_success_payload() -> dict[str, object]:
    return {
        "message": {
            "content": json.dumps(
                {
                    "report_mode": "executive",
                    "executive_thesis": "Ollama recovered the executive brief after an OpenAI outage.",
                    "audience_summary": "Leadership can still review the wait-time signal while OpenAI is unavailable.",
                    "executive_summary": [
                        "Average time to provider is 47.8 minutes.",
                        "The report writer recovered through the Ollama backup path.",
                    ],
                    "sections": [
                        {
                            "section_id": "wait-time-overview",
                            "title": "Average time to provider",
                            "section_type": "hero_kpi",
                            "question_answered": "How long are patients waiting before a provider sees them?",
                            "why_this_section_exists": "It answers the primary question directly.",
                            "audience_fit": "executive",
                            "relevance_score": 0.97,
                            "relevance_reason": "Wait time is the main access KPI for this report.",
                            "visual_strategy": "kpi_card",
                            "metric_focus": ["avg_time_to_provider"],
                            "narrative_goal": "Summarize the overall wait-time signal for leaders.",
                            "narrative_paragraphs": [
                                "Average time to provider is 47.8 minutes, and the Ollama backup recovered the draft after an OpenAI outage.",
                            ],
                            "insight_claims": ["ED wait time is materially elevated."],
                            "quality_notes": ["Grounded in deterministic wait-time calculations."],
                        }
                    ],
                    "quality_notes": ["Narrative stayed inside the deterministic metric boundary."],
                }
            )
        }
    }


def _report_writer_ollama_polished_payload() -> dict[str, object]:
    return {
        "message": {
            "content": json.dumps(
                {
                    "report_mode": "executive",
                    "executive_thesis": "A second local review pass tightened the brief around the strongest wait-time signal.",
                    "audience_summary": "Leadership gets a cleaner, more grounded summary after the local reviewer pass.",
                    "executive_summary": [
                        "Average time to provider is 47.8 minutes.",
                        "Two patient segments still drive the longest delays.",
                    ],
                    "implications": ["The delay pattern is concentrated enough to justify targeted escalation."],
                    "recommended_actions": ["Review the two longest-delay segments first."],
                    "watchouts": ["Grounding stayed inside the deterministic section facts."],
                    "operational_summary": [],
                    "bottlenecks": [],
                    "key_changes": [],
                    "intervention_guidance": [],
                    "analyst_findings": ["The executive brief now states the strongest supported claim more directly."],
                    "driver_hypotheses": [],
                    "next_questions": [],
                    "sections": [
                        {
                            "section_id": "wait-time-overview",
                            "title": "Average time to provider",
                            "section_type": "hero_kpi",
                            "question_answered": "How long are patients waiting before a provider sees them?",
                            "why_this_section_exists": "It answers the primary question directly.",
                            "audience_fit": "executive",
                            "relevance_score": 0.97,
                            "relevance_reason": "Wait time is the main access KPI for this report.",
                            "visual_strategy": "kpi_card",
                            "metric_focus": ["avg_time_to_provider"],
                            "narrative_goal": "Summarize the overall wait-time signal for leaders.",
                            "what_the_data_says": "Average time to provider is 47.8 minutes.",
                            "what_it_suggests": "The delay pattern is concentrated rather than diffuse.",
                            "why_it_matters_now": "Leadership can focus intervention on the segments driving the longest waits.",
                            "narrative_paragraphs": [
                                "Average time to provider is 47.8 minutes, and the delay pattern is concentrated in two patient segments.",
                            ],
                            "insight_claims": ["ED wait time is materially elevated."],
                            "recommended_actions": ["Review the two highest-delay segments first."],
                            "next_questions": [],
                            "quality_notes": ["Grounded in deterministic wait-time calculations."],
                        }
                    ],
                    "quality_notes": ["Narrative stayed inside the deterministic metric boundary."],
                    "reviewer_pass_applied": True,
                    "reviewer_focus": ["clarity"],
                    "reviewer_summary": ["Local reviewer pass tightened wording and removed filler."],
                }
            )
        }
    }


def _report_writer_ollama_compact_success_payload() -> dict[str, object]:
    return {
        "message": {
            "content": json.dumps(
                {
                    "executive_thesis": "Ollama recovered the executive brief after an OpenAI outage.",
                    "audience_summary": "Leadership can still review the wait-time signal while OpenAI is unavailable.",
                    "executive_summary": [
                        "Average time to provider is 47.8 minutes.",
                        "The report writer recovered through the Ollama backup path.",
                    ],
                    "implications": ["The longest delays remain concentrated in a small set of patient segments."],
                    "recommended_actions": ["Review the highest-delay segments first."],
                    "watchouts": ["Ground every statement in the deterministic wait-time facts."],
                    "sections": [
                        {
                            "section_id": "wait-time-overview",
                            "narrative_goal": "Summarize the overall wait-time signal for leaders.",
                            "what_the_data_says": "Average time to provider is 47.8 minutes.",
                            "what_it_suggests": "The delay burden is concentrated rather than diffuse.",
                            "why_it_matters_now": "Leadership can focus intervention on the patient groups carrying the longest delays.",
                            "narrative_paragraphs": [
                                "Average time to provider is 47.8 minutes, and the longest waits remain concentrated in two patient segments."
                            ],
                            "recommended_actions": ["Review the two highest-delay segments first."],
                            "quality_notes": ["Grounded in deterministic wait-time calculations."],
                        }
                    ],
                    "quality_notes": ["Narrative stayed inside the deterministic metric boundary."],
                    "reviewer_pass_applied": False,
                    "reviewer_focus": [],
                    "reviewer_summary": [],
                }
            )
        }
    }


def _report_writer_ollama_compact_polished_payload() -> dict[str, object]:
    return {
        "message": {
            "content": json.dumps(
                {
                    "executive_thesis": "A second local review pass tightened the brief around the strongest wait-time signal.",
                    "audience_summary": "Leadership gets a cleaner, more grounded summary after the local reviewer pass.",
                    "executive_summary": [
                        "Average time to provider is 47.8 minutes.",
                        "Two patient segments still drive the longest delays.",
                    ],
                    "implications": ["The delay pattern is concentrated enough to justify targeted escalation."],
                    "recommended_actions": ["Review the two longest-delay segments first."],
                    "watchouts": ["Grounding stayed inside the deterministic section facts."],
                    "sections": [
                        {
                            "section_id": "wait-time-overview",
                            "narrative_goal": "Summarize the overall wait-time signal for leaders.",
                            "what_the_data_says": "Average time to provider is 47.8 minutes.",
                            "what_it_suggests": "The delay pattern is concentrated rather than diffuse.",
                            "why_it_matters_now": "Leadership can focus intervention on the segments driving the longest waits.",
                            "narrative_paragraphs": [
                                "Average time to provider is 47.8 minutes, and the delay pattern is concentrated in two patient segments."
                            ],
                            "recommended_actions": ["Review the two highest-delay segments first."],
                            "quality_notes": ["Grounded in deterministic wait-time calculations."],
                        }
                    ],
                    "quality_notes": ["Narrative stayed inside the deterministic metric boundary."],
                    "reviewer_pass_applied": True,
                    "reviewer_focus": ["clarity"],
                    "reviewer_summary": ["Local reviewer pass tightened wording and removed filler."],
                }
            )
        }
    }


def _report_contract_test_request() -> report_contract_planner_service.ReportContractPlannerRequest:
    return report_contract_planner_service.ReportContractPlannerRequest(
        session_id="contract-session",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary="Healthcare encounter workbook with wait-time fields.",
        domain_resolution_confidence="high",
        domain_resolution_reasons=["Encounter timing fields support healthcare wait-time analysis."],
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="one row per encounter",
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=["facility", "arrival_datetime", "time_to_provider_minutes"],
        restricted_fields=[],
        protected_fields=["patient_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, "time_to_provider_minutes"],
        candidate_dimensions=["facility"],
        candidate_time_fields=["arrival_datetime"],
        kpi_candidates=[],
        derived_metrics=[],
        supported_archetypes=["Executive Summary", "Trend Analysis"],
        prompt="What is the overall average time to provider?",
    )


def _build_healthcare_fixture_quality(
    *,
    session_id: str,
    workbook_name: str,
    prompt: str,
    domain_reason: str,
    monkeypatch: pytest.MonkeyPatch | None = None,
    acceptance_mode: bool = False,
) -> tuple[report_quality.ReportQualityCheck, report_writer.ReportBrief, ReportContract, report_planning.ReportPlan]:
    loaded = profiling.load_dataset(sample_dataset_path(workbook_name))
    profile = profiling.build_profile(session_id, loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": [domain_reason],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id=session_id,
        dataset_name=workbook_name,
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt=prompt,
    )
    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)
    report_intent = report_contract_planner_service.build_report_intent(contract)
    report_storyboard = report_contract_planner_service.build_report_storyboard(contract)
    plan = report_planning.build_report_plan(
        session_id=session_id,
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    if monkeypatch is not None:
        if acceptance_mode:
            monkeypatch.setenv("WORKFLOW_ACCEPTANCE_MODE", "true")
        monkeypatch.setattr(report_writer, "create_report_writer_provider", lambda: report_writer.FixtureReportWriter())
    else:
        original_provider_factory = report_writer.create_report_writer_provider
        report_writer.create_report_writer_provider = lambda: report_writer.FixtureReportWriter()
    try:
        brief = report_writer.build_report_brief(
            session_id=session_id,
            report_intent=report_intent,
            report_storyboard=report_storyboard,
            report_plan=plan,
            computed_report_data=computed,
        )
    finally:
        if monkeypatch is None:
            report_writer.create_report_writer_provider = original_provider_factory
    rendered = report_rendering.build_rendered_report(
        session_id=session_id,
        profile=profile,
        report_brief=brief,
        report_intent=report_intent,
        report_storyboard=report_storyboard,
        report_contract=contract,
        report_plan=plan,
        computed_report_data=computed,
    )
    quality = report_quality.build_report_quality_check(
        session_id=session_id,
        semantic_model=semantic_model,
        report_plan=plan,
        computed_report_data=computed,
        report_brief=brief,
        rendered_report=rendered,
        report_intent=report_intent,
        report_storyboard=report_storyboard,
        report_contract=contract,
    )
    return quality, brief, contract, plan


def _iso_ago(seconds: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def test_report_plan_uses_operations_monitoring_archetype() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    brief = intent.build_intent_brief(
        "ops-session",
        "Monitor current incident backlog, SLA risk, and open-ticket pressure for leadership.",
        semantic_model,
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        intent_brief=brief,
        methodology_summary=None,
    )

    assert plan.archetype == "Operational Monitoring View"
    assert plan.primary_measure == "actual_hours"
    assert plan.primary_time_field in {"opened_at", "closed_at"}


def test_report_plan_falls_back_when_requested_shape_is_unsupported() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe).model_copy(
        update={"time_fields": []}
    )
    brief = intent.build_intent_brief(
        "ops-session",
        "Show the incident trend over time for executive review.",
        semantic_model,
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        intent_brief=brief,
        methodology_summary=None,
    )

    assert plan.archetype == "Executive Summary"
    assert plan.fallback_reason


def test_demo_dataset_reference_endpoint_lists_messy_operations() -> None:
    client = TestClient(app)

    response = client.get("/api/reference/demo-datasets")
    response.raise_for_status()

    dataset_ids = {item["dataset_id"] for item in response.json()["datasets"]}
    assert "messy_operations" in dataset_ids


def test_demo_dataset_reference_endpoint_does_not_require_session_store() -> None:
    client = TestClient(app)
    app.dependency_overrides[api_routes.get_store] = lambda: (_ for _ in ()).throw(RuntimeError("store should not be required"))
    try:
        response = client.get("/api/reference/demo-datasets")
        response.raise_for_status()
    finally:
        app.dependency_overrides.pop(api_routes.get_store, None)


def test_generate_report_requires_repairs_to_be_approved() -> None:
    client = TestClient(app)

    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    client.post(f"/api/sessions/{session_id}/load-demo/messy_operations").raise_for_status()
    client.post(
        f"/api/sessions/{session_id}/intent",
        json={"prompt": "Show the incident trend and risk summary for executives."},
    ).raise_for_status()

    response = client.post(f"/api/sessions/{session_id}/generate-report")
    assert response.status_code == 400
    assert "Approve repairs" in response.text


def test_generate_report_from_demo_dataset_flow() -> None:
    client = TestClient(app)
    manifest = load_manifest("messy_operations")

    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    demo_response = client.post(f"/api/sessions/{session_id}/load-demo/messy_operations")
    demo_response.raise_for_status()
    demo_payload = demo_response.json()
    assert demo_payload["readiness_summary"]["conclusion"]
    assert demo_payload["readiness_summary"]["readiness_status"] in {"ready", "ready_with_caveats", "needs_review", "blocked"}
    assert demo_payload["repair_summary"]["what_executes_now"] or demo_payload["repair_summary"]["check_taxonomy"]
    assert demo_payload["repair_summary"]["next_action"]
    actions = demo_payload["repair_plan"]["actions"]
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

    approval_response = client.post(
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
    )
    approval_response.raise_for_status()

    client.get(f"/api/sessions/{session_id}/semantic-model").raise_for_status()
    client.post(
        f"/api/sessions/{session_id}/intent",
        json={"prompt": "Monitor SLA risk and incident backlog for leadership this week."},
    ).raise_for_status()

    report_response = client.post(f"/api/sessions/{session_id}/generate-report")
    report_response.raise_for_status()
    payload = report_response.json()

    assert payload["session"]["stage"] == "report_generated"
    assert payload["report_plan"]["archetype"] in manifest["acceptable_report_archetypes"]
    assert payload["computed_report_data"]["metrics"]
    assert payload["computed_report_data"]["visuals"]
    assert payload["rendered_report"]["blocks"]
    assert payload["report_brief"]["executive_thesis"]
    assert payload["report_quality_check"]["verdict"] in {"pass", "warn", "fail"}
    assert payload["methodology"]["report_plan_summary"]
    assert payload["methodology"]["metric_definitions"]


def _build_generated_demo_report_session(client: TestClient) -> str:
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    demo_response = client.post(f"/api/sessions/{session_id}/load-demo/messy_operations")
    demo_response.raise_for_status()
    actions = demo_response.json()["repair_plan"]["actions"]
    approved = [
        item["action_id"]
        for item in actions
        if item["kind"] in {"trim_whitespace", "normalize_blank_to_null", "normalize_category_case", "parse_datetime"}
    ]
    approval_response = client.post(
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
    )
    approval_response.raise_for_status()
    client.get(f"/api/sessions/{session_id}/semantic-model").raise_for_status()
    client.post(
        f"/api/sessions/{session_id}/intent",
        json={"prompt": "Monitor SLA risk and incident backlog for leadership this week."},
    ).raise_for_status()
    report_response = client.post(f"/api/sessions/{session_id}/generate-report")
    report_response.raise_for_status()
    assert report_response.json()["session"]["stage"] == "report_generated"
    return session_id


def test_to_report_brief_normalizes_title_cased_writer_report_mode() -> None:
    request = _report_writer_test_request()
    draft = report_writer._fallback_draft(request).model_copy(update={"report_mode": "Operational"})

    brief = report_writer._to_report_brief(
        session_id="normalized-mode-session",
        draft=draft,
        provider_name="stub",
        model_name="stub-report-writer",
    )

    assert brief.report_mode == "operational"


def test_report_writer_normalizes_direct_qwen_draft_with_grounded_section_fields() -> None:
    request = _report_writer_test_request()
    draft = report_writer.ReportWriterDraftResult(
        report_mode="executive",
        executive_thesis="Waits are elevated.",
        audience_summary="Leadership needs the top delay signal.",
        executive_summary=["Waits remain elevated."],
        implications=["A concentrated subset of patients is driving the delay."],
        recommended_actions=["Review the longest-delay segment."],
        watchouts=["Do not overgeneralize from one segment."],
        sections=[
            report_writer.ReportWriterDraftSection(
                section_id="wait-time-overview",
                title="Average time to provider",
                section_type="hero_kpi",
                question_answered="How long are patients waiting before a provider sees them?",
                why_this_section_exists="It answers the primary question directly.",
                audience_fit="executive",
                relevance_score=0.97,
                relevance_reason="Wait time is the main access KPI for this report.",
                visual_strategy="kpi_card",
                metric_focus=["avg_time_to_provider"],
                narrative_goal="Summarize the delay signal.",
                narrative_paragraphs=["Delays are concentrated in a smaller subset of patients."],
                insight_claims=[],
                recommended_actions=[],
                next_questions=[],
                quality_notes=[],
            )
        ],
        quality_notes=["Narrative stayed inside the deterministic metric boundary."],
    )

    normalized = report_writer._normalize_draft_result(request, draft)

    assert normalized.sections[0].what_the_data_says
    assert normalized.sections[0].what_it_suggests
    assert normalized.sections[0].why_it_matters_now
    assert normalized.sections[0].recommended_actions
    assert any("Average time to provider" in item for item in normalized.sections[0].insight_claims)


def test_report_writer_fallback_draft_strips_internal_scaffolding_and_formats_facts() -> None:
    request = report_writer.ReportWriterRequest(
        session_id="payer-local-fallback",
        audience="executive",
        report_mode="executive",
        operator_question="Which payer-plan combinations are driving the largest balance and denial burden?",
        decision_summary="Show where payer-plan balance exposure and denial burden are concentrated.",
        story_title="Payer balance and denial burden",
        archetype="Executive Summary",
        quality_notes=["Keep the narrative grounded in deterministic facts."],
        sections=[
            report_writer.ReportWriterSectionFact(
                section_id="payer-balance-denial",
                title="Denial burden",
                section_type="primary_analysis",
                question_answered="denial burden",
                why_this_section_exists="Derived from the prompt using the cleaned working-layer field catalog. Preferred visual from the prior storyboard selection.",
                audience_fit="executive",
                relevance_score=0.96,
                relevance_reason="Section concepts overlap with the operator question. The grouping dimension directly matches the business question.",
                visual_strategy="horizontal_bar",
                metric_focus=["Bal Amt"],
                key_facts=[
                    "Bal Amt: 5,479,261.7 None.",
                    "Top segment: No at 4,267,568.4 None on Bal Amt.",
                ],
                caveats=[],
            )
        ],
    )

    draft = report_writer._fallback_draft(request)
    payload = json.dumps(draft.model_dump(mode="json"))

    assert "Preferred visual from the prior storyboard selection" not in payload
    assert "Section concepts overlap with the operator question" not in payload
    assert "None." not in payload
    assert all("horizontal_bar" not in item for item in draft.sections[0].recommended_actions)
    assert any("horizontal bar chart" in item for item in draft.sections[0].recommended_actions)
    assert draft.sections[0].what_the_data_says == "Bal Amt: 5,479,261.7."
    assert draft.sections[0].what_it_suggests == "Top segment: No at 4,267,568.4 on Bal Amt."


def test_session_auto_revision_skips_warn_only_local_qwen32_narrative_rewrite() -> None:
    store = object.__new__(sessions_service.SessionStore)
    quality_check = ReportQualityCheck(
        session_id="session-auto-revision",
        verdict="warn",
        checks=[
            ReportQualityCheckItem(
                check_id="narrative-section-1-grounding",
                verdict="warn",
                title="Narrative grounding is thin",
                summary="Section needs a clearer metric reference.",
                fix_suggestion="State the main metric directly.",
                auto_fixable=True,
                fix_scope="narrative",
            ),
            ReportQualityCheckItem(
                check_id="narrative-section-1-rich-fields",
                verdict="warn",
                title="Section narrative is not fully expressive",
                summary="Section is missing one richer narrative field.",
                fix_suggestion="Populate the richer section fields.",
                auto_fixable=True,
                fix_scope="narrative",
            ),
        ],
    )
    report_brief = ReportBrief(
        session_id="session-auto-revision",
        strategy_provider="ollama",
        strategy_model="qwen2.5:32b",
        reviewer_pass_applied=True,
    )

    assert store._should_skip_local_narrative_auto_revision(quality_check, report_brief) is True
    assert store._report_auto_revision_focus(quality_check, report_brief) == []


def test_report_follow_up_supports_report_dataset_actionable_revision_and_unsupported_outcomes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODULE3_LLM_TEST_MODE", "fixture")
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)

    report_answer = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "What is the main takeaway from this report?"},
    )
    report_answer.raise_for_status()
    report_payload = report_answer.json()
    assert report_payload["latest_turn"]["outcome"] == "answered_from_report"
    assert report_payload["latest_turn"]["intent_lane"] == "explain"
    assert report_payload["latest_turn"]["report_change_consequence"] == "no_report_change"
    assert report_payload["thread"][-1]["provider"] in {"fixture", "deterministic", "openai", "ollama"}

    actionable_answer = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "Add a 4th part to the storyboard to make the report longer."},
    )
    actionable_answer.raise_for_status()
    actionable_payload = actionable_answer.json()
    assert actionable_payload["latest_turn"]["outcome"] == "actionable_report_edit"
    assert actionable_payload["latest_turn"]["intent_lane"] == "edit_analysis"
    assert actionable_payload["latest_turn"]["report_change_consequence"] == "proposal_only"
    assert actionable_payload["latest_turn"]["edit_proposal"]["intent"] == "add_section"
    assert actionable_payload["latest_turn"]["edit_proposal"]["state"] == "needs_input"
    assert actionable_payload["latest_turn"]["edit_proposal"]["choices"]

    revision_answer = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "Revise this report to focus on queue backlog by owner."},
    )
    revision_answer.raise_for_status()
    revision_payload = revision_answer.json()
    assert revision_payload["latest_turn"]["outcome"] == "requires_report_revision"
    assert revision_payload["latest_turn"]["scope"] == "requires_new_report"
    assert revision_payload["latest_turn"]["report_change_consequence"] == "needs_new_report"
    assert any(item["action"] == "report_revision" for item in revision_payload["latest_turn"]["suggested_actions"])

    unsupported_answer = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "What is the patient satisfaction score for these incidents?"},
    )
    unsupported_answer.raise_for_status()
    unsupported_payload = unsupported_answer.json()
    assert unsupported_payload["latest_turn"]["outcome"] == "unsupported"
    assert any(item["action"] == "new_question" for item in unsupported_payload["latest_turn"]["suggested_actions"])


def test_report_follow_up_apply_endpoint_updates_storyboard_and_preserves_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)

    def _stub_execute(self, session_id: str, *, started_at: str, generation_token: str) -> None:
        time.sleep(0.2)
        return None

    monkeypatch.setattr(SessionStore, "_execute_report_generation", _stub_execute)

    actionable = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "Change the visual for section 1."},
    )
    actionable.raise_for_status()
    actionable_payload = actionable.json()
    latest_turn = actionable_payload["latest_turn"]
    assert latest_turn["outcome"] == "actionable_report_edit"
    assert latest_turn["edit_proposal"]["intent"] == "change_visual"
    assert latest_turn["edit_proposal"]["state"] == "needs_input"
    assert len(latest_turn["edit_proposal"]["choices"]) >= 4
    assert any(choice.get("tier") == "advanced" for choice in latest_turn["edit_proposal"]["choices"])
    choice_id = latest_turn["edit_proposal"]["choices"][0]["choice_id"]

    applied = client.post(
        f"/api/sessions/{session_id}/report-follow-up/{latest_turn['turn_id']}/apply",
        json={"choice_id": choice_id},
    )
    applied.raise_for_status()
    applied_payload = applied.json()

    assert applied_payload["report_follow_up_thread"][-1]["applied_at"]
    assert applied_payload["report_follow_up_thread"][-1]["applied_via"] == "storyboard_update"
    assert applied_payload["report_follow_up_thread"][-1]["edit_proposal"]["state"] == "ready"
    assert applied_payload["report_generation_run"]["status"] == "running"


def test_report_generation_job_helpers_keep_unstarted_worker_registered() -> None:
    session_id = "startup-helper-session"
    generation_token = "startup-helper-token"
    worker = threading.Thread(target=lambda: None, daemon=True)

    sessions_service._clear_report_generation_job(session_id, generation_token)
    sessions_service._register_report_generation_job(session_id, generation_token, worker)
    try:
        assert sessions_service._report_generation_job_running(session_id) is True
        assert sessions_service._report_generation_worker_started(session_id, generation_token) is False
        assert sessions_service._report_generation_worker_alive(session_id, generation_token) is False
        assert sessions_service._report_generation_job_running(session_id) is True
    finally:
        sessions_service._clear_report_generation_job(session_id, generation_token)


def test_report_follow_up_returns_blocked_reason_when_visual_target_cannot_be_resolved() -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)

    actionable = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "Change the visual for section 9 to a butterfly chart."},
    )
    actionable.raise_for_status()
    payload = actionable.json()
    proposal = payload["latest_turn"]["edit_proposal"]

    assert payload["latest_turn"]["outcome"] == "actionable_report_edit"
    assert proposal["intent"] == "change_visual"
    assert proposal["state"] == "blocked"
    assert proposal["blocked_request_reason"]
    assert "Reference the section" in proposal["blocked_request_reason"]


def test_healthcare_semantic_model_exposes_benchmark_policies_and_aliases() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("hc-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    provider_policy = next(policy for policy in semantic_model.benchmark_policies if policy.metric_key == "avg_time_to_provider")

    assert semantic_model.benchmark_policies
    assert provider_policy.status == "available"
    assert provider_policy.target_value == 30.0
    assert provider_policy.lower_bound_value == 0.0
    assert provider_policy.upper_bound_value == 45.0
    assert "avg_time_to_provider" in semantic_model.concept_aliases
    assert any("healthcare-first" in note.lower() for note in semantic_model.supportability_notes)


def test_report_compute_uses_semantic_benchmark_values_for_healthcare_kpi_visuals() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("hc-kpi-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="hc-kpi-session",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary="Healthcare encounter workbook with wait-time fields.",
        domain_resolution_confidence="high",
        domain_resolution_reasons=["Encounter timing fields support healthcare wait-time analysis."],
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Operational Monitoring View"],
        prompt="What is the overall average time to provider?",
    )
    draft = report_contract_planner_service.FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)
    blocks = list(contract.analysis_blocks)
    blocks[0] = blocks[0].model_copy(
        update={
            "recommended_visual": "traffic_light",
            "selection_reason": "Test traffic-light benchmark coverage for a scalar healthcare KPI.",
            "status": "confirmed",
        }
    )
    contract = contract.model_copy(update={"analysis_blocks": blocks, "status": "confirmed"})
    storyboard = report_contract_planner_service.build_report_storyboard(contract)
    plan = report_planning.build_report_plan(
        session_id="hc-kpi-session",
        profile=profile,
        semantic_model=semantic_model,
        report_storyboard=storyboard,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)

    traffic_light = next(visual for visual in computed.visuals if visual.kind == "traffic_light")
    row = traffic_light.rows[0]

    assert row["Target"] == 30.0
    assert row["Lower Bound"] == 0.0
    assert row["Upper Bound"] == 45.0


def test_report_follow_up_blocks_traffic_light_when_section_is_not_scalar() -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)
    store = SessionStore(get_settings())
    snapshot = store.get_snapshot(session_id)
    storyboard = snapshot.report_storyboard
    contract = snapshot.report_contract
    semantic_model = snapshot.semantic_model
    profile = snapshot.profile

    assert storyboard is not None
    assert contract is not None
    assert semantic_model is not None
    assert profile is not None

    second_block = storyboard.blocks[0].model_copy(
        update={
            "block_id": "queue-pressure",
            "title": "Queue pressure",
            "question_answered": "Which queues are carrying the highest incident volume?",
            "grouping_dimension": "queue",
            "recommended_visual": "horizontal_bar",
            "selection_reason": "A ranked queue comparison produces a non-scalar section for follow-up edit coverage.",
            "status": "confirmed",
        }
    )
    next_storyboard = storyboard.model_copy(update={"blocks": [*storyboard.blocks, second_block]})
    next_contract = contract.model_copy(update={"analysis_blocks": next_storyboard.blocks})
    next_plan = report_planning.build_report_plan(
        session_id=session_id,
        profile=profile,
        semantic_model=semantic_model,
        report_storyboard=next_storyboard,
        report_contract=next_contract,
        intent_brief=snapshot.intent_brief,
    )
    next_computed = report_compute.build_computed_report_data(
        next_plan,
        semantic_model,
        store._load_cleaned_dataframe(session_id),
    )
    next_snapshot = snapshot.model_copy(
        update={
            "report_storyboard": next_storyboard,
            "report_contract": next_contract,
            "report_plan": next_plan,
            "computed_report_data": next_computed,
        }
    )

    latest_turn = report_follow_up_service.answer_follow_up(
        session_id=session_id,
        question="Make section 2 a traffic light.",
        snapshot=next_snapshot,
        profile=profile,
        semantic_model=semantic_model,
        dataframe_loader=lambda: store._load_cleaned_dataframe(session_id),
        contract_request_builder=lambda prompt, follow_up_answers=None: store._build_report_contract_request(
            session_id,
            prompt=prompt,
            follow_up_answers=follow_up_answers,
        ),
    )
    proposal = latest_turn.edit_proposal

    assert latest_turn.intent_lane == "edit_presentation"
    assert latest_turn.truth_source == "computed_report"
    assert proposal is not None
    assert proposal.intent == "change_visual"
    assert proposal.state == "blocked"
    assert proposal.blocked_request_reason
    assert "scalar KPI" in proposal.blocked_request_reason or "threshold" in proposal.blocked_request_reason


def test_report_follow_up_can_return_bounded_dataset_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)

    monkeypatch.setattr(
        report_follow_up_service,
        "_bounded_dataset_packet",
        lambda **_: report_follow_up_service.FollowUpAnswerPacket(
            question="How many incidents are in each queue right now?",
            outcome="answered_from_dataset",
            source_classification="dataset_query",
            intent_lane="analyze",
            scope="current_cleaned_dataset",
            persistence="answer_only",
            truth_source="bounded_dataset_query",
            why_this_path="The ask can be answered from the cleaned dataset without mutating the report.",
            material_change_level="none",
            report_change_consequence="no_report_change",
            report_mode="operational",
            operator_question="Monitor SLA risk and incident backlog for leadership this week.",
            story_title="Incident count by queue",
            answer_scope="Answer from a bounded queue-level dataset query only.",
            summary_points=["Queue volume differs materially across the active queues."],
            key_facts=["Queue A carries the highest incident count."],
            caveats=["This follow-up does not change the saved report."],
            evidence=[],
        ),
    )

    dataset_answer = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "How many incidents are in each queue right now?"},
    )
    dataset_answer.raise_for_status()
    dataset_payload = dataset_answer.json()
    assert dataset_payload["latest_turn"]["outcome"] == "answered_from_dataset"
    assert dataset_payload["latest_turn"]["intent_lane"] == "analyze"
    assert dataset_payload["latest_turn"]["used_dataset_query"] is True
    assert any(item["action"] == "new_section" for item in dataset_payload["latest_turn"]["suggested_actions"])
    assert any(item["action"] == "report_revision" for item in dataset_payload["latest_turn"]["suggested_actions"])


def test_report_follow_up_compare_by_question_stays_in_analyze_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)

    monkeypatch.setattr(
        report_follow_up_service,
        "_bounded_dataset_packet",
        lambda **_: report_follow_up_service.FollowUpAnswerPacket(
            question="How does backlog compare by queue right now?",
            outcome="answered_from_dataset",
            source_classification="dataset_query",
            intent_lane="analyze",
            scope="current_cleaned_dataset",
            persistence="answer_only",
            truth_source="bounded_dataset_query",
            why_this_path="The ask compares the current cleaned dataset by queue without mutating the report.",
            material_change_level="none",
            report_change_consequence="no_report_change",
            report_mode="operational",
            operator_question="Monitor SLA risk and incident backlog for leadership this week.",
            story_title="Queue comparison",
            answer_scope="Answer from a bounded queue comparison only.",
            summary_points=["Queue backlog differs materially across the active queues."],
            key_facts=["Queue B remains the highest-pressure queue."],
            caveats=["This follow-up does not change the saved report."],
            evidence=[],
        ),
    )

    response = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "How does backlog compare by queue right now?"},
    )
    response.raise_for_status()
    payload = response.json()

    assert payload["latest_turn"]["outcome"] == "answered_from_dataset"
    assert payload["latest_turn"]["intent_lane"] == "analyze"
    assert payload["latest_turn"]["report_change_consequence"] == "no_report_change"


def test_report_follow_up_chart_explanation_stays_in_explain_lane() -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)

    response = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "What does this chart show?"},
    )
    response.raise_for_status()
    payload = response.json()

    assert payload["latest_turn"]["outcome"] == "answered_from_report"
    assert payload["latest_turn"]["intent_lane"] == "explain"
    assert payload["latest_turn"]["report_change_consequence"] == "no_report_change"


def test_report_follow_up_surfaces_provider_fallback_note(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)

    class _BrokenProvider:
        provider_name = "openai"
        model_name = "gpt-5.4"

        def answer(self, packet: report_follow_up_service.FollowUpAnswerPacket) -> report_follow_up_service.FollowUpAnswerResult:
            raise RuntimeError("upstream failure")

    monkeypatch.setattr(report_follow_up_service, "create_report_follow_up_provider", lambda: _BrokenProvider())

    response = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "What does this chart show?"},
    )
    response.raise_for_status()
    payload = response.json()

    assert payload["latest_turn"]["provider"] == "deterministic"
    assert "fell back to the deterministic answer path" in (payload["latest_turn"]["provider_note"] or "").lower()


def test_visual_registry_preserves_curated_and_advanced_visual_pools() -> None:
    selection = report_visual_registry.resolve_visual_selection(
        preferred_kind="horizontal_bar",
        proposed_candidates=None,
        question="Compare day shift versus night shift average wait time by department.",
        metric_kind="derived",
        primary_measure="avg_time_to_provider",
        comparison_measure="avg_time_to_triage",
        grouping_dimension="department",
        time_field=None,
        breakout_dimension=None,
        top_n=8,
    )

    assert selection.selected_kind in {"grouped_bar_chart", "horizontal_bar", "dumbbell_chart"}
    assert selection.curated_candidates
    assert selection.advanced_candidates
    assert any(candidate.kind == "butterfly_chart" for candidate in [*selection.curated_candidates, *selection.advanced_candidates])
    assert all(candidate.tier == "curated" for candidate in selection.curated_candidates)
    assert all(candidate.tier == "advanced" for candidate in selection.advanced_candidates)


def test_visual_registry_replaces_percent_stack_for_ranked_wait_hotspots() -> None:
    selection = report_visual_registry.resolve_visual_selection(
        preferred_kind="percent_stacked_bar",
        proposed_candidates=None,
        question="Which facilities and shifts are driving the longest time-to-provider delays?",
        metric_kind="derived",
        primary_measure=None,
        comparison_measure=None,
        grouping_dimension="facility",
        time_field="provider_seen_datetime",
        breakout_dimension="shift_bucket",
        top_n=8,
    )

    assert selection.selected_kind == "grouped_bar_chart"
    assert selection.status == "fallback"
    assert selection.curated_candidates
    assert selection.curated_candidates[0].kind == "grouped_bar_chart"


def test_visual_registry_blocks_butterfly_without_paired_comparison() -> None:
    valid, resolved_kind, notes = report_visual_registry.validate_visual_kind(
        "butterfly_chart",
        question="Show average time to provider by department.",
        metric_kind="derived",
        primary_measure="avg_time_to_provider",
        comparison_measure=None,
        grouping_dimension="department",
        time_field=None,
        breakout_dimension=None,
    )

    assert valid is False
    assert resolved_kind == "butterfly_chart"
    assert any("two comparable series" in note for note in notes)


def test_report_follow_up_thread_persists_and_clears_on_report_shape_changes() -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)

    follow_up = client.post(
        f"/api/sessions/{session_id}/report-follow-up",
        json={"question": "What is the main takeaway from this report?"},
    )
    follow_up.raise_for_status()
    assert len(follow_up.json()["thread"]) == 1

    follow_up_get = client.get(f"/api/sessions/{session_id}/report-follow-up")
    follow_up_get.raise_for_status()
    assert len(follow_up_get.json()["thread"]) == 1

    wording_refine = client.post(
        f"/api/sessions/{session_id}/refine",
        json={"instruction": "Tighten the executive summary wording.", "scope": "summary"},
    )
    wording_refine.raise_for_status()
    assert len(wording_refine.json()["report_follow_up_thread"]) == 1

    adjust_response = client.post(
        f"/api/sessions/{session_id}/report-adjust",
        json={"story_title": "Queue backlog review"},
    )
    adjust_response.raise_for_status()
    assert adjust_response.json()["report_follow_up_thread"] == []


def test_launcher_runtime_from_env_reads_module_selection(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "recommended_quality_cost")
    monkeypatch.setenv("LAUNCHER_SELECTION_SOURCE", "launcher")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE2_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE2_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("LAUNCHER_MODULE2_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_MODULE2_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE3_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE3_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("LAUNCHER_MODULE3_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_MODULE3_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE4_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE4_MODEL", "gpt-5.4")
    monkeypatch.setenv("LAUNCHER_MODULE4_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_MODULE4_MODEL", "gpt-5.4")
    monkeypatch.setenv("LAUNCHER_MODULE4_FALLBACK_REASON", "OpenAI quota is unavailable for this project.")
    monkeypatch.setenv("LAUNCHER_MODULE4_RETRY_HINT", "Confirm the OpenAI billing state, then retry.")
    monkeypatch.setenv("LAUNCHER_MODULE4_FALLBACK_CONFIRMED", "true")
    monkeypatch.setenv("LAUNCHER_COST_NOTE", "Benchmark workbook estimate.")

    runtime = ai_runtime.launcher_runtime_from_env()

    assert runtime.launcher_selection == "recommended_quality_cost"
    assert runtime.selection_source == "launcher"
    assert runtime.desired_module_provider_map["module2"] == "openai"
    assert runtime.module_provider_map["module4"] == "openai"
    assert runtime.module_model_map["module4"] == "gpt-5.4"
    assert runtime.module_fallback_reason_map["module4"] == "OpenAI quota is unavailable for this project."
    assert runtime.module_retry_hint_map["module4"] == "Confirm the OpenAI billing state, then retry."
    assert runtime.module_fallback_confirmed_map["module4"] is True
    assert runtime.cost_notes == ["Benchmark workbook estimate."]


def test_overlay_launcher_runtime_preserves_usage_and_refreshes_launch_metadata() -> None:
    persisted = AiRuntimeMetadata(
        launcher_selection="local_fast_fallback",
        selection_source="persisted",
        desired_module_provider_map={"module4": "ollama"},
        module_provider_map={"module4": "ollama"},
        module_model_map={"module4": "phi4:14b"},
        actual_usage_by_module=[
            ModuleAiUsageSummary(
                module_key="module4",
                provider="ollama",
                model="phi4:14b",
                request_count=2,
                usage_available=False,
            )
        ],
    )
    launch = AiRuntimeMetadata(
        launcher_selection="recommended_quality_cost",
        selection_source="launcher",
        desired_module_provider_map={"module4": "openai"},
        desired_module_model_map={"module4": "gpt-5.4"},
        module_provider_map={"module4": "openai"},
        module_model_map={"module4": "gpt-5.4"},
        module_fallback_reason_map={"module4": "Launcher stayed on OpenAI for this run."},
        module_fallback_confirmed_map={"module4": True},
        module_retry_hint_map={"module4": "Retry with the approved backup only if OpenAI blocks later."},
        cost_notes=["Benchmark workbook estimate."],
    )

    merged = ai_runtime.overlay_launcher_runtime(persisted, launch)

    assert merged.launcher_selection == "recommended_quality_cost"
    assert merged.selection_source == "launcher"
    assert merged.desired_module_provider_map["module4"] == "openai"
    assert merged.module_provider_map["module4"] == "openai"
    assert merged.module_fallback_reason_map["module4"] == "Launcher stayed on OpenAI for this run."
    assert merged.module_fallback_confirmed_map["module4"] is True
    assert merged.actual_usage_by_module[0].request_count == 2
    assert merged.cost_notes == ["Benchmark workbook estimate."]


def test_local_best_quality_defaults_to_qwen_split_and_disables_silent_backend_fallback(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "local_best_quality")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE2_PROVIDER", "ollama")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE3_PROVIDER", "ollama")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE4_PROVIDER", "ollama")
    monkeypatch.delenv("MODULE3_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("MODULE4_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)

    assert ai_runtime.local_ollama_model_for_module("module2", "phi4:14b") == "qwen2.5:14b"
    assert ai_runtime.local_ollama_model_for_module("module3", "phi4:14b") == "qwen2.5:14b"
    assert ai_runtime.local_ollama_model_for_module("module4", "phi4:14b") == "qwen2.5:32b"
    assert report_contract_planner_service._module3_allow_ollama_fallback() is False
    assert report_writer._module4_allow_ollama_fallback() is False


def test_module3_ollama_contract_prompt_is_compact_and_contains_example_response() -> None:
    request = _report_contract_test_request()

    openai_system_prompt, openai_user_prompt = report_contract_planner_service._build_prompt(request)
    ollama_system_prompt, ollama_user_prompt = report_contract_planner_service._build_ollama_contract_prompt(request)
    ollama_payload = json.loads(ollama_user_prompt)

    assert report_contract_planner_service.MODULE3_OLLAMA_CONTRACT_PROMPT_VERSION in ollama_system_prompt
    assert len(ollama_user_prompt) < len(openai_user_prompt)
    assert ollama_payload["prompt_kit_version"] == report_contract_planner_service.MODULE3_OLLAMA_CONTRACT_PROMPT_VERSION
    assert "example_response" in ollama_payload
    assert "blocks" not in ollama_payload["example_response"]
    assert "focus_guidance" in ollama_payload
    assert len(ollama_payload["allowed_fields"]["measures"]) <= 8
    assert len(ollama_payload["semantic_hints"]["governed_kpis"]) <= 6


def test_module3_ollama_suggestion_prompt_is_compact_and_contains_example_response() -> None:
    request = _report_contract_test_request()

    openai_system_prompt, openai_user_prompt = report_contract_planner_service._build_suggestion_prompt(
        request,
        desired_count=4,
    )
    openai_payload = json.loads(openai_user_prompt)
    ollama_system_prompt, ollama_user_prompt = report_contract_planner_service._build_ollama_suggestion_prompt(
        request,
        desired_count=4,
    )
    ollama_payload = json.loads(ollama_user_prompt)

    assert report_contract_planner_service.MODULE3_OLLAMA_SUGGESTION_PROMPT_VERSION in ollama_system_prompt
    assert ollama_payload["prompt_kit_version"] == report_contract_planner_service.MODULE3_OLLAMA_SUGGESTION_PROMPT_VERSION
    assert "example_response" in ollama_payload
    assert len(ollama_payload["allowed_fields"]["safe_fields"]) <= 12
    assert len(ollama_payload["semantic_hints"]["nlq_examples"]) <= 4
    assert len(ollama_payload["semantic_hints"]["ambiguity_rules"]) <= 6
    assert len(ollama_payload["derived_metrics"]) <= len(openai_payload["derived_metric_catalog"])
    assert "focus_guidance" in ollama_payload
    assert "field_synonyms" not in ollama_payload
    assert "field_synonyms" in openai_payload


def test_ollama_module3_payloads_use_compact_prompt_kits_and_qwen_tuned_options(monkeypatch) -> None:
    request = _report_contract_test_request().model_copy(
        update={"prompt": "Which payer-plan combinations are driving the largest balance and denial burden?"}
    )
    payloads: list[dict[str, object]] = []
    draft_payload = report_contract_planner_service.FixtureReportContractPlanner().draft_report_contract(request)
    suggestion_payload = report_contract_planner_service.fallback_report_suggestion_batch(request, desired_count=4)
    responses = [
        _StubHttpxResponse(200, {"message": {"content": draft_payload.model_dump_json()}}),
        _StubHttpxResponse(200, {"message": {"content": suggestion_payload.model_dump_json()}}),
    ]

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def get(self, url, *args, **kwargs):
            return _StubHttpxResponse(200, {"models": [{"name": "qwen2.5:14b"}]})

        def post(self, url, headers=None, json=None):
            payloads.append(json)
            return responses.pop(0)

    monkeypatch.setattr(report_contract_planner_service.httpx, "Client", _StubClient)
    monkeypatch.setenv("WORKFLOW_ACCEPTANCE_MODE", "live")
    monkeypatch.setenv("MODULE3_OLLAMA_MODEL", "qwen2.5:14b")
    monkeypatch.setenv("MODULE3_OLLAMA_SEED", "20260405")

    planner = report_contract_planner_service.OllamaReportContractPlanner(
        base_url="http://127.0.0.1:11434",
        model_name="qwen2.5:14b",
    )

    planner.draft_report_contract(request)
    planner.generate_report_suggestions(request, desired_count=4)

    assert len(payloads) == 2
    assert payloads[0]["keep_alive"] == "15m"
    assert payloads[1]["keep_alive"] == "15m"
    assert report_contract_planner_service.MODULE3_OLLAMA_CONTRACT_PROMPT_VERSION in payloads[0]["messages"][0]["content"]
    assert report_contract_planner_service.MODULE3_OLLAMA_SUGGESTION_PROMPT_VERSION in payloads[1]["messages"][0]["content"]
    assert payloads[0]["options"]["temperature"] == 0
    assert payloads[1]["options"]["temperature"] == 0
    assert payloads[0]["options"]["num_predict"] == 650
    assert payloads[1]["options"]["num_predict"] == 420
    assert payloads[0]["options"]["num_ctx"] == 4096
    assert payloads[1]["options"]["num_ctx"] == 4096
    assert payloads[0]["options"]["top_k"] == 40
    assert payloads[0]["options"]["top_p"] == 0.85
    assert payloads[0]["options"]["repeat_penalty"] == 1.05
    assert payloads[0]["options"]["seed"] == 20260405
    assert payloads[1]["options"]["seed"] == 20260405
    assert payloads[1]["format"]["properties"]["suggestions"]["maxItems"] == 3
    assert json.loads(payloads[1]["messages"][1]["content"])["desired_count"] == 3


def test_ollama_module3_suggestion_parse_failure_uses_deterministic_rescue(monkeypatch) -> None:
    request = _report_contract_test_request().model_copy(
        update={"prompt": "Which payer-plan combinations are driving the largest balance and denial burden?"}
    )
    responses = [
        _StubHttpxResponse(200, {"message": {"content": '{"status":"ready","suggestions":[{"question":"Cut off"}'}}),
        _StubHttpxResponse(200, {"message": {"content": '{"status":"ready","suggestions":[{"question":"Still cut off"}'}}),
    ]

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def get(self, url, *args, **kwargs):
            return _StubHttpxResponse(200, {"models": [{"name": "qwen2.5:14b"}]})

        def post(self, url, headers=None, json=None):
            return responses.pop(0)

    monkeypatch.setattr(report_contract_planner_service.httpx, "Client", _StubClient)
    monkeypatch.setenv("MODULE3_OLLAMA_MODEL", "qwen2.5:14b")
    planner = report_contract_planner_service.OllamaReportContractPlanner(
        base_url="http://127.0.0.1:11434",
        model_name="qwen2.5:14b",
    )

    batch = planner.generate_report_suggestions(request, desired_count=4)

    assert batch.status == "ready"
    assert len(batch.suggestions) == 3
    assert any("deterministic suggestion set" in note.lower() for note in batch.notes)


def test_report_contract_planner_disables_ollama_failover_when_not_confirmed(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    planner = report_contract_planner_service.OpenAIReportContractPlanner(
        model_name="gpt-5.4-mini",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
        allow_ollama_failover=False,
    )
    request = _report_contract_test_request()

    def _unexpected_probe(**_: object) -> object:
        raise AssertionError("Ollama probe should not run when fallback is disabled.")

    monkeypatch.setattr(provider_runtime, "probe_ollama_model", _unexpected_probe)

    with pytest.raises(report_contract_planner_service.ReportContractPlannerRuntimeError) as exc_info:
        planner._attempt_ollama_failover(
            request,
            retry_attempts=3,
            openai_issue="insufficient_quota",
            openai_retry_hint="Retry when OpenAI is responsive.",
        )

    assert "disabled for this launch" in str(exc_info.value)
    assert "not confirmed" in (exc_info.value.fallback_reason or "").lower()


def test_report_writer_disables_ollama_failover_when_not_confirmed(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    writer = report_writer.OpenAIReportWriter(
        model_name="gpt-5.4",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
        allow_ollama_failover=False,
    )

    def _unexpected_probe(**_: object) -> object:
        raise AssertionError("Ollama probe should not run when fallback is disabled.")

    monkeypatch.setattr(provider_runtime, "probe_ollama_model", _unexpected_probe)

    with pytest.raises(report_writer.ReportWriterProviderRuntimeError) as exc_info:
        writer._attempt_ollama_failover(
            _report_writer_test_request(),
            retry_attempts=3,
            openai_issue="insufficient_quota",
            openai_retry_hint="Retry when OpenAI is responsive.",
        )

    assert "disabled for this launch" in str(exc_info.value)
    assert "not confirmed" in (exc_info.value.fallback_reason or "").lower()


def test_methodology_includes_ai_runtime_usage_summary() -> None:
    runtime = AiRuntimeMetadata(
        launcher_selection="recommended_quality_cost",
        selection_source="launcher",
        module_provider_map={"module2": "openai", "module4": "openai"},
        module_model_map={"module2": "gpt-5.4-mini", "module4": "gpt-5.4"},
        actual_usage_by_module=[
            ModuleAiUsageSummary(
                module_key="module2",
                provider="openai",
                model="gpt-5.4-mini",
                request_count=1,
                input_tokens=1200,
                output_tokens=300,
                total_tokens=1500,
                estimated_cost_usd=0.00225,
                usage_available=True,
            ),
            ModuleAiUsageSummary(
                module_key="module4",
                provider="openai",
                model="gpt-5.4",
                request_count=1,
                input_tokens=2000,
                output_tokens=700,
                total_tokens=2700,
                estimated_cost_usd=0.0155,
                usage_available=True,
            ),
        ],
        actual_estimated_cost=0.01775,
        cost_notes=["Module 4 stayed on the stronger OpenAI model."],
    )

    summary = methodology.build_methodology_summary(
        session_id="ops-session",
        raw_dataset_path="raw.xlsx",
        cleaned_dataset=None,
        profile=None,
        transformation_log=[],
        repair_plan=None,
        repair_execution_receipt=None,
        working_layer_summary=None,
        residual_risk_summary=None,
        modeling_readiness=None,
        semantic_pack=None,
        semantic_model=None,
        ai_runtime_metadata=runtime,
    )

    assert summary.launcher_selection == "recommended_quality_cost"
    assert summary.module_provider_map["module4"] == "openai"
    assert summary.actual_usage_by_module[1].estimated_cost_usd == 0.0155
    assert summary.actual_estimated_cost == 0.01775
    assert any("Estimated OpenAI spend so far" in item for item in summary.cost_notes)


def test_report_compute_handles_sparse_records_with_caveats() -> None:
    dataframe = pl.DataFrame(
        {
            "status": ["Open", "Closed", "Open"],
            "region": ["West", "West", "East"],
            "amount": ["100", "bad", None],
        }
    )
    profile = profiling.build_profile(
        "synthetic-session",
        profiling.LoadedDataset(
            name="synthetic",
            path=dataset_path("broken_schema"),
            dataframe=dataframe,
            file_type="csv",
        ),
    )
    semantic_model = semantic.build_semantic_model(profile, dataframe)
    brief = intent.build_intent_brief(
        "synthetic-session",
        "Compare the current regions and explain the safest usable metric.",
        semantic_model,
    )
    plan = report_planning.build_report_plan(
        session_id="synthetic-session",
        profile=profile,
        semantic_model=semantic_model,
        intent_brief=brief,
        methodology_summary=None,
    )

    assert plan.sections
    assert plan.assumptions


def test_report_contract_record_count_supports_trend_reports() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Show incident volume trends for leadership review.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="How is incident volume trending over time?",
        audience="executive",
        analysis_type="trend",
        recommended_archetype="Trend Analysis",
        primary_measure="record_count",
        primary_dimension="queue",
        primary_time_field="opened_at",
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)

    assert plan.archetype == "Trend Analysis"
    assert plan.primary_measure == "record_count"
    assert computed.metrics[0].name == "Record Count"
    assert computed.visuals[0].y_keys[0] == "Record Count"
    assert computed.visuals[0].rows


def test_report_compute_supports_derived_wait_time_metrics() -> None:
    dataframe = pl.DataFrame(
        {
            "arrival_datetime": [
                "2026-01-01T08:00:00",
                "2026-01-01T09:00:00",
                "2026-01-02T08:15:00",
                "2026-01-02T10:00:00",
            ],
            "provider_seen_datetime": [
                "2026-01-01T08:10:00",
                "2026-01-01T09:20:00",
                "2026-01-02T08:35:00",
                None,
            ],
            "sex": ["F", "M", "F", "M"],
            "department": ["ED", "ED", "ED", "ED"],
        }
    )
    profile = profiling.build_profile(
        "ed-session",
        profiling.LoadedDataset(
            name="ed_wait",
            path=dataset_path("broken_schema"),
            dataframe=dataframe,
            file_type="csv",
        ),
    )
    profile = profile.model_copy(
        update={
            "extract_family": "encounter_clinical_summary",
            "row_meaning": "one row per encounter",
            "grain_guess": "row-per-encounter",
            "domain_hypothesis_labels": ["healthcare"],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "avg_time_to_provider")
    contract = ReportContract(
        session_id="ed-session",
        status="confirmed",
        raw_prompt="How long are patients waiting in the ED?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="How long are patients waiting in the ED?",
        decision_summary="Use arrival-to-provider timing to show how long patients wait before being seen, with supporting trend and segment context.",
        audience="operator",
        analysis_type="summary",
        recommended_archetype="KPI Performance Report",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="sex",
        primary_time_field="arrival_datetime",
        analysis_blocks=[
            StoryboardBlock(
                block_id="wait-time",
                title="Average Time to Provider",
                question_answered="How long are patients waiting in the ED?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                comparison_measure="record_count",
                grouping_dimension="sex",
                time_field="arrival_datetime",
                recommended_visual="line_chart",
                selection_reason="Derived wait-time KPI from the semantic model.",
                status="confirmed",
            )
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="ed-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, dataframe)

    assert plan.primary_metric_kind == "derived"
    assert plan.primary_metric_id == "avg_time_to_provider"
    assert computed.metrics[0].metric_id == "avg_time_to_provider"
    assert computed.metrics[0].unit == "minutes"
    assert computed.metrics[0].value == 16.6667
    assert computed.metrics[0].excluded_row_count == 1
    assert computed.visuals[0].rows
    assert any("arrival_datetime" in note and "provider_seen_datetime" in note for note in computed.formula_notes)
    assert computed.narrative_summary == []
    assert all(section.narrative == [] for section in computed.sections)


def test_report_compute_supports_finance_budget_variance_metric() -> None:
    loaded = profiling.load_dataset(dataset_path("finance_variance"))
    profile = profiling.build_profile("finance-generated-session", loaded).model_copy(
        update={
            "resolved_domain": "finance",
            "resolved_entity": "finance_variance",
            "domain_resolution_summary": "Auto lens resolved this workbook to finance variance.",
            "domain_resolution_confidence": "high",
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "budget_variance")
    contract = ReportContract(
        session_id="finance-generated-session",
        status="confirmed",
        raw_prompt="Which cost centers have the largest budget variance and forecast risk?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Which cost centers have the largest budget variance and forecast risk?",
        decision_summary="Use budget variance to show which cost centers are driving the largest over- or under-budget movement.",
        story_title="Budget variance by cost center",
        audience="executive",
        analysis_type="comparison",
        report_mode="executive",
        recommended_archetype="Comparison Report",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="cost_center",
        primary_time_field="month",
        analysis_blocks=[
            StoryboardBlock(
                block_id="budget-variance",
                title="Budget Variance by Cost Center",
                question_answered="Which cost centers have the largest budget variance?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="cost_center",
                time_field="month",
                recommended_visual="horizontal_bar",
                selection_reason="Variance should be compared across cost centers with a ranked horizontal bar.",
                status="confirmed",
            )
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="finance-generated-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)

    assert plan.primary_metric_kind == "derived"
    assert plan.primary_metric_id == "budget_variance"
    assert computed.metrics[0].metric_id == "budget_variance"
    assert computed.metrics[0].unit == "USD"
    assert computed.metrics[0].value == 2550.0
    assert computed.metrics[0].excluded_row_count == 0
    finance_visual = next(visual for visual in computed.visuals if visual.section_id == "budget-variance")
    assert finance_visual.kind == "horizontal_bar"
    assert finance_visual.rows
    assert finance_visual.rows[0]["label"] == "Ops-101"
    assert any("actual_amount" in note and "budget_amount" in note for note in computed.formula_notes)


def test_report_plan_prioritizes_ranked_finance_breakdown_over_aggregate_hero() -> None:
    loaded = profiling.load_dataset(dataset_path("finance_variance"))
    profile = profiling.build_profile("finance-priority-session", loaded).model_copy(
        update={
            "resolved_domain": "finance",
            "resolved_entity": "finance_variance",
            "domain_resolution_summary": "Auto lens resolved this workbook to finance variance.",
            "domain_resolution_confidence": "high",
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "budget_variance")
    contract = ReportContract(
        session_id="finance-priority-session",
        status="confirmed",
        raw_prompt="Which cost centers have the largest budget variance and forecast risk?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Which cost centers have the largest budget variance and forecast risk?",
        decision_summary="Use budget variance to show which cost centers are driving the largest over- or under-budget movement.",
        story_title="Budget variance by cost center",
        audience="executive",
        analysis_type="comparison",
        report_mode="executive",
        recommended_archetype="Comparison Report",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="cost_center",
        primary_time_field="month",
        analysis_blocks=[
            StoryboardBlock(
                block_id="budget-variance-by-center",
                title="Budget Variance by Cost Center",
                question_answered="Which cost centers have the largest budget variance?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="cost_center",
                recommended_visual="horizontal_bar",
                selection_reason="A ranked comparison should lead when the question asks which cost centers are highest.",
                top_n=10,
                status="confirmed",
            ),
            StoryboardBlock(
                block_id="budget-variance-overview",
                title="Total Budget and Forecast Variance Overview",
                question_answered="What is the overall level of budget and forecast variance across all cost centers?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="cost_center",
                time_field="month",
                recommended_visual="multi_kpi_panel",
                selection_reason="Use a KPI overview as supporting context after the ranked answer.",
                status="confirmed",
            ),
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="finance-priority-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )

    report_sections = [section for section in plan.sections if section.surface == "report"]
    assert report_sections
    assert report_sections[0].section_id == "budget-variance-by-center"
    assert report_sections[0].section_type in {"primary_analysis", "ranked_comparison"}
    assert all(section.section_id != "budget-variance-overview" for section in report_sections[:1])


def test_report_plan_classifies_ranked_finance_breakdown_with_time_field_as_ranked_comparison() -> None:
    loaded = profiling.load_dataset(dataset_path("finance_variance"))
    profile = profiling.build_profile("finance-ranked-time-session", loaded).model_copy(
        update={
            "resolved_domain": "finance",
            "resolved_entity": "finance_variance",
            "domain_resolution_summary": "Auto lens resolved this workbook to finance variance.",
            "domain_resolution_confidence": "high",
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "budget_variance")
    contract = ReportContract(
        session_id="finance-ranked-time-session",
        status="confirmed",
        raw_prompt="Which cost centers have the largest budget variance and forecast risk?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Which cost centers have the largest budget variance and forecast risk?",
        decision_summary="Use budget variance to show which cost centers are driving the largest over- or under-budget movement.",
        story_title="Budget variance by cost center",
        audience="executive",
        analysis_type="comparison",
        report_mode="executive",
        recommended_archetype="Comparison Report",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="cost_center",
        primary_time_field="month",
        analysis_blocks=[
            StoryboardBlock(
                block_id="budget-variance-by-center",
                title="Budget Variance by Cost Center",
                question_answered="Which cost centers have the largest budget variance?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="cost_center",
                time_field="month",
                recommended_visual="horizontal_bar",
                selection_reason="A ranked comparison should lead when the question asks which cost centers are highest.",
                top_n=10,
                status="confirmed",
            ),
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="finance-ranked-time-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )

    report_sections = [section for section in plan.sections if section.surface == "report"]
    assert report_sections
    assert report_sections[0].section_type == "ranked_comparison"


def test_report_plan_prefers_horizontal_bar_when_ranked_finance_block_falls_back_from_table() -> None:
    loaded = profiling.load_dataset(dataset_path("finance_variance"))
    profile = profiling.build_profile("finance-table-fallback-session", loaded).model_copy(
        update={
            "resolved_domain": "finance",
            "resolved_entity": "finance_variance",
            "domain_resolution_summary": "Auto lens resolved this workbook to finance variance.",
            "domain_resolution_confidence": "high",
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "budget_variance")
    contract = ReportContract(
        session_id="finance-table-fallback-session",
        status="confirmed",
        raw_prompt="Which cost centers have the largest budget variance and forecast risk?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Which cost centers have the largest budget variance and forecast risk?",
        decision_summary="Rank cost centers by budget variance and keep forecast risk as supporting context.",
        story_title="Cost Centers by Budget Variance",
        audience="executive",
        analysis_type="comparison",
        report_mode="executive",
        recommended_archetype="Comparison Report",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="cost_center",
        primary_time_field="month",
        analysis_blocks=[
            StoryboardBlock(
                block_id="budget-variance-by-center",
                title="Cost Centers by Budget Variance",
                question_answered="Which cost centers have the largest budget variance and forecast risk?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="cost_center",
                comparison_measure="budget_amount",
                time_field="month",
                recommended_visual="ranked_table",
                selection_reason="A ranked table preserves auditability while the report surface can render the best chartable option.",
                top_n=10,
                status="confirmed",
            ),
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="finance-table-fallback-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )

    report_sections = [section for section in plan.sections if section.surface == "report"]
    assert report_sections
    assert report_sections[0].selected_visual == "horizontal_bar"
    assert report_sections[0].visuals
    assert report_sections[0].visuals[0].kind == "horizontal_bar"


def test_incident_operations_compound_prompt_uses_supported_derived_kpis() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("incident-derived-session", loaded).model_copy(
        update={
            "resolved_domain": "operations",
            "resolved_entity": "incident_operations",
            "domain_resolution_summary": "Auto lens resolved this dataset to incident operations because queue, status, SLA, and resolution-hour fields are present.",
            "domain_resolution_confidence": "high",
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    derived_ids = {metric.metric_id for metric in semantic_model.derived_metrics}

    assert "sla_breach_rate" in derived_ids
    assert "open_incident_count" in derived_ids

    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="incident-derived-session",
        dataset_name="messy_operations.csv",
        preferred_domain="operations",
        resolved_domain="operations",
        resolved_entity="incident_operations",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family=profile.extract_family,
        row_meaning=profile.row_meaning,
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per incident ticket in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=[],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Operational Monitoring View", "Diagnostic / Outlier Report", "Trend Analysis"],
        prompt="How is open incident count trending this week, where is SLA breach risk highest, and which queue needs the most attention?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)

    assert draft.primary_metric_kind == "derived"
    assert draft.primary_metric_id in {"open_incident_count", "sla_breach_rate"}
    assert any(block.metric_id == "open_incident_count" for block in draft.blocks)
    assert any(block.metric_id == "sla_breach_rate" for block in draft.blocks)
    assert "Which measure should be the main headline metric?" not in draft.follow_up_questions
    assert not any("not count-oriented" in question.lower() for question in draft.follow_up_questions)


def test_report_plan_replaces_ranked_boarding_bar_chart_with_horizontal_bar() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-boarding-ranked-bar-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, boarding, facility, and shift fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing, facility, shift, and boarding fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="showcase-boarding-ranked-bar-session",
        status="confirmed",
        raw_prompt="Which facility experiences the longest boarding delays?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Which facility experiences the longest boarding delays?",
        decision_summary="Rank facilities by boarding delay to target the biggest throughput bottlenecks first.",
        story_title="Boarding Delays by Facility",
        audience="operator",
        analysis_type="comparison",
        report_mode="operational",
        recommended_archetype="Operational Monitoring View",
        primary_measure="boarding_minutes",
        primary_dimension="facility",
        analysis_blocks=[
            StoryboardBlock(
                block_id="boarding-facility-rank",
                title="Boarding Delays by Facility",
                question_answered="Which facility experiences the longest boarding delays?",
                primary_measure="boarding_minutes",
                preferred_aggregation="average",
                grouping_dimension="facility",
                recommended_visual="bar_chart",
                selection_reason="Preferred visual from the prior storyboard selection.",
                top_n=5,
                status="confirmed",
            )
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="showcase-boarding-ranked-bar-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )

    report_sections = [section for section in plan.sections if section.surface == "report"]
    assert report_sections
    assert report_sections[0].selected_visual == "horizontal_bar"
    assert report_sections[0].visuals
    assert report_sections[0].visuals[0].kind == "horizontal_bar"
    assert report_sections[0].why_this_section_exists
    assert "Preferred visual from the prior storyboard selection" not in report_sections[0].why_this_section_exists


def test_report_contract_planner_cleans_question_style_storyboard_title() -> None:
    assert report_contract_planner_service._clean_storyboard_title("denial burden?") == "Denial burden"


def test_report_plan_splits_age_into_its_own_distribution_section() -> None:
    dataframe = pl.DataFrame(
        {
            "insurance_type": ["Commercial", "Commercial", "Medicare", "Medicaid"],
            "total_charges": [1200.0, 1800.0, 2400.0, 1100.0],
            "age": [28, 34, 67, 45],
            "arrival_datetime": [
                "2026-01-01T08:00:00",
                "2026-01-02T09:00:00",
                "2026-01-03T10:00:00",
                "2026-01-04T11:00:00",
            ],
        }
    )
    profile = profiling.build_profile(
        "charges-session",
        profiling.LoadedDataset(
            name="charges",
            path=dataset_path("broken_schema"),
            dataframe=dataframe,
            file_type="csv",
        ),
    )
    semantic_model = semantic.build_semantic_model(profile, dataframe)
    contract = ReportContract(
        session_id="charges-session",
        status="confirmed",
        raw_prompt="Average charges by insurance type. Explain the age breakdown of each insurance type.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Average charges by insurance type and explain the age breakdown of each insurance type.",
        decision_summary="Show average charges by insurance type, then treat age as a separate explanatory breakdown rather than a summed KPI.",
        audience="executive",
        analysis_type="comparison",
        recommended_archetype="Comparison Report",
        primary_measure="total_charges",
        comparison_measure="age",
        primary_dimension="insurance_type",
        primary_time_field="arrival_datetime",
        analysis_blocks=[
            StoryboardBlock(
                block_id="charges",
                title="Average Charges by Insurance Type",
                question_answered="What are the average charges by insurance type and how does age differ across those segments?",
                primary_measure="total_charges",
                comparison_measure="age",
                grouping_dimension="insurance_type",
                time_field="arrival_datetime",
                recommended_visual="horizontal_bar",
                selection_reason="Compare average charges by insurance type and keep age as a secondary explanatory angle.",
                status="confirmed",
            )
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="charges-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )

    assert len(plan.sections) >= 2
    assert any(section.section_type == "distribution_breakdown" for section in plan.sections)
    assert any(section.title.lower().startswith("age breakdown") for section in plan.sections)
    assert all(metric.formula != "sum(age)" for section in plan.sections for metric in section.metrics)


def test_report_plan_exposes_chartable_alternates_for_nested_breakdowns() -> None:
    dataframe = pl.DataFrame(
        {
            "chief_complaint": ["Chest Pain", "Chest Pain", "Headache", "Headache", "Fever", "Fever"],
            "discharge_disposition": ["Discharged Home", "Admitted", "Discharged Home", "Observation", "Discharged Home", "Admitted"],
            "arrival_datetime": [
                "2026-01-01T08:00:00",
                "2026-01-01T09:00:00",
                "2026-01-02T10:00:00",
                "2026-01-02T11:00:00",
                "2026-01-03T12:00:00",
                "2026-01-03T13:00:00",
            ],
        }
    )
    profile = profiling.build_profile(
        "complaint-session",
        profiling.LoadedDataset(
            name="complaints",
            path=dataset_path("broken_schema"),
            dataframe=dataframe,
            file_type="csv",
        ),
    ).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter.",
            "domain_resolution_confidence": "high",
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, dataframe)
    contract = ReportContract(
        session_id="complaint-session",
        status="confirmed",
        raw_prompt="Which chief complaints drive the most encounters, and what dispositions follow each complaint?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Which chief complaints drive the most encounters, and what dispositions follow each complaint?",
        decision_summary="Show complaint volume with disposition mix.",
        story_title="Complaint volume and disposition mix",
        audience="operator",
        analysis_type="comparison",
        report_mode="operational",
        recommended_archetype="Comparison Report",
        primary_measure="record_count",
        primary_dimension="chief_complaint",
        analysis_blocks=[
            StoryboardBlock(
                block_id="complaint-disposition",
                title="Chief Complaint Volume and Disposition Mix",
                question_answered="Which chief complaints drive the most encounters, and what dispositions follow each complaint?",
                primary_measure="record_count",
                grouping_dimension="chief_complaint",
                breakout_dimension="discharge_disposition",
                recommended_visual="matrix_table",
                selection_reason="Combine complaint volume with downstream disposition mix.",
                status="confirmed",
            )
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="complaint-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )

    section = next(section for section in plan.sections if section.section_id == "complaint-disposition")
    assert section.selected_visual in {"percent_stacked_bar", "stacked_bar_chart", "grouped_bar_chart", "matrix_table"}
    assert section.selected_visual != "bar_chart"
    assert any(visual.supports_chart for visual in section.visuals)
    assert any(visual.kind == "matrix_table" for visual in section.visuals)
    assert any(visual.is_selected and visual.supports_chart for visual in section.visuals)


def test_report_quality_marks_patient_segment_mismatch_as_auto_fixable() -> None:
    dataframe = pl.DataFrame(
        {
            "arrival_datetime": ["2026-01-01T08:00:00", "2026-01-01T09:00:00", "2026-01-02T08:15:00", "2026-01-02T10:00:00"],
            "provider_seen_datetime": ["2026-01-01T08:10:00", "2026-01-01T09:20:00", "2026-01-02T08:35:00", "2026-01-02T10:35:00"],
            "facility": ["North", "North", "South", "South"],
            "department": ["ED", "ED", "ED", "ED"],
            "sex": ["F", "M", "F", "M"],
        }
    )
    profile = profiling.build_profile(
        "segment-session",
        profiling.LoadedDataset(
            name="segments",
            path=dataset_path("broken_schema"),
            dataframe=dataframe,
            file_type="csv",
        ),
    ).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter.",
            "domain_resolution_confidence": "high",
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "avg_time_to_provider")
    contract = ReportContract(
        session_id="segment-session",
        status="confirmed",
        raw_prompt="Which patient segments are experiencing the longest ED waits?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Which patient segments are experiencing the longest ED waits?",
        decision_summary="Use wait time to show which patient segments are waiting longest.",
        story_title="ED wait time by segment",
        audience="operator",
        analysis_type="diagnostic",
        report_mode="operational",
        recommended_archetype="Comparison Report",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="facility",
        analysis_blocks=[
            StoryboardBlock(
                block_id="facility-waits",
                title="Facility wait comparison",
                question_answered="Which facilities have the longest waits?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="facility",
                recommended_visual="horizontal_bar",
                selection_reason="Incorrectly answered a patient-segment question with facility segmentation.",
                status="confirmed",
            )
        ],
    )
    plan = report_planning.build_report_plan(
        session_id="segment-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, dataframe)
    quality = report_quality.build_report_quality_check(
        session_id="segment-session",
        semantic_model=semantic_model,
        report_plan=plan,
        computed_report_data=computed,
        report_contract=contract,
    )

    mismatch_check = next(item for item in quality.checks if item.check_id == "question_coverage_patient_segments")
    assert mismatch_check.auto_fixable is True
    assert mismatch_check.fix_scope == "plan"


def test_report_compute_dedupes_duplicate_hero_metrics_by_metric_key() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Give leadership the core operational picture for current incident pressure.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="What is the current incident pressure and where is it coming from?",
        decision_summary="Use one record count KPI and supporting sections, without repeating the same KPI in the hero row.",
        audience="executive",
        analysis_type="monitoring",
        recommended_archetype="Operational Monitoring View",
        primary_measure="record_count",
        primary_dimension="queue",
        primary_time_field="opened_at",
        analysis_blocks=[
            StoryboardBlock(
                block_id="backlog-volume",
                title="Backlog Volume",
                question_answered="How many incidents are open right now?",
                primary_measure="record_count",
                grouping_dimension="queue",
                recommended_visual="kpi_row",
                selection_reason="Use record count as the top-line backlog KPI.",
                status="confirmed",
            ),
            StoryboardBlock(
                block_id="queue-pressure",
                title="Queue Pressure",
                question_answered="Which queues are carrying the most incident pressure?",
                primary_measure="record_count",
                grouping_dimension="queue",
                recommended_visual="horizontal_bar",
                selection_reason="Use the same record-count measure, but as a supporting breakdown.",
                status="confirmed",
            ),
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)

    metric_keys = [metric.metric_key for metric in computed.metrics]

    assert metric_keys
    assert metric_keys.count("raw:record_count:count") == 1
    assert len(metric_keys) == len(set(metric_keys))


def test_report_quality_allows_derived_share_metric_operands() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "sla_breach_rate")
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Where is SLA breach risk highest by queue?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Where is SLA breach risk highest by queue?",
        decision_summary="Use SLA breach rate to rank queues by risk.",
        story_title="SLA breach risk by queue",
        audience="operator",
        analysis_type="comparison",
        report_mode="operational",
        recommended_archetype="Operational Monitoring View",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="queue",
        primary_time_field="opened_at",
        analysis_blocks=[
            StoryboardBlock(
                block_id="sla-risk",
                title="SLA Breach Risk by Queue",
                question_answered="Where is SLA breach risk highest?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="queue",
                time_field="opened_at",
                recommended_visual="horizontal_bar",
                selection_reason="Rank queues by derived SLA breach risk.",
                status="confirmed",
            )
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    quality = report_quality.build_report_quality_check(
        session_id="ops-session",
        semantic_model=semantic_model,
        report_plan=plan,
        computed_report_data=computed,
        report_contract=contract,
    )

    assert not any(item.check_id.endswith("-aggregation") for item in quality.checks)
    assert "actual_hours cannot be safely aggregated with share." not in quality.open_issues


def test_report_compute_relative_this_week_filters_against_latest_available_date() -> None:
    dataframe = pl.DataFrame(
        {
            "opened_at": ["2026-03-16", "2026-03-23", "2026-03-24", "2026-03-25"],
            "queue": ["legacy", "alpha", "beta", "gamma"],
        }
    )

    filtered = report_compute._apply_filters(
        dataframe,
        [ReportFilterSelection(field_name="opened_at", operator="in", values=["this_week"])],
    )

    assert filtered.height == 3
    assert filtered.get_column("queue").to_list() == ["alpha", "beta", "gamma"]


def test_report_compute_boolean_filters_match_yes_no_fields_from_numeric_truthy_values() -> None:
    dataframe = pl.DataFrame(
        {
            "bed_request_flag": ["Yes", "No", "Yes"],
            "facility": ["North", "South", "East"],
        }
    )

    filtered = report_compute._apply_filters(
        dataframe,
        [ReportFilterSelection(field_name="bed_request_flag", operator="equals", values=["1"])],
    )

    assert filtered.height == 2
    assert filtered.get_column("facility").to_list() == ["North", "East"]


def test_report_plan_rejects_non_count_question_with_row_count_primary_metric() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="How long are patients staying overall?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="How long are patients staying overall?",
        decision_summary="Answer overall stay duration.",
        story_title="Overall patient stay duration",
        audience="executive",
        analysis_type="summary",
        recommended_archetype="Executive Summary",
        primary_measure="record_count",
        analysis_blocks=[
            StoryboardBlock(
                block_id="stay-duration",
                title="Overall patient stay duration",
                question_answered="How long are patients staying overall?",
                primary_measure="record_count",
                recommended_visual="kpi_card",
                selection_reason="Incorrectly fell back to row count.",
                status="confirmed",
            )
        ],
    )

    with pytest.raises(ValueError, match="row count is not a valid primary KPI"):
        report_planning.build_report_plan(
            session_id="ops-session",
            profile=profile,
            semantic_model=semantic_model,
            report_contract=contract,
            methodology_summary=None,
        )


def test_rendered_report_uses_story_title_not_decision_summary_for_title() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Show incident volume trends for leadership review.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="How is incident volume trending?",
        decision_summary="This is a long conversational decision summary that should never become the visible report title.",
        story_title="Incident volume trend",
        audience="executive",
        analysis_type="trend",
        recommended_archetype="Trend Analysis",
        primary_measure="record_count",
        primary_dimension="queue",
        primary_time_field="opened_at",
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    brief = report_writer.build_report_brief(
        session_id="ops-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
    )
    rendered = report_rendering.build_rendered_report(
        session_id="ops-session",
        profile=profile,
        report_brief=brief,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
        report_plan=plan,
        computed_report_data=computed,
    )

    assert plan.story_title == "Incident volume trend"
    assert rendered.title_text == "Incident volume trend"


def test_report_mode_propagates_through_plan_compute_brief_and_render() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Show the operational view of resolution hours and SLA risk.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="How are resolution hours and SLA risk performing operationally?",
        decision_summary="Keep the report detailed enough for operators, with queue-level resolution-hour and SLA risk context.",
        audience="operator",
        analysis_type="monitoring",
        report_mode="operational",
        recommended_archetype="Operational Monitoring View",
        primary_measure="actual_hours",
        primary_dimension="queue",
        primary_time_field="opened_at",
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    brief = report_writer.build_report_brief(
        session_id="ops-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
    )
    rendered = report_rendering.build_rendered_report(
        session_id="ops-session",
        profile=profile,
        report_brief=brief,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
        report_plan=plan,
        computed_report_data=computed,
    )

    assert plan.report_mode == "operational"
    assert computed.report_mode == "operational"
    assert brief.report_mode == "operational"
    assert rendered.report_mode == "operational"


def test_report_writer_brief_diverges_by_mode_and_exposes_richer_section_fields() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)

    scenarios = {
        "executive": {
            "audience": "executive",
            "analysis_type": "summary",
            "recommended_archetype": "Executive Summary",
            "report_mode": "executive",
            "business_question": "How is incident volume trending for leadership review?",
            "decision_summary": "Summarize incident volume trends and the strongest operational signals.",
            "story_title": "Incident volume trend",
            "primary_measure": "record_count",
        },
        "operational": {
            "audience": "operator",
            "analysis_type": "monitoring",
            "recommended_archetype": "Operational Monitoring View",
            "report_mode": "operational",
            "business_question": "How are resolution hours and SLA risk performing operationally?",
            "decision_summary": "Keep the report detailed enough for operators, with queue-level resolution-hour and SLA risk context.",
            "story_title": "Resolution hours and SLA risk",
            "primary_measure": "actual_hours",
            "primary_dimension": "queue",
        },
        "analyst": {
            "audience": "analyst",
            "analysis_type": "diagnostic",
            "recommended_archetype": "Diagnostic / Outlier Report",
            "report_mode": "analyst",
            "business_question": "What is driving the incident pressure and where are the anomalies?",
            "decision_summary": "Explain the strongest driver hypotheses and outlier patterns in the incident data.",
            "story_title": "Incident driver analysis",
            "primary_measure": "actual_hours",
            "primary_dimension": "queue",
        },
    }

    briefs: dict[str, report_writer.ReportBrief] = {}
    rendered_blocks: dict[str, dict[str, object]] = {}
    for mode, config in scenarios.items():
        contract = ReportContract(
            session_id=f"ops-session-{mode}",
            status="confirmed",
            raw_prompt=config["business_question"],
            entity_name=semantic_model.entity_name,
            grain=semantic_model.grain,
            safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
            business_question=config["business_question"],
            decision_summary=config["decision_summary"],
            story_title=config["story_title"],
            audience=config["audience"],
            analysis_type=config["analysis_type"],
            report_mode=config["report_mode"],
            recommended_archetype=config["recommended_archetype"],
            primary_measure=config["primary_measure"],
            primary_dimension=config.get("primary_dimension"),
            primary_time_field="opened_at",
        )

        plan = report_planning.build_report_plan(
            session_id=f"ops-session-{mode}",
            profile=profile,
            semantic_model=semantic_model,
            report_contract=contract,
            methodology_summary=None,
        )
        computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
        brief = report_writer.build_report_brief(
            session_id=f"ops-session-{mode}",
            report_intent=None,
            report_storyboard=None,
            report_plan=plan,
            computed_report_data=computed,
        )
        rendered = report_rendering.build_rendered_report(
            session_id=f"ops-session-{mode}",
            profile=profile,
            report_brief=brief,
            report_intent=None,
            report_storyboard=None,
            report_contract=contract,
            report_plan=plan,
            computed_report_data=computed,
        )
        briefs[mode] = brief
        rendered_blocks[mode] = rendered.blocks[0].body

    assert briefs["executive"].report_mode == "executive"
    assert briefs["operational"].report_mode == "operational"
    assert briefs["analyst"].report_mode == "analyst"

    assert briefs["executive"].implications
    assert briefs["executive"].recommended_actions
    assert briefs["executive"].watchouts
    assert briefs["operational"].operational_summary
    assert briefs["operational"].bottlenecks
    assert briefs["operational"].key_changes
    assert briefs["operational"].intervention_guidance
    assert briefs["analyst"].analyst_findings
    assert briefs["analyst"].driver_hypotheses
    assert briefs["analyst"].next_questions

    assert all(section.what_the_data_says for section in briefs["executive"].sections)
    assert all(section.what_it_suggests for section in briefs["executive"].sections)
    assert all(section.why_it_matters_now for section in briefs["executive"].sections)
    assert all(section.recommended_actions for section in briefs["executive"].sections)
    assert all(section.next_questions for section in briefs["executive"].sections)

    assert rendered_blocks["executive"]["mode_summary"]["implications"]
    assert rendered_blocks["operational"]["mode_summary"]["operational_summary"]
    assert rendered_blocks["analyst"]["mode_summary"]["analyst_findings"]
    assert rendered_blocks["operational"]["mode_summary"]["reviewer_pass_applied"] is False


def test_report_writer_revision_focus_marks_reviewer_metadata() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Summarize the operational picture with more narrative depth.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="How are resolution hours and SLA risk performing operationally?",
        decision_summary="Keep the report detailed enough for operators, with queue-level resolution-hour and SLA risk context.",
        audience="operator",
        analysis_type="monitoring",
        report_mode="operational",
        recommended_archetype="Operational Monitoring View",
        primary_measure="actual_hours",
        primary_dimension="queue",
        primary_time_field="opened_at",
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    previous_brief = report_writer.build_report_brief(
        session_id="ops-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
    )
    revised_brief = report_writer.build_report_brief(
        session_id="ops-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
        previous_brief=previous_brief,
        revision_focus=["narrative", "visual"],
    )

    assert revised_brief.reviewer_pass_applied is True
    assert revised_brief.reviewer_focus == ["narrative", "visual"]
    assert any("Reviewer pass focused on" in item for item in revised_brief.reviewer_summary)


def test_report_quality_detects_missing_analyst_depth_and_records_reviewer_scopes() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Explain the incident pressure and outlier patterns for analyst review.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="What is driving incident pressure and what should analysts inspect next?",
        decision_summary="Keep the analysis dense enough for analysts, with driver hypotheses and follow-up questions.",
        audience="analyst",
        analysis_type="diagnostic",
        report_mode="analyst",
        recommended_archetype="Diagnostic / Outlier Report",
        primary_measure="actual_hours",
        primary_dimension="queue",
        primary_time_field="opened_at",
    )

    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    brief = report_writer.build_report_brief(
        session_id="ops-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
    )
    rendered = report_rendering.build_rendered_report(
        session_id="ops-session",
        profile=profile,
        report_brief=brief,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
        report_plan=plan,
        computed_report_data=computed,
    )

    weak_brief = brief.model_copy(
        update={
            "analyst_findings": [],
            "driver_hypotheses": [],
            "next_questions": [],
        }
    )
    quality = report_quality.build_report_quality_check(
        session_id="ops-session",
        semantic_model=semantic_model,
        report_plan=plan,
        computed_report_data=computed,
        report_brief=weak_brief,
        rendered_report=rendered,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
    )

    assert any(item.check_id == "brief-analyst-mode-depth" for item in quality.checks)
    assert "narrative" in quality.repair_scopes_applied
    assert quality.reviewer_pass_applied is True
    assert quality.reviewer_summary


def test_report_quality_fails_template_filler_and_internal_noise() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Monitor resolution hours and SLA risk for leadership this week.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Monitor resolution hours and SLA risk for leadership this week.",
        decision_summary="Show resolution-hour pressure, breach risk, and the queues creating the most pressure.",
        audience="executive",
        analysis_type="monitoring",
        recommended_archetype="Operational Monitoring View",
        primary_measure="actual_hours",
        primary_dimension="queue",
        primary_time_field="opened_at",
    )
    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    brief = report_writer.build_report_brief(
        session_id="ops-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
    )
    rendered = report_rendering.build_rendered_report(
        session_id="ops-session",
        profile=profile,
        report_brief=brief,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
        report_plan=plan,
        computed_report_data=computed,
    )
    summary_block = next(block for block in rendered.blocks if block.kind == "summary")
    summary_block.body["paragraphs"] = [
        "Record Count is 1000 for this section.",
        "Record Count is 1000 for this section.",
        r"D:\Local_LLM_Work\AI first report builder mar v1\output\session-report.html",
    ]

    quality = report_quality.build_report_quality_check(
        session_id="ops-session",
        semantic_model=semantic_model,
        report_plan=plan,
        computed_report_data=computed,
        report_brief=brief,
        rendered_report=rendered,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
    )

    assert quality.verdict == "fail"
    assert quality.export_blocked is True
    check_ids = {check.check_id for check in quality.checks}
    assert "duplicate_or_template_filler_narrative" in check_ids
    assert "executive_surface_contains_no_internal_noise" in check_ids


def test_report_quality_allows_business_audit_language() -> None:
    assert report_quality._has_internal_noise(
        ["A targeted audit of vendor spend should confirm the source of the variance before the next forecast update."]
    ) is False


def test_report_quality_allows_finance_cost_center_question_without_charge_warning() -> None:
    loaded = profiling.load_dataset(dataset_path("finance_variance"))
    profile = profiling.build_profile("finance-quality-session", loaded).model_copy(
        update={
            "resolved_domain": "finance",
            "resolved_entity": "finance_variance",
            "domain_resolution_summary": "Auto lens resolved this workbook to finance variance.",
            "domain_resolution_confidence": "high",
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "budget_variance")
    contract = ReportContract(
        session_id="finance-quality-session",
        status="confirmed",
        raw_prompt="Which cost centers have the largest budget variance and forecast risk?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Which cost centers have the largest budget variance and forecast risk?",
        decision_summary="Use budget variance to show which cost centers are driving the largest over- or under-budget movement.",
        story_title="Budget variance by cost center",
        audience="executive",
        analysis_type="comparison",
        report_mode="executive",
        recommended_archetype="Comparison Report",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="cost_center",
        primary_time_field="month",
        analysis_blocks=[
            StoryboardBlock(
                block_id="budget-variance",
                title="Budget Variance by Cost Center",
                question_answered="Which cost centers have the largest budget variance?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="cost_center",
                time_field="month",
                recommended_visual="horizontal_bar",
                selection_reason="Variance should be compared across cost centers with a ranked horizontal bar.",
                status="confirmed",
            )
        ],
    )
    plan = report_planning.build_report_plan(
        session_id="finance-quality-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    brief = report_writer.build_report_brief(
        session_id="finance-quality-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
    )
    rendered = report_rendering.build_rendered_report(
        session_id="finance-quality-session",
        profile=profile,
        report_brief=brief,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
        report_plan=plan,
        computed_report_data=computed,
    )
    rendered = rendered.model_copy(
        update={
            "title_text": "Budget variance analysis",
            "subtitle": "Which cost centers have the largest budget variance and forecast risk?",
        }
    )
    for block in rendered.blocks:
        if block.kind == "summary":
            block.body["paragraphs"] = [
                "Ops-101 and Field-330 account for the largest budget variances in the current period.",
                "A targeted audit of vendor spend in Ops-101 should confirm the source of the overspend before the next forecast update.",
            ]
        elif block.kind == "section":
            block.body["decision_summary"] = "Ops-101 has the largest budget variance and should be reviewed first."
            block.body["why_this_section_exists"] = "This section isolates the cost centers that drive the largest financial deviation."
            block.body["paragraphs"] = [
                "Ops-101 leads the ranked variance view, followed by Field-330.",
                "These two centers account for most of the current budget pressure.",
            ]

    quality = report_quality.build_report_quality_check(
        session_id="finance-quality-session",
        semantic_model=semantic_model,
        report_plan=plan,
        computed_report_data=computed,
        report_brief=brief,
        rendered_report=rendered,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
    )

    check_ids = {check.check_id for check in quality.checks}
    assert "metric_matches_question_charges" not in check_ids
    assert "executive_surface_contains_no_internal_noise" not in check_ids
    assert quality.export_blocked is False


def test_report_quality_fails_when_deterministic_writer_mode_is_used(monkeypatch) -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Monitor resolution hours and SLA risk for leadership this week.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Monitor resolution hours and SLA risk for leadership this week.",
        decision_summary="Show resolution-hour pressure, breach risk, and the queues creating the most pressure.",
        audience="executive",
        analysis_type="monitoring",
        recommended_archetype="Operational Monitoring View",
        primary_measure="actual_hours",
        primary_dimension="queue",
        primary_time_field="opened_at",
    )
    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    monkeypatch.setattr(report_writer, "create_report_writer_provider", lambda: report_writer.DeterministicReportWriter())
    brief = report_writer.build_report_brief(
        session_id="ops-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
    )
    rendered = report_rendering.build_rendered_report(
        session_id="ops-session",
        profile=profile,
        report_brief=brief,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
        report_plan=plan,
        computed_report_data=computed,
    )

    quality = report_quality.build_report_quality_check(
        session_id="ops-session",
        semantic_model=semantic_model,
        report_plan=plan,
        computed_report_data=computed,
        report_brief=brief,
        rendered_report=rendered,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
    )

    assert brief.strategy_provider == "deterministic"
    assert quality.verdict == "fail"
    assert quality.export_blocked is True
    assert any(check.check_id == "narrative_writer_degraded" for check in quality.checks)


def test_report_quality_allows_fixture_writer_during_fixture_acceptance(monkeypatch) -> None:
    monkeypatch.setenv("WORKFLOW_ACCEPTANCE_MODE", "true")
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="ops-session",
        status="confirmed",
        raw_prompt="Monitor resolution hours and SLA risk for leadership this week.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Monitor resolution hours and SLA risk for leadership this week.",
        decision_summary="Show resolution-hour pressure, breach risk, and the queues creating the most pressure.",
        audience="executive",
        analysis_type="monitoring",
        recommended_archetype="Operational Monitoring View",
        primary_measure="actual_hours",
        primary_dimension="queue",
        primary_time_field="opened_at",
    )
    plan = report_planning.build_report_plan(
        session_id="ops-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    brief = report_writer.build_report_brief(
        session_id="ops-session",
        report_intent=None,
        report_storyboard=None,
        report_plan=plan,
        computed_report_data=computed,
    )
    rendered = report_rendering.build_rendered_report(
        session_id="ops-session",
        profile=profile,
        report_brief=brief,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
        report_plan=plan,
        computed_report_data=computed,
    )

    quality = report_quality.build_report_quality_check(
        session_id="ops-session",
        semantic_model=semantic_model,
        report_plan=plan,
        computed_report_data=computed,
        report_brief=brief,
        rendered_report=rendered,
        report_intent=None,
        report_storyboard=None,
        report_contract=contract,
    )

    assert brief.strategy_provider == "fixture"
    assert quality.export_blocked is False
    assert not any(check.check_id == "narrative_writer_fixture" for check in quality.checks)


def test_report_quality_warns_on_fixture_writer_outside_acceptance_mode_for_payer_demo(monkeypatch) -> None:
    quality, brief, contract, _ = _build_healthcare_fixture_quality(
        session_id="showcase-revenue-fixture-qc",
        workbook_name="healthcare_showcase_1000.xlsx",
        prompt="Which payer-plan combinations are driving the largest balance and denial burden?",
        domain_reason="Encounter timing and healthcare revenue-cycle fields matched the healthcare lens.",
        monkeypatch=monkeypatch,
        acceptance_mode=False,
    )

    assert brief.strategy_provider == "fixture"
    assert contract.primary_measure == "bal_amt"
    assert quality.verdict == "warn"
    assert any(check.check_id == "narrative_writer_fixture" for check in quality.checks)


def test_report_quality_acceptance_mode_passes_grounded_payer_fixture_demo(monkeypatch) -> None:
    quality, brief, contract, _ = _build_healthcare_fixture_quality(
        session_id="showcase-revenue-fixture-acceptance",
        workbook_name="healthcare_showcase_1000.xlsx",
        prompt="Which payer-plan combinations are driving the largest balance and denial burden?",
        domain_reason="Encounter timing and healthcare revenue-cycle fields matched the healthcare lens.",
        monkeypatch=monkeypatch,
        acceptance_mode=True,
    )

    assert brief.strategy_provider == "fixture"
    assert contract.primary_measure == "bal_amt"
    assert quality.verdict == "pass"
    assert not any(check.check_id == "narrative_writer_fixture" for check in quality.checks)


def test_report_quality_acceptance_mode_uses_alternate_trend_visual_for_wait_segment_demo(monkeypatch) -> None:
    quality, brief, contract, plan = _build_healthcare_fixture_quality(
        session_id="wait-segment-fixture-acceptance",
        workbook_name="clinical_encounter_demo_500.xlsx",
        prompt="Which patient segments are experiencing the longest ED waits?",
        domain_reason="Encounter timing and patient segmentation fields matched the healthcare lens.",
        monkeypatch=monkeypatch,
        acceptance_mode=True,
    )

    trend_check_id = f"visual-{plan.sections[0].section_id}-trend"

    assert brief.strategy_provider == "fixture"
    assert contract.primary_metric_id == "avg_time_to_provider"
    assert quality.verdict == "pass"
    assert any(
        visual.kind == "line_chart" and visual.validation_status == "validated"
        for visual in plan.sections[0].visuals
    )
    assert not any(check.check_id == trend_check_id for check in quality.checks)


def test_local_best_quality_ollama_report_writer_runs_reviewer_pass(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "local_best_quality")
    monkeypatch.setenv("WORKFLOW_ACCEPTANCE_MODE", "true")
    monkeypatch.setenv("MODULE2_OLLAMA_MODEL", "qwen2.5:14b")
    monkeypatch.setenv("MODULE3_OLLAMA_MODEL", "qwen2.5:14b")
    request = _report_writer_test_request()
    payloads: list[dict[str, object]] = []
    released_models: list[str] = []
    responses = [
        _StubHttpxResponse(200, _report_writer_ollama_compact_success_payload()),
        _StubHttpxResponse(200, _report_writer_ollama_compact_polished_payload()),
    ]

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            payloads.append(json)
            return responses.pop(0)

    monkeypatch.setattr(report_writer.httpx, "Client", _StubClient)
    monkeypatch.setattr(
        provider_runtime,
        "unload_ollama_model",
        lambda **kwargs: released_models.append(str(kwargs["model_name"])) or True,
    )

    writer = report_writer.OllamaReportWriter(
        base_url="http://127.0.0.1:11434",
        model_name="qwen2.5:32b",
    )

    result = writer.draft_report_brief(request)

    assert len(payloads) == 2
    assert report_writer.MODULE4_OLLAMA_DRAFT_PROMPT_VERSION in payloads[0]["messages"][0]["content"]
    assert report_writer.MODULE4_OLLAMA_REVIEW_PROMPT_VERSION in payloads[1]["messages"][0]["content"]
    assert payloads[0]["keep_alive"] == "15m"
    assert payloads[1]["keep_alive"] == "15m"
    assert payloads[0]["options"]["temperature"] == 0.1
    assert payloads[1]["options"]["temperature"] == 0
    assert payloads[0]["options"]["num_predict"] > payloads[1]["options"]["num_predict"]
    assert payloads[0]["options"]["num_predict"] == 220
    assert payloads[1]["options"]["num_predict"] == 140
    assert payloads[0]["options"]["num_ctx"] == 4096
    assert payloads[0]["options"]["num_gpu"] == 0
    assert payloads[0]["options"]["num_batch"] == 64
    assert payloads[0]["options"]["num_thread"] == 16
    assert payloads[0]["options"]["top_k"] == 40
    assert payloads[0]["options"]["top_p"] == 0.85
    assert payloads[0]["options"]["repeat_penalty"] == 1.05
    assert payloads[0]["options"]["seed"] == 20260405
    assert payloads[1]["options"]["seed"] == 20260405
    compact_section_schema = payloads[0]["format"]["$defs"]["LocalOllamaDraftSection"]["properties"]
    assert "section_type" not in compact_section_schema
    assert "title" not in compact_section_schema
    assert "narrative_goal" in compact_section_schema
    assert released_models == ["qwen2.5:14b"]
    assert result.reviewer_pass_applied is True
    assert "Local best quality reviewer pass" in " ".join(result.reviewer_summary)
    assert result.sections[0].title == "Average time to provider"
    assert result.sections[0].section_type == "hero_kpi"


def test_local_fast_fallback_ollama_report_writer_skips_reviewer_pass(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "local_fast_fallback")
    monkeypatch.setenv("WORKFLOW_ACCEPTANCE_MODE", "true")
    request = _report_writer_test_request()
    payloads: list[dict[str, object]] = []

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            payloads.append(json)
            return _StubHttpxResponse(200, _report_writer_ollama_compact_success_payload())

    monkeypatch.setattr(report_writer.httpx, "Client", _StubClient)
    monkeypatch.setattr(
        provider_runtime,
        "unload_ollama_model",
        lambda **_: (_ for _ in ()).throw(AssertionError("Fast fallback should not unload competing models.")),
    )

    writer = report_writer.OllamaReportWriter(
        base_url="http://127.0.0.1:11434",
        model_name="phi4:14b",
    )

    result = writer.draft_report_brief(request)

    assert len(payloads) == 1
    assert report_writer.MODULE4_OLLAMA_DRAFT_PROMPT_VERSION in payloads[0]["messages"][0]["content"]
    assert payloads[0]["keep_alive"] == "15m"
    assert payloads[0]["options"]["temperature"] == 0.1
    assert payloads[0]["options"]["seed"] == 20260405
    compact_section_schema = payloads[0]["format"]["$defs"]["LocalOllamaDraftSection"]["properties"]
    assert compact_section_schema["section_id"]["type"] == "string"
    assert result.reviewer_pass_applied is False
    assert result.reviewer_summary == []
    assert result.sections[0].title == "Average time to provider"


def test_local_best_quality_ollama_report_writer_uses_deterministic_rescue_on_truncated_json(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "local_best_quality")
    monkeypatch.setenv("WORKFLOW_ACCEPTANCE_MODE", "true")
    monkeypatch.setenv("MODULE2_OLLAMA_MODEL", "qwen2.5:14b")
    monkeypatch.setenv("MODULE3_OLLAMA_MODEL", "qwen2.5:14b")
    request = _report_writer_test_request()
    payloads: list[dict[str, object]] = []

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            payloads.append(json)
            return _StubHttpxResponse(200, {"message": {"content": '{"executive_thesis":"truncated"'}})

    monkeypatch.setattr(report_writer.httpx, "Client", _StubClient)
    monkeypatch.setattr(provider_runtime, "unload_ollama_model", lambda **_: True)

    writer = report_writer.OllamaReportWriter(
        base_url="http://127.0.0.1:11434",
        model_name="qwen2.5:32b",
    )

    result = writer.draft_report_brief(request)

    assert len(payloads) == 2
    compact_section_schema = payloads[0]["format"]["$defs"]["LocalOllamaDraftSection"]["properties"]
    assert "insight_claims" not in compact_section_schema
    assert "next_questions" not in compact_section_schema
    compact_result_schema = payloads[0]["format"]["properties"]
    assert "operational_summary" not in compact_result_schema
    assert "analyst_findings" not in compact_result_schema
    assert result.reviewer_pass_applied is False
    assert any("deterministic section-fact rescue" in item.lower() for item in result.quality_notes)
    assert result.reviewer_summary == ["Local reviewer pass was skipped because the polish pass failed."]
    assert result.sections[0].what_the_data_says


def test_local_best_quality_ollama_report_writer_skips_reviewer_when_draft_is_too_slow(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "local_best_quality")
    monkeypatch.setenv("WORKFLOW_ACCEPTANCE_MODE", "true")
    monkeypatch.setenv("MODULE2_OLLAMA_MODEL", "qwen2.5:14b")
    monkeypatch.setenv("MODULE3_OLLAMA_MODEL", "qwen2.5:14b")
    request = _report_writer_test_request()
    payloads: list[dict[str, object]] = []
    monotonic_values = iter([0.0, 125.0])

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            payloads.append(json)
            return _StubHttpxResponse(200, _report_writer_ollama_compact_success_payload())

    monkeypatch.setattr(report_writer.httpx, "Client", _StubClient)
    monkeypatch.setattr(provider_runtime, "unload_ollama_model", lambda **_: True)
    monkeypatch.setattr(report_writer.time, "monotonic", lambda: next(monotonic_values))

    writer = report_writer.OllamaReportWriter(
        base_url="http://127.0.0.1:11434",
        model_name="qwen2.5:32b",
    )

    result = writer.draft_report_brief(request)

    assert len(payloads) == 1
    assert result.reviewer_pass_applied is False
    assert result.reviewer_summary == [
        "Local reviewer pass was skipped because the first pass already took 125.0 seconds on this machine."
    ]


def test_local_best_quality_ollama_writer_improves_fixture_output_over_fast_tier(monkeypatch) -> None:
    request = _report_writer_test_request()

    def _run_writer(preset: str, responses: list[_StubHttpxResponse], model_name: str) -> report_writer.ReportWriterDraftResult:
        monkeypatch.setenv("LAUNCHER_AI_PRESET", preset)

        class _StubClient:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> bool:
                return False

            def post(self, url, headers=None, json=None):
                return responses.pop(0)

        monkeypatch.setattr(report_writer.httpx, "Client", _StubClient)
        monkeypatch.setattr(provider_runtime, "unload_ollama_model", lambda **_: True)
        writer = report_writer.OllamaReportWriter(
            base_url="http://127.0.0.1:11434",
            model_name=model_name,
        )
        return writer.draft_report_brief(request)

    fast_result = _run_writer(
        "local_fast_fallback",
        [_StubHttpxResponse(200, _report_writer_ollama_compact_success_payload())],
        "phi4:14b",
    )
    best_result = _run_writer(
        "local_best_quality",
        [
            _StubHttpxResponse(200, _report_writer_ollama_compact_success_payload()),
            _StubHttpxResponse(200, _report_writer_ollama_compact_polished_payload()),
        ],
        "qwen2.5:32b",
    )

    assert fast_result.reviewer_pass_applied is False
    assert best_result.reviewer_pass_applied is True
    assert best_result.executive_thesis != fast_result.executive_thesis
    assert "Local best quality reviewer pass" in " ".join(best_result.reviewer_summary)
    assert best_result.recommended_actions != fast_result.recommended_actions


def test_openai_report_writer_retries_transient_500_then_succeeds(monkeypatch) -> None:
    request = _report_writer_test_request()
    responses = [
        _StubHttpxResponse(
            500,
            {"error": {"message": "temporary outage", "code": "server_error", "type": "server_error"}},
        ),
        _StubHttpxResponse(200, _report_writer_success_payload()),
    ]
    post_urls: list[str] = []

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            post_urls.append(url)
            return responses.pop(0)

    monkeypatch.setattr(report_writer.httpx, "Client", _StubClient)
    monkeypatch.setattr(report_writer.time, "sleep", lambda *_args: None)

    writer = report_writer.OpenAIReportWriter(
        model_name=report_writer.DEFAULT_MODULE4_OPENAI_MODEL,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
    )

    result = writer.draft_report_brief(request)

    assert result.executive_thesis
    assert len(post_urls) == 2
    assert writer.runtime_retry_attempts == 2
    assert writer.effective_provider == "openai"
    assert writer.effective_model == report_writer.DEFAULT_MODULE4_OPENAI_MODEL


def test_openai_report_writer_falls_back_to_ollama_after_transient_failures(monkeypatch) -> None:
    request = _report_writer_test_request()
    openai_attempts = 0
    ollama_attempts = 0

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            nonlocal openai_attempts, ollama_attempts
            if "api.openai.com" in url:
                openai_attempts += 1
                return _StubHttpxResponse(
                    500,
                    {"error": {"message": "temporary outage", "code": "server_error", "type": "server_error"}},
                )
            if url.endswith("/api/chat"):
                ollama_attempts += 1
                return _StubHttpxResponse(200, _report_writer_ollama_success_payload())
            raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(report_writer.httpx, "Client", _StubClient)
    monkeypatch.setattr(report_writer.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(
        report_writer.provider_runtime,
        "probe_ollama_model",
        lambda **kwargs: provider_runtime.ModelProbe(
            provider="ollama",
            model_name="phi4:14b",
            available=True,
            issue_kind="ready",
        ),
    )

    writer = report_writer.OpenAIReportWriter(
        model_name=report_writer.DEFAULT_MODULE4_OPENAI_MODEL,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
    )

    result = writer.draft_report_brief(request)

    assert result.executive_thesis.startswith("Ollama recovered")
    assert openai_attempts == 3
    assert ollama_attempts == 1
    assert writer.runtime_retry_attempts == 3
    assert writer.effective_provider == "ollama"
    assert writer.effective_model == "phi4:14b"
    assert "temporary outage" in (writer.fallback_reason or "").lower()
    assert "ollama backup path" in (writer.retry_hint or "").lower()


def test_openai_report_writer_does_not_retry_non_transient_400(monkeypatch) -> None:
    request = _report_writer_test_request()
    post_attempts = 0

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            nonlocal post_attempts
            post_attempts += 1
            return _StubHttpxResponse(
                400,
                {"error": {"message": "schema mismatch", "code": "invalid_request_error", "type": "invalid_request_error"}},
            )

    monkeypatch.setattr(report_writer.httpx, "Client", _StubClient)
    monkeypatch.setattr(report_writer.time, "sleep", lambda *_args: None)

    writer = report_writer.OpenAIReportWriter(
        model_name=report_writer.DEFAULT_MODULE4_OPENAI_MODEL,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
    )

    with pytest.raises(report_writer.ReportWriterProviderRuntimeError, match="400"):
        writer.draft_report_brief(request)

    assert post_attempts == 1
    assert writer.runtime_retry_attempts == 1


def test_report_generation_watchdog_recovers_stale_provider_attempt(monkeypatch) -> None:
    client = TestClient(app)
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    store = SessionStore(get_settings())
    stale_run = ReportGenerationRun(
        session_id=session_id,
        status="running",
        current_stage="drafting_report_brief",
        started_at=_iso_ago(420),
        last_progress_at=_iso_ago(420),
        last_stage_change_at=_iso_ago(420),
        detail=["OpenAI attempt 1 started."],
        preferred_provider="openai",
        preferred_model=report_writer.DEFAULT_MODULE4_OPENAI_MODEL,
        effective_provider="openai",
        effective_model=report_writer.DEFAULT_MODULE4_OPENAI_MODEL,
        active_operation="drafting_report_brief_openai",
        attempt_number=1,
        attempt_started_at=_iso_ago(420),
        attempt_deadline_at=_iso_ago(90),
        generation_token="stale-token",
        watchdog_status="lease_active",
    )
    store.update_fields(
        session_id,
        report_generation_run_json=stale_run.model_dump_json(),
        stage="report_generation_started",
    )

    observed: dict[str, object] = {}

    def _stub_execute(self, session_id: str, *, started_at: str, generation_token: str) -> None:
        observed["session_id"] = session_id
        observed["generation_token"] = generation_token

    monkeypatch.setattr(SessionStore, "_execute_report_generation", _stub_execute)

    status = store.get_report_status(session_id)

    assert status.report_generation_run is not None
    assert status.report_generation_run.watchdog_status == "recovering"
    assert status.report_generation_run.recovery_count == 1
    assert status.report_generation_run.generation_token != "stale-token"
    assert status.report_generation_run.stale_reason == "OpenAI attempt exceeded lease."


def test_report_generation_watchdog_keeps_just_started_unregistered_worker_running(monkeypatch) -> None:
    client = TestClient(app)
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    store = SessionStore(get_settings())
    now_iso = datetime.now(timezone.utc).isoformat()
    just_started_run = ReportGenerationRun(
        session_id=session_id,
        status="running",
        current_stage="computing_metrics",
        started_at=now_iso,
        last_progress_at=now_iso,
        last_stage_change_at=now_iso,
        detail=["Computing metrics and section payloads from the cleaned working layer."],
        active_operation="computing_metrics",
        generation_token="startup-token",
        watchdog_status="healthy",
    )
    store.update_fields(
        session_id,
        report_generation_run_json=just_started_run.model_dump_json(),
        stage="report_generation_started",
    )

    monkeypatch.setattr("app.services.sessions._report_generation_worker_alive", lambda *_args, **_kwargs: False)
    monkeypatch.setattr("app.services.sessions._report_generation_worker_started", lambda *_args, **_kwargs: False)

    status = store.get_report_status(session_id)

    assert status.report_generation_run is not None
    assert status.report_generation_run.status == "running"
    assert status.report_generation_run.current_stage == "computing_metrics"
    assert status.report_generation_run.watchdog_status == "healthy"


def test_report_generation_watchdog_blocks_when_recovery_is_exhausted() -> None:
    client = TestClient(app)
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    store = SessionStore(get_settings())
    exhausted_run = ReportGenerationRun(
        session_id=session_id,
        status="running",
        current_stage="drafting_report_brief",
        started_at=_iso_ago(700),
        last_progress_at=_iso_ago(700),
        last_stage_change_at=_iso_ago(700),
        detail=["Recovered attempt also stalled."],
        preferred_provider="openai",
        preferred_model=report_writer.DEFAULT_MODULE4_OPENAI_MODEL,
        effective_provider="openai",
        effective_model=report_writer.DEFAULT_MODULE4_OPENAI_MODEL,
        active_operation="drafting_report_brief_openai",
        attempt_number=2,
        attempt_started_at=_iso_ago(700),
        attempt_deadline_at=_iso_ago(120),
        generation_token="stale-token",
        recovery_count=1,
        watchdog_status="lease_active",
    )
    store.update_fields(
        session_id,
        report_generation_run_json=exhausted_run.model_dump_json(),
        stage="report_generation_started",
    )

    status = store.get_report_status(session_id)

    assert status.report_generation_run is not None
    assert status.report_generation_run.status == "blocked"
    assert status.report_generation_run.watchdog_status == "blocked"
    assert "recovery exhausted" in (status.report_generation_run.stale_reason or "").lower()


def test_report_generation_snapshot_normalizes_legacy_repairing_plan_stage(monkeypatch) -> None:
    client = TestClient(app)
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    store = SessionStore(get_settings())
    monkeypatch.setattr("app.services.sessions._report_generation_worker_alive", lambda *_args, **_kwargs: True)
    legacy_payload = {
        "session_id": session_id,
        "status": "running",
        "current_stage": "auto_repairing_plan",
        "detail": ["Repair pass started from legacy stage metadata."],
        "started_at": _iso_ago(60),
        "last_progress_at": _iso_ago(5),
        "last_stage_change_at": _iso_ago(5),
        "active_operation": "auto_repairing_plan",
        "generation_token": "legacy-token",
        "watchdog_status": "healthy",
    }
    store.update_fields(
        session_id,
        report_generation_run_json=json.dumps(legacy_payload),
        stage="report_generation_started",
    )

    snapshot = store.get_snapshot(session_id)

    assert snapshot.report_generation_run is not None
    assert snapshot.report_generation_run.current_stage == "repairing_plan"
    assert snapshot.report_generation_run.active_operation == "repairing_plan"

    persisted = ReportGenerationRun.model_validate_json(store.get_row(session_id)["report_generation_run_json"])
    assert persisted.current_stage == "repairing_plan"
    assert persisted.active_operation == "repairing_plan"


def test_report_generation_status_recovers_completed_outputs_from_stale_running_metadata() -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)
    store = SessionStore(get_settings())
    stale_run = ReportGenerationRun(
        session_id=session_id,
        status="running",
        current_stage="repairing_plan",
        started_at=_iso_ago(120),
        last_progress_at=_iso_ago(30),
        last_stage_change_at=_iso_ago(30),
        detail=["QC flagged plan or visual fit issues. Running one deterministic repair pass before finalizing the draft."],
        active_operation="drafting_report_brief_openai",
        attempt_number=1,
        attempt_started_at=_iso_ago(30),
        attempt_deadline_at=_iso_ago(5),
        generation_token="stale-complete-token",
        watchdog_status="lease_active",
    )
    store.update_fields(
        session_id,
        report_generation_run_json=stale_run.model_dump_json(),
        stage="report_computed",
    )

    status = store.get_report_status(session_id)

    assert status.report_generation_run is not None
    assert status.report_generation_run.status == "complete"
    assert status.report_generation_run.current_stage == "complete"
    assert status.report_generation_run.active_operation == "complete"
    assert status.run_state is not None
    assert status.run_state.status == "complete"
    assert store.get_row(session_id)["stage"] == "report_generated"


def test_generated_report_deduplicates_fallback_hero_metrics_for_non_count_questions() -> None:
    client = TestClient(app)
    session_id = _build_generated_demo_report_session(client)
    store = SessionStore(get_settings())

    snapshot = store.get_snapshot(session_id)
    assert snapshot.computed_report_data is not None
    metric_keys = [metric.metric_key for metric in snapshot.computed_report_data.metrics]

    assert metric_keys
    assert metric_keys.count("raw:record_count:count") <= 1


def test_report_generation_status_blocks_unknown_persisted_stage_instead_of_raising() -> None:
    client = TestClient(app)
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    store = SessionStore(get_settings())
    invalid_payload = {
        "session_id": session_id,
        "status": "running",
        "current_stage": "mystery_stage",
        "detail": ["This persisted stage is not valid anymore."],
        "started_at": _iso_ago(60),
        "last_progress_at": _iso_ago(5),
        "last_stage_change_at": _iso_ago(5),
        "active_operation": "mystery_stage",
        "generation_token": "broken-token",
        "watchdog_status": "healthy",
    }
    store.update_fields(
        session_id,
        report_generation_run_json=json.dumps(invalid_payload),
        stage="report_generation_started",
    )

    status = store.get_report_status(session_id)

    assert status.report_generation_run is not None
    assert status.report_generation_run.status == "blocked"
    assert status.report_generation_run.current_stage == "blocked"
    assert "invalid persisted report-generation stage" in (status.report_generation_run.stale_reason or "").lower()
    assert status.run_state is not None
    assert status.run_state.status == "blocked"


def test_persist_report_generation_run_canonicalizes_legacy_repairing_stage_alias() -> None:
    client = TestClient(app)
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    store = SessionStore(get_settings())

    run = store._persist_report_generation_run(
        session_id,
        status="running",
        current_stage="auto_repairing_plan",
        active_operation="auto_repairing_plan",
        detail=["Legacy alias should be canonicalized before persisting."],
    )

    assert run.current_stage == "repairing_plan"
    assert run.active_operation == "repairing_plan"
    persisted = ReportGenerationRun.model_validate_json(store.get_row(session_id)["report_generation_run_json"])
    assert persisted.current_stage == "repairing_plan"
    assert persisted.active_operation == "repairing_plan"


def test_persist_run_state_allows_progress_phase_to_clear() -> None:
    client = TestClient(app)
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    store = SessionStore(get_settings())

    initial = store._persist_run_state(
        session_id,
        module="report",
        status="running",
        progress_phase="Generating report",
    )
    assert initial.progress_phase == "Generating report"

    cleared = store._persist_run_state(session_id, progress_phase=None)

    assert cleared.progress_phase is None
    assert store.get_snapshot(session_id).run_state.progress_phase is None


def test_session_store_reuses_shared_duckdb_connection(monkeypatch) -> None:
    settings = get_settings()
    sessions_service._DUCKDB_CONNECTIONS.clear()
    original_connect = sessions_service.duckdb.connect
    connect_calls = 0

    def tracked_connect(path: str):
        nonlocal connect_calls
        connect_calls += 1
        return original_connect(path)

    monkeypatch.setattr(sessions_service.duckdb, "connect", tracked_connect)

    try:
        SessionStore(settings)
        SessionStore(settings)
    finally:
        for connection in sessions_service._DUCKDB_CONNECTIONS.values():
            connection.close()
        sessions_service._DUCKDB_CONNECTIONS.clear()

    assert connect_calls == 1


def test_visual_registry_prefers_patient_dimensions_for_patient_segment_questions() -> None:
    patient_score = report_visual_registry.patient_segment_dimension_score(
        "insurance_type",
        "Which patient segments are experiencing the longest ED waits?",
    )
    operational_score = report_visual_registry.patient_segment_dimension_score(
        "facility",
        "Which patient segments are experiencing the longest ED waits?",
    )

    assert patient_score > operational_score


def test_report_compute_emits_box_plot_visual_payload() -> None:
    dataframe = pl.DataFrame(
        {
            "age": [22, 27, 34, 41, 48, 55, 63, 71],
            "sex": ["F", "M", "F", "M", "F", "M", "F", "M"],
            "arrival_datetime": [
                "2026-01-01T08:00:00",
                "2026-01-01T09:00:00",
                "2026-01-02T08:00:00",
                "2026-01-02T09:00:00",
                "2026-01-03T08:00:00",
                "2026-01-03T09:00:00",
                "2026-01-04T08:00:00",
                "2026-01-04T09:00:00",
            ],
        }
    )
    profile = profiling.build_profile(
        "distribution-session",
        profiling.LoadedDataset(
            name="distribution",
            path=dataset_path("broken_schema"),
            dataframe=dataframe,
            file_type="csv",
        ),
    )
    semantic_model = semantic.build_semantic_model(profile, dataframe)
    contract = ReportContract(
        session_id="distribution-session",
        status="confirmed",
        raw_prompt="Show the age distribution for encounters.",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="What does the age distribution look like across encounters?",
        decision_summary="Use a box plot to summarize the spread of age across the working layer.",
        audience="analyst",
        analysis_type="diagnostic",
        recommended_archetype="Diagnostic / Outlier Report",
        primary_measure="age",
        primary_time_field="arrival_datetime",
        analysis_blocks=[
            StoryboardBlock(
                block_id="age-distribution",
                title="Age Distribution",
                question_answered="What is the age distribution?",
                primary_measure="age",
                time_field="arrival_datetime",
                recommended_visual="box_plot",
                selection_reason="Box plot is the clearest distribution view for age spread.",
                status="confirmed",
            )
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="distribution-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, dataframe)

    box_plot = next(visual for visual in computed.visuals if visual.kind == "box_plot")

    assert box_plot.validation_status == "validated"
    assert box_plot.x_key == "label"
    assert box_plot.y_keys == ["min", "q1", "median", "q3", "max"]
    assert len(box_plot.rows) == 1


def test_healthcare_showcase_wait_time_question_builds_chart_capable_report() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-wait-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, facility, complaint, and payer fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing and encounter context fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="showcase-wait-session",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Operational Monitoring View"],
        prompt="Which facilities and shifts are driving the longest time-to-provider delays?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)
    plan = report_planning.build_report_plan(
        session_id="showcase-wait-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    report_sections = [section for section in plan.sections if section.surface == "report"]

    assert contract.primary_metric_kind == "derived"
    assert contract.primary_metric_id == "avg_time_to_provider"
    assert report_sections
    assert report_sections[0].selected_visual in {
        "horizontal_bar",
        "grouped_bar_chart",
        "heatmap_table",
        "box_plot",
        "lollipop_chart",
        "line_chart",
    }
    assert report_sections[0].selected_visual != "bar_chart"
    assert any(metric.metric_id == "avg_time_to_provider" for section in computed.sections for metric in section.metrics)
    assert any(
        visual.kind in {"horizontal_bar", "grouped_bar_chart", "heatmap_table", "box_plot", "lollipop_chart"}
        and visual.validation_status == "validated"
        for visual in computed.visuals
    )


def test_healthcare_showcase_boarding_question_keeps_chartable_rows_for_admitted_patients() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-boarding-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, boarding, facility, and shift fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing, facility, shift, and boarding fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    contract = ReportContract(
        session_id="showcase-boarding-session",
        status="confirmed",
        raw_prompt="Where are boarding delays creating the biggest bottlenecks for admitted patients by facility and shift?",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        business_question="Where are boarding delays creating the biggest bottlenecks for admitted patients by facility and shift?",
        decision_summary="Show the admitted-patient boarding hotspots by facility and shift.",
        story_title="Boarding Delays by Facility and Shift",
        audience="operator",
        analysis_type="comparison",
        report_mode="operational",
        recommended_archetype="Operational Monitoring View",
        primary_measure="boarding_minutes",
        primary_dimension="facility",
        analysis_blocks=[
            StoryboardBlock(
                block_id="boarding-hotspots",
                title="Boarding Delay Hotspots by Facility and Shift",
                question_answered="Which facility and shift combinations have the highest average boarding delay for admitted patients, and how much volume do they represent?",
                primary_measure="boarding_minutes",
                preferred_aggregation="average",
                grouping_dimension="facility",
                breakout_dimension="shift_bucket",
                filters=[ReportFilterSelection(field_name="bed_request_flag", operator="equals", values=["1"])],
                recommended_visual="heatmap_table",
                selection_reason="Use a facility-by-shift hotspot view for admitted patients.",
                status="confirmed",
            )
        ],
    )

    plan = report_planning.build_report_plan(
        session_id="showcase-boarding-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)

    section = next(section for section in plan.sections if section.section_id == "boarding-hotspots")
    selected_visual = next(visual for visual in section.visuals if visual.is_selected)
    computed_visual = next(
        visual
        for visual in computed.visuals
        if visual.section_id == "boarding-hotspots" and visual.kind == section.selected_visual
    )

    assert selected_visual.kind in {"grouped_bar_chart", "stacked_bar_chart"}
    assert selected_visual.kind != "percent_stacked_bar"
    assert computed_visual.rows
    assert any(row.get("label") for row in computed_visual.rows)


def test_healthcare_showcase_boarding_question_fixture_planner_prefers_boarding_minutes_and_facility_shift() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-boarding-fixture-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, boarding, facility, and shift fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing, facility, shift, and boarding fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="showcase-boarding-fixture-session",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Operational Monitoring View"],
        prompt="Where are boarding delays creating the biggest bottlenecks for admitted patients by facility and shift?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)

    assert draft.primary_metric_kind == "raw"
    assert draft.primary_measure == "boarding_minutes"
    assert draft.primary_dimension == "facility"
    assert draft.primary_time_field is None
    assert len(draft.blocks) == 1

    block = draft.blocks[0]
    assert block.grouping_dimension == "facility"
    assert block.breakout_dimension == "shift_bucket"
    assert block.comparison_measure == "record_count"
    assert block.filters == [ReportFilterSelection(field_name="bed_request_flag", operator="equals", values=["1"])]
    assert block.recommended_visual in {"grouped_bar_chart", "stacked_bar_chart", "percent_stacked_bar", "heatmap_table", "matrix_table"}


def test_healthcare_showcase_lwbs_question_does_not_duplicate_outcome_filters() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-lwbs-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, disposition, and complaint fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing, disposition, and complaint fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="showcase-lwbs-session",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt="Which encounter patterns are most associated with patients leaving without being seen?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)
    plan = report_planning.build_report_plan(
        session_id="showcase-lwbs-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)

    assert contract.primary_metric_kind == "derived"
    assert contract.primary_metric_id == "left_without_being_seen_rate"
    assert contract.analysis_blocks
    assert all(
        not any(
            filter_item.field_name == "discharge_disposition"
            and {str(value).strip().lower() for value in filter_item.values} <= {"left without being seen", "lwbs"}
            for filter_item in block.filters
        )
        for block in contract.analysis_blocks
        if block.metric_id == "left_without_being_seen_rate"
    )
    assert all(not visual.filters for section in plan.sections for visual in section.visuals if section.metrics and section.metrics[0].metric_id == "left_without_being_seen_rate")
    assert any(
        0.0 < metric.value < 1.0 and (metric.valid_row_count or 0) > 0
        for section in computed.sections
        for metric in section.metrics
        if metric.metric_id == "left_without_being_seen_rate"
    )
    assert any(visual.rows for visual in computed.visuals if visual.kind == "horizontal_bar")


def test_clinical_encounter_wait_time_contract_strips_incompatible_lwbs_filters() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("clinical_encounter_demo_500.xlsx"))
    profile = profiling.build_profile("sample-wait-filter-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, disposition, and patient segment fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing, disposition, and patient segment fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    derived_metric = next(metric for metric in semantic_model.derived_metrics if metric.metric_id == "avg_time_to_provider")
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="sample-wait-filter-session",
        dataset_name="clinical_encounter_demo_500.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt="Which patient segments are experiencing the longest ED waits?",
    )

    draft = report_contract_planner_service.ReportContractDraftResult(
        business_question="Which patient segments are experiencing the longest ED waits?",
        decision_summary="Use arrival-to-provider timing to show which language-based patient segments are waiting longest.",
        story_title="ED wait time by patient segment",
        audience="operator",
        report_mode="operational",
        analysis_type="diagnostic",
        recommended_archetype="Diagnostic / Outlier Report",
        primary_metric_kind="derived",
        primary_metric_id=derived_metric.metric_id,
        primary_formula_hint=derived_metric.formula_hint,
        primary_metric_unit=derived_metric.unit,
        primary_dimension="language",
        primary_time_field=derived_metric.time_field,
        blocks=[
            StoryboardBlock(
                block_id="wait-language",
                title="Average Time to Provider by Language",
                question_answered="Which patient segments are experiencing the longest ED waits?",
                metric_kind="derived",
                metric_id=derived_metric.metric_id,
                formula_hint=derived_metric.formula_hint,
                unit=derived_metric.unit,
                grouping_dimension="language",
                filters=[
                    ReportFilterSelection(
                        field_name="discharge_disposition",
                        operator="in",
                        values=["Left Without Being Seen", "lwbs"],
                    )
                ],
                recommended_visual="horizontal_bar",
                selection_reason="Rank average wait time by patient language segment.",
                status="draft",
            )
        ],
    )

    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)
    plan = report_planning.build_report_plan(
        session_id="sample-wait-filter-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)

    assert contract.analysis_blocks
    block = contract.analysis_blocks[0]
    assert block.metric_id == "avg_time_to_provider"
    assert not any(
        filter_item.field_name == "discharge_disposition"
        and {str(value).strip().lower() for value in filter_item.values} <= {"left without being seen", "lwbs"}
        for filter_item in block.filters
    )
    assert any("provider-seen timestamps" in note.lower() for note in contract.quality_notes)

    section = next(section for section in plan.sections if section.section_id == "wait-language")
    assert all(
        not any(
            filter_item.field_name == "discharge_disposition"
            and {str(value).strip().lower() for value in filter_item.values} <= {"left without being seen", "lwbs"}
            for filter_item in visual.filters
        )
        for visual in section.visuals
    )

    selected_visual = next(
        visual
        for visual in computed.visuals
        if visual.section_id == "wait-language" and visual.kind == section.selected_visual
    )
    assert selected_visual.rows
    assert any(
        metric.metric_id == "avg_time_to_provider" and (metric.valid_row_count or 0) > 0 and metric.value > 0
        for metric in computed.sections[0].metrics
    )


def test_healthcare_showcase_revenue_burden_question_avoids_record_count_primary() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-revenue-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, payer, charge, and claim fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing and healthcare revenue-cycle fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="showcase-revenue-session",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt="Which payer-plan combinations are driving the largest balance and denial burden?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)
    plan = report_planning.build_report_plan(
        session_id="showcase-revenue-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)
    report_sections = [section for section in plan.sections if section.surface == "report"]

    assert contract.status in {"draft", "needs_input", "confirmed"}
    assert contract.primary_metric_kind == "raw"
    assert contract.primary_measure == "bal_amt"
    assert contract.primary_dimension in {"plan_name", "insurance_type", "payor"}
    assert contract.primary_measure != "record_count"
    assert len(report_sections) >= 2
    assert any("denial" in section.title.lower() for section in report_sections)
    assert computed.visuals
    assert any(
        visual.kind in {"waterfall_chart", "grouped_bar_chart", "horizontal_bar", "treemap", "heatmap_table", "matrix_table"}
        and visual.validation_status == "validated"
        for visual in computed.visuals
    )


def test_healthcare_showcase_revenue_burden_suggestions_include_payer_balance_focus() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-revenue-suggestions", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, payer, charge, and claim fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing and healthcare revenue-cycle fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="showcase-revenue-suggestions",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt="Which payer-plan combinations are driving the largest balance and denial burden?",
    )

    batch = report_contract_planner_service.fallback_report_suggestion_batch(request, desired_count=4)
    questions = [item.question for item in batch.suggestions]

    assert "Which payer-plan combinations are driving the largest balance and denial burden?" in questions
    assert any("denial" in question.lower() and "balance" in question.lower() for question in questions)
    assert len(questions) >= 3
    assert all(
        any(term in question.lower() for term in ("payer", "plan", "balance", "denial", "claim"))
        for question in questions[:3]
    )
    assert not any(
        any(term in question.lower() for term in ("wait", "staying", "chief complaint"))
        for question in questions[:3]
    )


def test_validated_suggestion_batch_keeps_equal_score_payer_questions_stable(monkeypatch: pytest.MonkeyPatch) -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("payer-equal-score-suggestions", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because payer, balance, denial, and encounter fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Payer, balance, denial, and encounter fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="payer-equal-score-suggestions",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt="Which payer-plan combinations are driving the largest balance and denial burden?",
    )
    suggestions = [
        report_contract_planner_service.SuggestedReportQuestion(
            question="Which payer-plan combinations are driving the largest balance and denial burden?",
            why_it_matters="Highlights the largest revenue-cycle exposures by payer and plan.",
            primary_measure="bal_amt",
            evidence_fields=["insurance_type", "plan_name", "bal_amt", "denial_flag"],
            grounding_confidence="high",
            suggested_visual_families=["horizontal_bar"],
            reportability_score=0.78,
            default_decision_summary="Compare outstanding balance by payer-plan combination and keep denial burden visible.",
            default_story_title="Payer balance and denial burden",
        ),
        report_contract_planner_service.SuggestedReportQuestion(
            question="How do denial pressure and outstanding balance differ across payers?",
            why_it_matters="Shows which payers combine high balance exposure with heavy denial pressure.",
            primary_measure="bal_amt",
            evidence_fields=["insurance_type", "denial_flag", "bal_amt"],
            grounding_confidence="high",
            suggested_visual_families=["horizontal_bar"],
            reportability_score=0.78,
            default_decision_summary="Show which payers combine the highest balance exposure with the heaviest denial pressure.",
            default_story_title="Payer denial and balance burden",
        ),
    ]
    batch = report_contract_planner_service.ReportSuggestionBatchResult(status="ready", suggestions=suggestions)

    monkeypatch.setattr(report_contract_planner_service, "_requires_tight_suggestion_alignment", lambda _prompt: True)
    monkeypatch.setattr(report_contract_planner_service, "_suggestion_focus_alignment_score", lambda _prompt, _question: 120)

    validated = report_contract_planner_service._validated_suggestion_batch(
        request,
        batch,
        desired_count=2,
    )

    assert [item.question for item in validated.suggestions[:2]] == [item.question for item in suggestions]


def test_clinical_encounter_wait_segment_suggestions_stay_on_wait_segment_topics() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("clinical_encounter_demo_500.xlsx"))
    profile = profiling.build_profile("clinical-wait-suggestions", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing and patient-facing segment fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing, insurance, language, arrival mode, and complaint fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="clinical-wait-suggestions",
        dataset_name="clinical_encounter_demo_500.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt="Which patient segments are experiencing the longest ED waits?",
    )

    batch = report_contract_planner_service.fallback_report_suggestion_batch(request, desired_count=4)
    questions = [item.question for item in batch.suggestions]

    assert len(questions) >= 3
    assert all(
        ("wait" in question.lower() or "time-to-provider" in question.lower() or "time to provider" in question.lower())
        and any(
            term in question.lower()
            for term in ("patient", "segment", "insurance", "arrival", "language", "complaint", "age", "sex")
        )
        for question in questions[:3]
    )
    assert not any(
        any(term in question.lower() for term in ("balance", "denial", "charge", "charges", "staying overall"))
        for question in questions[:3]
    )


def test_validated_suggestion_batch_reranks_tight_wait_prompt_away_from_off_topic_questions() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("clinical_encounter_demo_500.xlsx"))
    profile = profiling.build_profile("clinical-wait-rerank", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing and patient-facing segment fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing, insurance, language, arrival mode, and complaint fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="clinical-wait-rerank",
        dataset_name="clinical_encounter_demo_500.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt="Which patient segments are experiencing the longest ED waits?",
    )

    batch = report_contract_planner_service.ReportSuggestionBatchResult(
        status="ready",
        suggestions=[
            report_contract_planner_service.SuggestedReportQuestion(
                question="Which insurance types have the highest average charges, and how does age differ across them?",
                why_it_matters="Off-topic financial comparison for a wait-segment prompt.",
                primary_metric_kind="raw",
                primary_metric_id=None,
                primary_measure="total_charges",
                evidence_fields=["insurance_type", "total_charges", "age"],
                evidence_metric_id="total_charges",
                grounding_confidence="medium",
                uses_derived_metric=False,
                default_decision_summary="Compare charges by insurance type.",
                default_story_title="Charges by insurance type",
                default_analysis_type="comparison",
                default_report_mode="executive",
                suggested_section_intent="Compare charges and age mix.",
                suggested_visual_families=["grouped_bar_chart"],
                reportability_score=0.96,
            ),
            report_contract_planner_service.SuggestedReportQuestion(
                question="How long are patients staying overall, and which departments or dispositions have the longest stays?",
                why_it_matters="Off-topic LOS view for a wait-segment prompt.",
                primary_metric_kind="derived",
                primary_metric_id="ed_length_of_stay",
                primary_measure=None,
                evidence_fields=["arrival_datetime", "disposition_datetime", "department", "discharge_disposition"],
                evidence_metric_id="ed_length_of_stay",
                grounding_confidence="high",
                uses_derived_metric=True,
                default_decision_summary="Compare length of stay across departments and dispositions.",
                default_story_title="Length of stay overview",
                default_analysis_type="summary",
                default_report_mode="executive",
                suggested_section_intent="Compare length of stay drivers.",
                suggested_visual_families=["horizontal_bar"],
                reportability_score=0.97,
            ),
            report_contract_planner_service.SuggestedReportQuestion(
                question="How do ED wait times differ by insurance type and arrival mode?",
                why_it_matters="Patient-facing wait segmentation.",
                primary_metric_kind="derived",
                primary_metric_id="avg_time_to_provider",
                primary_measure=None,
                evidence_fields=["arrival_datetime", "provider_seen_datetime", "insurance_type", "arrival_mode"],
                evidence_metric_id="avg_time_to_provider",
                grounding_confidence="high",
                uses_derived_metric=True,
                default_decision_summary="Compare wait time by insurance and arrival mode.",
                default_story_title="ED wait time by insurance and arrival mode",
                default_analysis_type="comparison",
                default_report_mode="operational",
                suggested_section_intent="Compare patient-facing wait segments.",
                suggested_visual_families=["grouped_bar_chart"],
                reportability_score=0.88,
            ),
            report_contract_planner_service.SuggestedReportQuestion(
                question="Which patient segments are experiencing the longest ED waits?",
                why_it_matters="Primary wait-segment question.",
                primary_metric_kind="derived",
                primary_metric_id="avg_time_to_provider",
                primary_measure=None,
                evidence_fields=["arrival_datetime", "provider_seen_datetime"],
                evidence_metric_id="avg_time_to_provider",
                grounding_confidence="high",
                uses_derived_metric=True,
                default_decision_summary="Use time to provider to show the longest wait segments.",
                default_story_title="ED wait time by patient segment",
                default_analysis_type="diagnostic",
                default_report_mode="operational",
                suggested_section_intent="Lead with the patient segments experiencing the longest waits.",
                suggested_visual_families=["horizontal_bar"],
                reportability_score=0.95,
            ),
        ],
    )

    validated = report_contract_planner_service._validated_suggestion_batch(
        request,
        batch,
        desired_count=3,
    )
    questions = [item.question for item in validated.suggestions]

    assert len(questions) == 3
    assert all(
        ("wait" in question.lower() or "time-to-provider" in question.lower() or "time to provider" in question.lower())
        and "charge" not in question.lower()
        and "staying overall" not in question.lower()
        for question in questions
    )


def test_healthcare_showcase_complaint_mix_question_prefers_record_count() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-complaint-session", loaded).model_copy(
        update={
            "resolved_domain": "healthcare",
            "resolved_entity": "healthcare_encounter",
            "domain_resolution_summary": "Auto lens resolved this workbook to healthcare encounter because encounter timing, complaint, and disposition fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Encounter timing and complaint-to-disposition fields matched the healthcare lens."],
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="showcase-complaint-session",
        dataset_name="healthcare_showcase_1000.xlsx",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[field.name for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=["patient_id", "mrn"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[field.name for field in semantic_model.measures]],
        candidate_dimensions=[field.name for field in semantic_model.dimensions],
        candidate_time_fields=[field.name for field in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis", "Operational Monitoring View"],
        prompt="Which chief complaint groups drive the most encounters, and what dispositions follow each group?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)
    plan = report_planning.build_report_plan(
        session_id="showcase-complaint-session",
        profile=profile,
        semantic_model=semantic_model,
        report_contract=contract,
        methodology_summary=None,
    )
    computed = report_compute.build_computed_report_data(plan, semantic_model, loaded.dataframe)

    assert contract.primary_measure == "record_count"
    assert contract.primary_metric_kind == "raw"
    assert computed.visuals
    assert any(
        visual.kind in {"stacked_bar_chart", "percent_stacked_bar", "grouped_bar_chart", "heatmap_table", "matrix_table", "horizontal_bar"}
        and visual.validation_status == "validated"
        for visual in computed.visuals
    )
