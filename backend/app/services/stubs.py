from __future__ import annotations

from app.models.contracts import (
    ComputedReportData,
    EvaluationResults,
    ModelCapabilityManifest,
    ProviderConfig,
    ReportPlan,
    RenderedReport,
)


def default_provider_configs() -> list[ProviderConfig]:
    return [
        ProviderConfig(provider_name="openai", enabled=False, models=[]),
        ProviderConfig(provider_name="ollama", enabled=False, models=[]),
        ProviderConfig(provider_name="openai_compatible", enabled=False, models=[]),
        ProviderConfig(provider_name="gemini", enabled=False, models=[]),
    ]


def default_capability_manifest() -> ModelCapabilityManifest:
    return ModelCapabilityManifest(
        routing_rules=[
            {"task_name": "dataset_analysis", "provider_order": ["openai", "openai_compatible", "gemini"]},
            {"task_name": "repair_strategy", "provider_order": ["openai", "ollama"]},
            {"task_name": "semantic_modeling", "provider_order": ["openai", "openai_compatible", "gemini"]},
            {"task_name": "report_planning", "provider_order": ["openai", "openai_compatible", "gemini"]},
        ]
    )


def stub_report_plan(session_id: str) -> ReportPlan:
    return ReportPlan(
        session_id=session_id,
        archetype="Executive Summary",
        sections=[],
        narrative_goals=["Stub only for phase-ready schema coverage."],
    )


def stub_computed_report_data(session_id: str) -> ComputedReportData:
    return ComputedReportData(session_id=session_id, caveats=["Not implemented in Phase 1."])


def stub_rendered_report(session_id: str) -> RenderedReport:
    return RenderedReport(
        session_id=session_id,
        title_text="Phase-ready rendered report stub",
        subtitle="Renderer implementation begins in the next tranche.",
    )


def stub_evaluation_results() -> EvaluationResults:
    return EvaluationResults(suite_name="admission_harness_stub", summary=["Evaluation harness defined; runtime evals pending."])
