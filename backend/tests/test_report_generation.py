from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import polars as pl
import pytest
from fastapi.testclient import TestClient

from app.api import routes as api_routes
from app.config import get_settings
from app.main import app
from app.models.contracts import AiRuntimeMetadata, ModuleAiUsageSummary, ReportContract, ReportGenerationRun, StoryboardBlock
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


def test_report_follow_up_supports_report_dataset_actionable_revision_and_unsupported_outcomes(monkeypatch: pytest.MonkeyPatch) -> None:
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

    assert semantic_model.benchmark_policies
    assert any(policy.metric_key == "avg_time_to_provider" and policy.status == "available" for policy in semantic_model.benchmark_policies)
    assert "avg_time_to_provider" in semantic_model.concept_aliases
    assert any("healthcare-first" in note.lower() for note in semantic_model.supportability_notes)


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
    monkeypatch.setenv("LAUNCHER_MODULE2_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_MODULE2_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("LAUNCHER_MODULE3_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_MODULE3_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("LAUNCHER_MODULE4_PROVIDER", "openai")
    monkeypatch.setenv("LAUNCHER_MODULE4_MODEL", "gpt-5.4")
    monkeypatch.setenv("LAUNCHER_COST_NOTE", "Benchmark workbook estimate.")

    runtime = ai_runtime.launcher_runtime_from_env()

    assert runtime.launcher_selection == "recommended_quality_cost"
    assert runtime.selection_source == "launcher"
    assert runtime.module_provider_map["module4"] == "openai"
    assert runtime.module_model_map["module4"] == "gpt-5.4"
    assert runtime.cost_notes == ["Benchmark workbook estimate."]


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
    assert section.selected_visual in {"percent_stacked_bar", "stacked_bar_chart", "matrix_table"}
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

    assert contract.primary_metric_kind == "derived"
    assert contract.primary_metric_id == "avg_time_to_provider"
    assert any(metric.metric_id == "avg_time_to_provider" for section in computed.sections for metric in section.metrics)
    assert any(
        visual.kind in {"horizontal_bar", "grouped_bar_chart", "heatmap_table", "box_plot", "lollipop_chart"}
        and visual.validation_status == "validated"
        for visual in computed.visuals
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

    assert contract.status in {"draft", "needs_input", "confirmed"}
    assert contract.primary_measure != "record_count"
    assert computed.visuals
    assert any(
        visual.kind in {"waterfall_chart", "grouped_bar_chart", "horizontal_bar", "treemap", "heatmap_table", "matrix_table"}
        and visual.validation_status == "validated"
        for visual in computed.visuals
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
