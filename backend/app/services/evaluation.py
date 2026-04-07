from __future__ import annotations

import json
import shutil

from app.config import AppSettings
from app.models.contracts import EvaluationOutcome, EvaluationResults
from app.services import (
    demo_datasets,
    deterministic_compute,
    intent,
    methodology,
    profiling,
    repair,
    report_contract_planner,
    report_export,
    report_planning,
    report_quality,
    report_rendering,
    report_writer,
    semantic,
)


PROMPT_BY_DATASET = {
    "messy_operations": "Monitor SLA risk, incident backlog, and open-ticket pressure for leadership this week.",
    "finance_variance": "Summarize budget variance and forecast risk for executive review.",
    "clean_sales": "Summarize the strongest regions and the current sales trend for leadership.",
    "messy_healthcare_utilization": "Identify utilization hotspots and operational follow-up needs.",
    "survey_comments": "Summarize sentiment patterns and follow-up risk for the operations lead.",
    "broken_schema": "Diagnose the safest usable metrics and the most important data quality risks.",
}


def _load_manifest(settings: AppSettings, dataset_id: str) -> dict:
    manifest_path = settings.root_dir / "fixtures" / "golden-datasets" / dataset_id / "manifest.json"
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def _pdf_runtime_available(settings: AppSettings) -> bool:
    return bool(
        shutil.which("node")
        and (settings.root_dir / "frontend" / "node_modules" / "playwright").exists()
    )


