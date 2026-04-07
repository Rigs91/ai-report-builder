from __future__ import annotations

from app.models.contracts import (
    AiRuntimeMetadata,
    AuditMethodologySummary,
    CleanedDatasetVersion,
    ComputedReportData,
    DataQualityRepairPlan,
    DatasetProfile,
    EvaluationResults,
    IntentBrief,
    ReportContract,
    ReportBrief,
    ReportGenerationRun,
    ReportIntent,
    ReadinessDecision,
    ReportQualityCheck,
    RepairExecutionReceipt,
    RefinementRecord,
    ReportPlan,
    ReportStoryboard,
    RenderedReport,
    ResidualRiskSummary,
    SemanticPack,
    SemanticModel,
    TransformationLogEntry,
    WorkingLayerSummary,
)


def build_methodology_summary(
    session_id: str,
    raw_dataset_path: str | None,
    cleaned_dataset: CleanedDatasetVersion | None,
    profile: DatasetProfile | None,
    transformation_log: list[TransformationLogEntry],
    repair_plan: DataQualityRepairPlan | None,
    repair_execution_receipt: RepairExecutionReceipt | None,
    working_layer_summary: WorkingLayerSummary | None,
    residual_risk_summary: ResidualRiskSummary | None,
    modeling_readiness: ReadinessDecision | None,
    semantic_pack: SemanticPack | None,
    semantic_model: SemanticModel | None,
    report_contract: ReportContract | None = None,
    report_intent: ReportIntent | None = None,
    report_storyboard: ReportStoryboard | None = None,
    intent_brief: IntentBrief | None = None,
    refinement_history: list[RefinementRecord] | None = None,
    evaluation_results: EvaluationResults | None = None,
    report_plan: ReportPlan | None = None,
    report_brief: ReportBrief | None = None,
    report_generation_run: ReportGenerationRun | None = None,
    computed_report_data: ComputedReportData | None = None,
    rendered_report: RenderedReport | None = None,
    report_quality_check: ReportQualityCheck | None = None,
    ai_runtime_metadata: AiRuntimeMetadata | None = None,
) -> AuditMethodologySummary:
    lineage_summary: list[str] = []
    profile_highlights: list[str] = []
    repair_summary: list[str] = []
    semantic_confidence_notes: list[str] = []
    intent_summary: list[str] = []
    report_contract_summary: list[str] = []
    report_storyboard_summary: list[str] = []
    report_plan_summary: list[str] = []
    refinement_summary: list[str] = []
    refinement_history_items: list[str] = []
    export_summary: list[str] = []
    evaluation_summary: list[str] = []
    report_qc_summary: list[str] = []
    semantic_pack_summary: list[str] = []
    semantic_pack_validation_summary: list[str] = []
    metric_definitions: list[str] = []
    formula_drilldown: list[str] = []
    render_highlights: list[str] = []
    caveats: list[str] = []
    launcher_selection = ai_runtime_metadata.launcher_selection if ai_runtime_metadata else None
    selection_source = ai_runtime_metadata.selection_source if ai_runtime_metadata else None
    desired_module_provider_map = dict(ai_runtime_metadata.desired_module_provider_map) if ai_runtime_metadata else {}
    desired_module_model_map = dict(ai_runtime_metadata.desired_module_model_map) if ai_runtime_metadata else {}
    module_provider_map = dict(ai_runtime_metadata.module_provider_map) if ai_runtime_metadata else {}
    module_model_map = dict(ai_runtime_metadata.module_model_map) if ai_runtime_metadata else {}
    module_fallback_reason_map = dict(ai_runtime_metadata.module_fallback_reason_map) if ai_runtime_metadata else {}
    module_fallback_confirmed_map = dict(ai_runtime_metadata.module_fallback_confirmed_map) if ai_runtime_metadata else {}
    module_retry_hint_map = dict(ai_runtime_metadata.module_retry_hint_map) if ai_runtime_metadata else {}
    actual_usage_by_module = list(ai_runtime_metadata.actual_usage_by_module) if ai_runtime_metadata else []
    actual_estimated_cost = ai_runtime_metadata.actual_estimated_cost if ai_runtime_metadata else None
    cost_notes = list(ai_runtime_metadata.cost_notes) if ai_runtime_metadata else []
    refinement_history = refinement_history or []
    brief_reviewer_summary = list(report_brief.reviewer_summary) if report_brief else []

    lineage_summary = [
        f"Raw dataset preserved at: {raw_dataset_path or 'not available'}.",
        f"Cleaned working layer: {cleaned_dataset.cleaned_path if cleaned_dataset else 'pending repair approval'}.",
    ]

    if profile:
        profile_highlights = [
            f"{profile.row_count} rows across {profile.column_count} columns.",
            f"Analysis lens: {profile.preferred_domain.replace('_', ' ')}.",
            *(
                [f"Resolved domain: {profile.resolved_domain.replace('_', ' ')} ({profile.domain_resolution_confidence or 'unknown'} confidence)."]
                if profile.resolved_domain
                else []
            ),
            *(
                [f"Resolved entity: {profile.resolved_entity.replace('_', ' ')}."]
                if profile.resolved_entity
                else []
            ),
            f"Readiness: {profile.readiness_decision.status.replace('_', ' ')}.",
            f"Extract family: {profile.extract_family.replace('_', ' ')}.",
            f"Row meaning: {profile.row_meaning}.",
            f"Detected grain: {profile.grain_guess}.",
            *( [f"Selected sheet: {profile.ingestion_audit.selected_sheet}."] if profile.ingestion_audit.selected_sheet else [] ),
            *(
                [
                    f"Supporting sheets kept as trust context: {', '.join(profile.ingestion_audit.supporting_sheets[:4])}."
                ]
                if profile.ingestion_audit.supporting_sheets
                else []
            ),
            *profile.confidence_summary.inferred_hypotheses[:1],
        ]
        if profile.ingestion_audit.selected_sheet:
            lineage_summary.append(f"Workbook sheet used for profiling: {profile.ingestion_audit.selected_sheet}.")
        if profile.ingestion_audit.supporting_sheets:
            lineage_summary.append(
                f"Supporting workbook context carried forward from: {', '.join(profile.ingestion_audit.supporting_sheets[:4])}."
            )
        if profile.domain_resolution_summary:
            lineage_summary.append(profile.domain_resolution_summary)
        caveats.extend(profile.readiness_decision.reasons[:3])

    if transformation_log:
        repair_summary = [f"{entry.kind}: {entry.description}" for entry in transformation_log if entry.approved]

    if repair_execution_receipt:
        repair_summary.extend(repair_execution_receipt.summary[:2])
        if repair_execution_receipt.entries:
            repair_summary.extend(
                [
                    f"{entry.description}: {entry.rows_changed} rows changed."
                    for entry in repair_execution_receipt.entries
                    if entry.status == "applied"
                ][:3]
            )
    if repair_plan and repair_plan.strategy_provider:
        module_provider_map["module2"] = repair_plan.strategy_provider
    if repair_plan and repair_plan.strategy_model:
        module_model_map["module2"] = repair_plan.strategy_model
    if repair_plan and repair_plan.preferred_strategy_provider:
        desired_module_provider_map["module2"] = repair_plan.preferred_strategy_provider
    if repair_plan and repair_plan.preferred_strategy_model:
        desired_module_model_map["module2"] = repair_plan.preferred_strategy_model
    if repair_plan and repair_plan.strategy_fallback_reason:
        module_fallback_reason_map["module2"] = repair_plan.strategy_fallback_reason
    if repair_plan and repair_plan.strategy_retry_hint:
        module_retry_hint_map["module2"] = repair_plan.strategy_retry_hint

    if working_layer_summary:
        lineage_summary.extend(working_layer_summary.summary[:2])
        repair_summary.extend(
            [
                f"Modeling-safe fields: {len(working_layer_summary.modeling_safe_fields)}.",
                f"Restricted fields: {len(working_layer_summary.restricted_fields)}.",
                f"Excluded fields: {len(working_layer_summary.excluded_fields)}.",
            ]
        )
        usability_notes = [
            f"{field.name}: {field.classification.replace('_', ' ')}."
            for field in working_layer_summary.fields
            if field.usability_decision is not None
        ]
        if usability_notes:
            repair_summary.extend(usability_notes[:4])
        caveats.extend(
            [
                f"Working layer restricted fields: {', '.join(working_layer_summary.restricted_fields[:4])}."
                if working_layer_summary.restricted_fields
                else "Working layer currently has no restricted fields."
            ]
        )

    if semantic_pack:
        semantic_pack_summary = [
            f"Semantic pack attached: {semantic_pack.workbook_name}.",
            f"Workbook version: {semantic_pack.workbook_version}.",
            f"Governed catalog counts: {len(semantic_pack.field_definitions)} fields, {len(semantic_pack.semantic_objects)} objects, {len(semantic_pack.governed_kpis)} KPIs, {len(semantic_pack.nlq_examples)} NLQ examples.",
            *(
                [f"Workbook notes include: {', '.join(list(semantic_pack.workbook_notes)[:4])}."]
                if semantic_pack.workbook_notes
                else []
            ),
        ]
        semantic_pack_validation_summary = [
            f"{item.severity.upper()}: {item.message}"
            for item in semantic_pack.validation_issues[:8]
        ]

    if residual_risk_summary:
        caveats.extend(residual_risk_summary.summary[:2])

    if modeling_readiness:
        repair_summary.append(f"Working layer readiness: {modeling_readiness.status.replace('_', ' ')}.")

    if semantic_model:
        semantic_confidence_notes = [
            f"{len(semantic_model.measures)} measures, {len(semantic_model.dimensions)} dimensions, {len(semantic_model.time_fields)} time fields inferred.",
            *semantic_model.assumptions[:2],
        ]

    if intent_brief:
        intent_summary = [
            f"Audience: {intent_brief.audience}.",
            f"Analysis type: {intent_brief.analysis_type}.",
            f"Recommended report archetypes: {', '.join(intent_brief.recommended_archetypes)}.",
        ]
    elif report_intent:
        intent_summary = [
            f"Audience: {report_intent.audience}.",
            f"Analysis type: {report_intent.analysis_type}.",
            f"Decision summary: {report_intent.decision_summary}.",
        ]
        if report_intent.strategy_provider:
            module_provider_map["module3"] = report_intent.strategy_provider
        if report_intent.strategy_model:
            module_model_map["module3"] = report_intent.strategy_model
        if report_intent.preferred_strategy_provider:
            desired_module_provider_map["module3"] = report_intent.preferred_strategy_provider
        if report_intent.preferred_strategy_model:
            desired_module_model_map["module3"] = report_intent.preferred_strategy_model
        if report_intent.strategy_fallback_reason:
            module_fallback_reason_map["module3"] = report_intent.strategy_fallback_reason
        if report_intent.strategy_retry_hint:
            module_retry_hint_map["module3"] = report_intent.strategy_retry_hint

    if report_contract:
        report_contract_summary = [
            f"Status: {report_contract.status.replace('_', ' ')}.",
            f"Archetype: {report_contract.recommended_archetype}.",
            (
                f"Primary KPI: {report_contract.primary_metric_id or report_contract.primary_measure or 'not selected'}."
                if report_contract.primary_metric_kind == "derived"
                else f"Primary measure: {report_contract.primary_measure or 'not selected'}."
            ),
            f"Primary dimension: {report_contract.primary_dimension or 'not selected'}.",
            f"Primary time field: {report_contract.primary_time_field or 'not selected'}.",
        ]
        caveats.extend(report_contract.caveats[:2])
        if report_contract.strategy_provider:
            module_provider_map["module3"] = report_contract.strategy_provider
        if report_contract.strategy_model:
            module_model_map["module3"] = report_contract.strategy_model
        if report_contract.preferred_strategy_provider:
            desired_module_provider_map["module3"] = report_contract.preferred_strategy_provider
        if report_contract.preferred_strategy_model:
            desired_module_model_map["module3"] = report_contract.preferred_strategy_model
        if report_contract.strategy_fallback_reason:
            module_fallback_reason_map["module3"] = report_contract.strategy_fallback_reason
        if report_contract.strategy_retry_hint:
            module_retry_hint_map["module3"] = report_contract.strategy_retry_hint

    if report_storyboard:
        report_storyboard_summary = [
            f"Storyboard status: {report_storyboard.status.replace('_', ' ')}.",
            f"Storyboard sections: {len(report_storyboard.blocks)}.",
            f"Story title: {report_storyboard.story_title}.",
            *[
                f"{block.title}: {block.question_answered} ({block.recommended_visual})."
                for block in report_storyboard.blocks[:3]
            ],
        ]
        caveats.extend(report_storyboard.caveats[:2])

    if report_plan:
        report_plan_summary = [
            f"Chosen archetype: {report_plan.archetype}.",
            (
                f"Primary KPI: {report_plan.primary_metric_id or report_plan.primary_measure or 'record count fallback'}."
                if report_plan.primary_metric_kind == "derived"
                else f"Primary measure: {report_plan.primary_measure or 'record count fallback'}."
            ),
            f"Primary dimension: {report_plan.primary_dimension or 'not available'}.",
            f"Report sections: {len(report_plan.sections)}.",
        ]
        if report_plan.fallback_reason:
            caveats.append(report_plan.fallback_reason)

    if computed_report_data:
        metric_definitions = [
            " | ".join(
                filter(
                    None,
                    [
                        metric.name,
                        metric.formula or metric.aggregation or "deterministic calculation",
                        f"unit: {metric.unit}" if metric.unit else None,
                    ],
                )
            )
            for metric in computed_report_data.metrics
        ]
        formula_drilldown = [
            " | ".join(
                filter(
                    None,
                    [
                        metric.name,
                        f"formula: {metric.formula or metric.aggregation or 'deterministic calculation'}",
                        f"sources: {', '.join(metric.source_fields) if metric.source_fields else 'working-layer fields'}",
                        f"metric kind: {metric.metric_kind}",
                        f"excluded rows: {metric.excluded_row_count}" if metric.excluded_row_count is not None else None,
                        f"grain: {metric.grain_note}" if metric.grain_note else None,
                    ],
                )
            )
            for metric in computed_report_data.metrics
        ]

    if refinement_history:
        refinement_summary = [
            f"{entry.scope}: {'recomputed' if entry.recomputed else 'wording-only'} - {entry.instruction}"
            for entry in refinement_history[-3:]
        ]
        refinement_history_items = [
            " | ".join(
                filter(
                    None,
                    [
                        f"{entry.scope}: {'recomputed' if entry.recomputed else 'wording-only'}",
                        entry.instruction,
                        entry.updated_prompt,
                    ],
                )
            )
            for entry in refinement_history
        ]

    if rendered_report:
        render_highlights = [
            f"Rendered archetype: {rendered_report.archetype or 'unknown'}.",
            f"Rendered blocks: {len(rendered_report.blocks)}.",
            f"Template variant: {rendered_report.template_variant or 'shared'}.",
        ]
        export_summary = [
            "Renderer uses the print-safe export surface shared with HTML/PDF generation."
            if rendered_report.export_ready
            else "Rendered output is still preview-only.",
            *[
                f"{artifact.format.upper()} export: {artifact.file_name} ({artifact.size_bytes or 0} bytes)."
                for artifact in rendered_report.export_artifacts
            ],
        ]
    if report_brief and report_brief.strategy_provider:
        module_provider_map["module4"] = report_brief.strategy_provider
    if report_brief and report_brief.strategy_model:
        module_model_map["module4"] = report_brief.strategy_model
    if report_brief and report_brief.preferred_strategy_provider:
        desired_module_provider_map["module4"] = report_brief.preferred_strategy_provider
    if report_brief and report_brief.preferred_strategy_model:
        desired_module_model_map["module4"] = report_brief.preferred_strategy_model
    if report_brief and report_brief.strategy_fallback_reason:
        module_fallback_reason_map["module4"] = report_brief.strategy_fallback_reason
    if report_brief and report_brief.strategy_retry_hint:
        module_retry_hint_map["module4"] = report_brief.strategy_retry_hint
    if report_brief:
        report_plan_summary.extend(
            [
                f"Report mode: {report_brief.report_mode}.",
                *(
                    [f"Executive thesis: {report_brief.executive_thesis}."] if report_brief.executive_thesis else []
                ),
                *(
                    [f"Operational summary: {report_brief.operational_summary[0]}."]
                    if report_brief.operational_summary
                    else []
                ),
                *(
                    [f"Analyst finding: {report_brief.analyst_findings[0]}."]
                    if report_brief.analyst_findings
                    else []
                ),
            ]
        )
        if report_brief.reviewer_pass_applied:
            refinement_summary.append(
                f"Module 4 reviewer pass focused on: {', '.join(report_brief.reviewer_focus[:3]) if report_brief.reviewer_focus else 'quality review'}."
            )
    if report_generation_run and report_generation_run.effective_provider:
        module_provider_map["module4"] = report_generation_run.effective_provider
    if report_generation_run and report_generation_run.effective_model:
        module_model_map["module4"] = report_generation_run.effective_model
    if report_generation_run and report_generation_run.preferred_provider:
        desired_module_provider_map["module4"] = report_generation_run.preferred_provider
    if report_generation_run and report_generation_run.preferred_model:
        desired_module_model_map["module4"] = report_generation_run.preferred_model
    if report_generation_run and report_generation_run.fallback_reason and "module4" not in module_fallback_reason_map:
        module_fallback_reason_map["module4"] = report_generation_run.fallback_reason
    if report_generation_run and report_generation_run.retry_hint and "module4" not in module_retry_hint_map:
        module_retry_hint_map["module4"] = report_generation_run.retry_hint
    if report_generation_run and report_generation_run.runtime_event:
        report_qc_summary.append(report_generation_run.runtime_event)
    if report_generation_run and report_generation_run.stale_reason:
        caveats.append(report_generation_run.stale_reason)

    if evaluation_results:
        evaluation_summary = [
            *evaluation_results.summary[:2],
            *[
                f"{outcome.case_id}: {'pass' if outcome.passed else 'warn'}."
                for outcome in evaluation_results.outcomes[:3]
            ],
        ]

    if report_quality_check:
        report_qc_summary = [
            f"QC verdict: {report_quality_check.verdict}.",
            f"QC score: {report_quality_check.score:.2f}.",
            *report_quality_check.open_issues[:3],
        ]
        if report_quality_check.auto_fixes_applied:
            report_qc_summary.extend(report_quality_check.auto_fixes_applied[:3])
        if report_quality_check.reviewer_pass_applied:
            report_qc_summary.append("Quality reviewer pass was applied.")
        if report_quality_check.reviewer_summary:
            report_qc_summary.extend(report_quality_check.reviewer_summary[:2])
        if brief_reviewer_summary:
            report_qc_summary.extend(brief_reviewer_summary[:2])

    if launcher_selection:
        cost_notes.insert(0, f"Launcher preset: {launcher_selection}.")
    if selection_source:
        cost_notes.append(f"Selection source: {selection_source}.")
    if actual_estimated_cost is not None:
        cost_notes.append(f"Estimated OpenAI spend so far: ${actual_estimated_cost:.4f}.")

    return AuditMethodologySummary(
        session_id=session_id,
        raw_dataset_path=raw_dataset_path,
        cleaned_dataset_path=cleaned_dataset.cleaned_path if cleaned_dataset else None,
        lineage_summary=lineage_summary,
        profile_highlights=profile_highlights,
        repair_summary=repair_summary,
        excluded_fields=cleaned_dataset.excluded_fields if cleaned_dataset else [],
        semantic_confidence_notes=semantic_confidence_notes,
        intent_summary=intent_summary,
        report_contract_summary=report_contract_summary,
        report_storyboard_summary=report_storyboard_summary,
        report_plan_summary=report_plan_summary,
        refinement_summary=refinement_summary,
        export_summary=export_summary,
        evaluation_summary=evaluation_summary,
        metric_definitions=metric_definitions,
        formula_drilldown=formula_drilldown,
        refinement_history=refinement_history_items,
        render_highlights=render_highlights,
        resolved_domain=profile.resolved_domain if profile else None,
        resolved_entity=profile.resolved_entity if profile else None,
        domain_resolution_summary=profile.domain_resolution_summary if profile else None,
        domain_resolution_reasons=list(profile.domain_resolution_reasons) if profile else [],
        qc_auto_fix_summary=list(report_quality_check.auto_fixes_applied[:6]) if report_quality_check else [],
        deterministic_boundary=[
            "Numeric results are produced by deterministic code paths.",
            "Module 3 uses an LLM to draft the report contract, then deterministic validation constrains the result.",
            "UI rendering remains template-owned and not model-authored.",
            "Repair proof comes from deterministic execution receipts, not model-authored claims.",
        ],
        caveats=caveats[:5],
        report_qc_summary=report_qc_summary,
        launcher_selection=launcher_selection,
        selection_source=selection_source,
        desired_module_provider_map=desired_module_provider_map,
        desired_module_model_map=desired_module_model_map,
        module_provider_map=module_provider_map,
        module_model_map=module_model_map,
        module_fallback_reason_map=module_fallback_reason_map,
        module_fallback_confirmed_map=module_fallback_confirmed_map,
        module_retry_hint_map=module_retry_hint_map,
        actual_usage_by_module=actual_usage_by_module,
        actual_estimated_cost=actual_estimated_cost,
        cost_notes=cost_notes[:8],
        semantic_pack_summary=semantic_pack_summary,
        semantic_pack_validation_summary=semantic_pack_validation_summary,
    )