def _report_contract_request(
    *,
    session_id: str,
    prompt: str,
    profile,
    semantic_model,
    repair_result,
) -> report_contract_planner.ReportContractPlannerRequest:
    safe_fields = list(repair_result.working_layer_summary.modeling_safe_fields)
    request = report_contract_planner.ReportContractPlannerRequest(
        session_id=session_id,
        dataset_name=profile.dataset_name,
        preferred_domain=profile.preferred_domain,
        resolved_domain=profile.resolved_domain,
        resolved_entity=profile.resolved_entity,
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=profile.auto_lens_applied,
        extract_family=profile.extract_family,
        row_meaning=profile.row_meaning,
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=repair_result.working_layer_summary.summary[:6],
        residual_risk_summary=repair_result.residual_risk_summary.summary[:4],
        safe_fields=safe_fields,
        restricted_fields=list(repair_result.working_layer_summary.restricted_fields),
        protected_fields=list(repair_result.working_layer_summary.protected_fields),
        candidate_measures=list(
            dict.fromkeys(
                [
                    report_contract_planner.ROW_COUNT_MEASURE,
                    *[field.name for field in semantic_model.measures if field.name in safe_fields],
                ]
            )
        ),
        candidate_dimensions=[
            field.name
            for field in semantic_model.dimensions
            if field.name in safe_fields and field.role in {"dimension", "text"}
        ],
        candidate_time_fields=[field.name for field in semantic_model.time_fields if field.name in safe_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=[],
        prompt=prompt,
    )
    return request.model_copy(
        update={
            "supported_archetypes": report_contract_planner._supported_archetypes_for_request(request),
        }
    )


def run_fixture_eval_suite(settings: AppSettings, dataset_ids: list[str] | None = None) -> EvaluationResults:
    outcomes: list[EvaluationOutcome] = []
    pdf_supported = _pdf_runtime_available(settings)
    requested_ids = {item.strip() for item in (dataset_ids or []) if item and item.strip()}
    datasets = [
        dataset
        for dataset in demo_datasets.list_demo_datasets(settings)
        if not requested_ids or dataset.dataset_id in requested_ids
    ]
    for dataset in datasets:
        manifest = _load_manifest(settings, dataset.dataset_id)
        source_path = settings.root_dir / "fixtures" / "golden-datasets" / dataset.dataset_id / dataset.primary_file
        prompt = PROMPT_BY_DATASET.get(dataset.dataset_id, f"Summarize {dataset.title} for leadership review.")
        notes: list[str] = []
        passed = False
        try:
            loaded = profiling.load_dataset(source_path)
            profile = profiling.build_profile(dataset.dataset_id, loaded)
            repair_plan = repair.build_repair_plan(profile, loaded.dataframe)
            approved_action_ids = [
                action.action_id for action in repair_plan.actions if action.recommended or action.kind == "trim_whitespace"
            ]
            repair_result = repair.apply_repairs(
                loaded.dataframe,
                repair_plan,
                approved_action_ids,
                profile,
            )
            cleaned_frame = repair_result.cleaned_frame
            excluded_fields = repair_result.excluded_fields
            if excluded_fields:
                cleaned_profile = profiling.build_profile(
                    dataset.dataset_id,
                    profiling.LoadedDataset(
                        name=loaded.name,
                        path=loaded.path,
                        dataframe=cleaned_frame,
                        file_type=loaded.file_type,
                        selected_sheet=loaded.selected_sheet,
                        parse_warnings=list(loaded.parse_warnings),
                    ),
                )
            else:
                cleaned_profile = profile
            semantic_model = semantic.build_semantic_model(cleaned_profile, cleaned_frame)
            brief = intent.build_intent_brief(
                dataset.dataset_id,
                prompt,
                semantic_model,
            )
            planner_request = _report_contract_request(
                session_id=dataset.dataset_id,
                prompt=prompt,
                profile=cleaned_profile,
                semantic_model=semantic_model,
                repair_result=repair_result,
            )
            planner = report_contract_planner.create_report_contract_planner_provider()
            draft = planner.draft_report_contract(planner_request)
            report_contract = report_contract_planner.build_report_contract(request=planner_request, draft=draft)
            report_contract = report_contract_planner.validate_confirmed_report_contract(
                report_contract,
                request=planner_request,
            )
            report_intent = report_contract_planner.build_report_intent(report_contract)
            report_storyboard = report_contract_planner.build_report_storyboard(report_contract)
            plan = report_planning.build_report_plan(
                session_id=dataset.dataset_id,
                profile=cleaned_profile,
                semantic_model=semantic_model,
                report_contract=report_contract,
                methodology_summary=None,
            )
            computed = deterministic_compute.build_report_data(
                session_id=dataset.dataset_id,
                dataframe=cleaned_frame,
                profile=cleaned_profile,
                semantic_model=semantic_model,
                intent_brief=brief,
                report_plan=plan,
            )
            brief_artifact = report_writer.build_report_brief(
                session_id=dataset.dataset_id,
                report_intent=report_intent,
                report_storyboard=report_storyboard,
                report_plan=plan,
                computed_report_data=computed,
            )
            rendered = report_rendering.build_rendered_report(
                session_id=dataset.dataset_id,
                profile=cleaned_profile,
                report_brief=brief_artifact,
                report_intent=report_intent,
                report_storyboard=report_storyboard,
                report_contract=report_contract,
                report_plan=plan,
                computed_report_data=computed,
            )
            quality_check = report_quality.build_report_quality_check(
                session_id=dataset.dataset_id,
                semantic_model=semantic_model,
                report_plan=plan,
                computed_report_data=computed,
                report_brief=brief_artifact,
                rendered_report=rendered,
                report_intent=report_intent,
                report_storyboard=report_storyboard,
                report_contract=report_contract,
            )
            methodology_summary = methodology.build_methodology_summary(
                session_id=dataset.dataset_id,
                raw_dataset_path=str(source_path),
                cleaned_dataset=None,
                profile=cleaned_profile,
                transformation_log=repair_result.transformation_log,
                repair_plan=repair_plan,
                repair_execution_receipt=repair_result.execution_receipt,
                working_layer_summary=repair_result.working_layer_summary,
                residual_risk_summary=repair_result.residual_risk_summary,
                modeling_readiness=repair_result.modeling_readiness,
                semantic_pack=None,
                semantic_model=semantic_model,
                report_contract=report_contract,
                report_intent=report_intent,
                report_storyboard=report_storyboard,
                intent_brief=brief,
                refinement_history=[],
                evaluation_results=None,
                report_plan=plan,
                report_brief=brief_artifact,
                computed_report_data=computed,
                rendered_report=rendered,
            )
            html_artifact, _, export_issues = report_export.create_html_export(
                settings=settings,
                session_id=dataset.dataset_id,
                report_plan=plan,
                rendered_report=rendered,
                methodology=methodology_summary,
                refinements=[],
                intent_brief=brief,
            )
            pdf_checked = False
            pdf_ok = not pdf_supported
            if not export_issues and pdf_supported:
                pdf_checked = True
                try:
                    pdf_artifact = report_export.create_pdf_export(settings, dataset.dataset_id, html_artifact)
                    pdf_ok = pdf_artifact.file_path.endswith(".pdf")
                except ValueError as exc:
                    pdf_ok = False
                    export_issues.append(str(exc))
            passed = (
                plan.archetype in manifest.get("acceptable_report_archetypes", [plan.archetype])
                and html_artifact.size_bytes is not None
                and html_artifact.size_bytes > 0
                and len(export_issues) == 0
                and pdf_ok
            )
            notes = [
                f"Archetype: {plan.archetype}.",
                f"Primary metric: {report_contract.primary_metric_id or report_contract.primary_measure or 'n/a'}.",
                f"Question opportunities: {len(report_contract.suggested_questions)}.",
                f"QC verdict: {quality_check.verdict}.",
                f"QC score: {quality_check.score}.",
                f"QC open issues: {len(quality_check.open_issues)}.",
                f"HTML export: {html_artifact.file_name}.",
                f"Export issues: {len(export_issues)}.",
            ]
            if pdf_supported:
                notes.append(f"PDF export checked: {'yes' if pdf_checked else 'skipped'}.")
                notes.append(f"PDF export status: {'pass' if pdf_ok else 'fail'}.")
            else:
                notes.append("PDF export runtime unavailable in this environment.")
            notes.extend(export_issues[:2])
        except Exception as exc:  # pragma: no cover - acceptance harness fallback
            passed = False
            notes = [
                f"Fixture evaluation failed before export readiness checks: {exc}",
            ]
        outcomes.append(EvaluationOutcome(case_id=dataset.dataset_id, passed=passed, notes=notes))

    passed_count = sum(1 for outcome in outcomes if outcome.passed)
    return EvaluationResults(
        suite_name="fixture_report_runtime",
        outcomes=outcomes,
        summary=[
            f"{passed_count} of {len(outcomes)} fixture report cases passed.",
            "Suite validates planning, rendering, and export-surface readiness across the golden dataset pack.",
        ],
    )
