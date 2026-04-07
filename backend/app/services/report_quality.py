from __future__ import annotations

import re

from app.models.contracts import (
    ComputedReportData,
    QualityCheckVerdict,
    RenderedReport,
    ReportBrief,
    ReportContract,
    ReportIntent,
    ReportPlan,
    ReportQualityCheck,
    ReportQualityCheckItem,
    ReportStoryboard,
    SemanticModel,
)
from app.services.ai_runtime import acceptance_seed
from app.services import report_visual_registry

TABLE_VISUAL_KINDS = {"standard_table", "matrix_table", "heatmap_table", "table", "hierarchical_table", "ranked_table"}
TREND_VISUAL_KINDS = {
    "line_chart",
    "multi_line_chart",
    "area_chart",
    "stacked_area_chart",
    "sparkline",
    "rolling_average_chart",
    "run_chart",
    "calendar_heatmap",
    "kpi_trend",
}
DISTRIBUTION_VISUAL_KINDS = {
    "horizontal_bar",
    "bar_chart",
    "grouped_bar_chart",
    "stacked_bar_chart",
    "percent_stacked_bar",
    "lollipop_chart",
    "dot_plot",
    "donut_chart",
    "ranked_table",
    "standard_table",
    "matrix_table",
    "heatmap_table",
}


def _normalize(value: str | None) -> str:
    return " ".join((value or "").lower().split())


def _prompt_tokens(value: str | None) -> set[str]:
    return {token for token in re.split(r"[^a-z0-9]+", _normalize(value)) if token}


QUESTION_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "show",
    "what",
    "which",
    "how",
    "are",
    "is",
    "this",
    "that",
    "from",
    "into",
    "about",
    "each",
    "their",
    "your",
    "report",
    "overview",
    "analysis",
}


def _meaningful_prompt_tokens(value: str | None) -> set[str]:
    return {
        token
        for token in _prompt_tokens(value)
        if len(token) > 2 and token not in QUESTION_STOPWORDS
    }


def _semantic_field_map(semantic_model: SemanticModel) -> dict[str, object]:
    fields: dict[str, object] = {}
    for field in [*semantic_model.measures, *semantic_model.dimensions, *semantic_model.time_fields]:
        fields[field.name] = field
    return fields


def _quality_item(
    *,
    check_id: str,
    verdict: QualityCheckVerdict,
    title: str,
    summary: str,
    detail: str | None = None,
    section_id: str | None = None,
    fix_suggestion: str | None = None,
    auto_fixable: bool = False,
    fix_scope: str | None = None,
) -> ReportQualityCheckItem:
    return ReportQualityCheckItem(
        check_id=check_id,
        verdict=verdict,
        title=title,
        summary=summary,
        detail=detail,
        section_id=section_id,
        fix_suggestion=fix_suggestion,
        auto_fixable=auto_fixable,
        fix_scope=fix_scope,
    )


def _fixture_writer_warning_enabled() -> bool:
    return acceptance_seed() is None


def _section_has_supported_visual(section, allowed_kinds: set[str]) -> bool:
    return any(
        report_visual_registry.normalize_visual_kind(visual.kind) in allowed_kinds
        and visual.validation_status not in {"failed", "unsupported"}
        for visual in section.visuals
        if visual.kind not in TABLE_VISUAL_KINDS
    )


def _section_brief_map(report_brief: ReportBrief | None) -> dict[str, object]:
    return {section.section_id: section for section in (report_brief.sections if report_brief else [])}


def _report_surface_text(rendered_report: RenderedReport | None) -> list[str]:
    if rendered_report is None:
        return []
    values = [rendered_report.title_text, rendered_report.subtitle]
    for block in rendered_report.blocks:
        body = block.body
        for key in ("question", "decision_summary", "executive_thesis", "why_this_section_exists"):
            if isinstance(body.get(key), str):
                values.append(str(body[key]))
        for key in ("paragraphs", "insights", "items"):
            payload = body.get(key)
            if isinstance(payload, list):
                values.extend(str(item) for item in payload if isinstance(item, (str, int, float)))
    return [item for item in values if item]


def _metric_uses_count_only(metric_name: str | None, source_fields: list[str] | None, aggregation: str | None) -> bool:
    normalized_name = _normalize(metric_name)
    if aggregation == "count":
        return True
    if normalized_name in {"record count", "comparison count", "count"}:
        return True
    return any(_normalize(field) == "record_count" for field in (source_fields or []))


def _question_mentions_charge_or_cost_concept(question: str | None) -> bool:
    normalized_question = _normalize(question)
    if not normalized_question:
        return False
    normalized_question = re.sub(r"\bcost centers?\b", " ", normalized_question)
    question_tokens = _prompt_tokens(normalized_question)
    return bool(question_tokens & {"charge", "charges", "cost", "costs"})


def _metric_reflects_charge_or_cost(metric) -> bool:
    charge_cost_terms = ("charge", "cost", "amount", "budget", "forecast", "spend", "expense")
    normalized_name = _normalize(getattr(metric, "name", None))
    if any(term in normalized_name for term in charge_cost_terms):
        return True
    return any(
        any(term in _normalize(field) for term in charge_cost_terms)
        for field in (getattr(metric, "source_fields", None) or [])
    )


def _metric_identity(metric) -> str:
    metric_key = getattr(metric, "metric_key", None)
    if metric_key:
        return str(metric_key)
    metric_id = getattr(metric, "metric_id", None)
    if metric_id:
        return f"derived:{metric_id}"
    source_fields = list(getattr(metric, "source_fields", []) or [])
    source_field = source_fields[0] if source_fields else None
    aggregation = getattr(metric, "aggregation", None)
    if source_field:
        return f"raw:{source_field}:{aggregation or 'count'}"
    return _normalize(getattr(metric, "name", "") or "unknown")


def _visual_has_signal(section) -> bool:
    primary_visual = next((visual for visual in section.visuals if visual.kind not in TABLE_VISUAL_KINDS), None)
    if primary_visual is None:
        return bool(section.evidence_rows)
    rows = list(primary_visual.rows or [])
    if not rows:
        return False
    if len(rows) == 1 and primary_visual.kind not in {"kpi_row", "kpi_card", "multi_kpi_panel", "kpi_variance", "progress_bar", "traffic_light", "bullet_chart", "kpi_trend"}:
        numeric_values = [
            float(value)
            for value in rows[0].values()
            if isinstance(value, (int, float))
        ]
        return any(value != 0 for value in numeric_values)
    return True


def _section_focus_tokens(section, brief_section) -> set[str]:
    return _meaningful_prompt_tokens(
        " ".join(
            filter(
                None,
                [
                    section.title,
                    section.question_answered,
                    section.why_this_section_exists,
                    " ".join(brief_section.metric_focus) if brief_section else None,
                    " ".join(brief_section.insight_claims) if brief_section else None,
                ],
            )
        )
    )


def _has_internal_noise(values: list[str]) -> bool:
    patterns = [
        r"[A-Za-z]:\\",
        r"\boutput/",
        r"\brenderer-owned\b",
        r"\bmethodology\b",
        r"\breport blueprint\b",
        r"\bfilesystem\b",
    ]
    lowered = "\n".join(_normalize(value) for value in values)
    return any(re.search(pattern, lowered, flags=re.IGNORECASE) for pattern in patterns)


def _filler_findings(values: list[str]) -> list[str]:
    findings: list[str] = []
    normalized = [_normalize(value) for value in values if _normalize(value)]
    filler_patterns = [
        r"\bthe strongest visible segment is\b",
        r"\bfor this section\b",
        r"^[a-z0-9 _-]+ is [0-9,.:% ]+ for this section\.?$",
    ]
    for item in normalized:
        if any(re.search(pattern, item) for pattern in filler_patterns):
            findings.append(f"Low-value filler narrative detected: '{item}'.")
            break
    short_counts: dict[str, int] = {}
    for item in normalized:
        if len(item.split()) <= 8:
            short_counts[item] = short_counts.get(item, 0) + 1
    if any(count >= 3 for count in short_counts.values()):
        findings.append("Repeated short narrative lines were detected in the report surface.")
    return findings


def _has_meaningful_text(value: str | None) -> bool:
    return bool(_normalize(value))


def _has_meaningful_text_list(values: list[str]) -> bool:
    return any(_has_meaningful_text(value) for value in values)


def build_report_quality_check(
    *,
    session_id: str,
    semantic_model: SemanticModel,
    report_plan: ReportPlan,
    computed_report_data: ComputedReportData,
    report_brief: ReportBrief | None = None,
    rendered_report: RenderedReport | None = None,
    report_intent: ReportIntent | None = None,
    report_storyboard: ReportStoryboard | None = None,
    report_contract: ReportContract | None = None,
) -> ReportQualityCheck:
    checks: list[ReportQualityCheckItem] = []
    field_map = _semantic_field_map(semantic_model)
    brief_by_section = _section_brief_map(report_brief)
    question = _normalize(
        report_intent.operator_question
        if report_intent is not None
        else report_contract.business_question
        if report_contract is not None
        else report_plan.story_subtitle
    )
    question_tokens = _meaningful_prompt_tokens(question)

    report_section_ids = {section.section_id for section in report_plan.sections if section.surface == "report"}
    rendered_sections = [section for section in computed_report_data.sections if section.section_id in report_section_ids]

    hero_metric_counts: dict[str, int] = {}
    for metric in computed_report_data.metrics:
        identity = _metric_identity(metric)
        hero_metric_counts[identity] = hero_metric_counts.get(identity, 0) + 1
    duplicate_hero_metrics = [identity for identity, count in hero_metric_counts.items() if count > 1]
    if duplicate_hero_metrics:
        checks.append(
            _quality_item(
                check_id="duplicate_hero_kpis",
                verdict="fail",
                title="Duplicate hero KPIs were surfaced",
                summary="The executive KPI row repeated the same semantic metric more than once.",
                detail=", ".join(duplicate_hero_metrics[:3]),
                fix_suggestion="Deduplicate hero metrics by semantic identity before rendering or export.",
            )
        )

    if report_brief is not None:
        if report_brief.strategy_provider in {"deterministic", "deterministic-fallback"}:
            checks.append(
                _quality_item(
                    check_id="narrative_writer_degraded",
                    verdict="fail",
                    title="Degraded report writer mode is active",
                    summary="The report fell back to a deterministic writer path, so the executive narrative is not reliable enough for export.",
                    detail="Module 4 should use a live writer provider for production-quality report language.",
                    fix_suggestion="Restore the configured Module 4 provider and regenerate the report.",
                )
            )
        elif report_brief.strategy_provider == "fixture" and _fixture_writer_warning_enabled():
            checks.append(
                _quality_item(
                    check_id="narrative_writer_fixture",
                    verdict="warn",
                    title="Fixture report writer is active",
                    summary="The report was generated with the fixture writer path. It is acceptable for tests, but not representative of production-quality narration.",
                    fix_suggestion="Use the normal runtime provider before judging final report quality.",
                )
            )
        if report_plan.report_mode == "executive" and not (
            _has_meaningful_text(report_brief.executive_thesis)
            and _has_meaningful_text_list(report_brief.executive_summary)
            and _has_meaningful_text_list(report_brief.implications)
            and _has_meaningful_text_list(report_brief.recommended_actions)
            and _has_meaningful_text_list(report_brief.watchouts)
        ):
            checks.append(
                _quality_item(
                    check_id="brief-executive-mode-depth",
                    verdict="fail",
                    title="Executive brief is not rich enough",
                    summary="The executive brief is missing decision thesis, implications, recommended actions, or watchouts.",
                    fix_suggestion="Regenerate the brief with a stronger executive narrative contract.",
                    auto_fixable=True,
                    fix_scope="narrative",
                )
            )
        elif report_plan.report_mode == "operational" and not (
            _has_meaningful_text_list(report_brief.operational_summary)
            and _has_meaningful_text_list(report_brief.bottlenecks)
            and _has_meaningful_text_list(report_brief.key_changes)
            and _has_meaningful_text_list(report_brief.intervention_guidance)
        ):
            checks.append(
                _quality_item(
                    check_id="brief-operational-mode-depth",
                    verdict="fail",
                    title="Operational brief is not rich enough",
                    summary="The operational brief is missing status, bottlenecks, key changes, or intervention guidance.",
                    fix_suggestion="Regenerate the brief with stronger operational narrative detail.",
                    auto_fixable=True,
                    fix_scope="narrative",
                )
            )
        elif report_plan.report_mode == "analyst" and not (
            _has_meaningful_text_list(report_brief.analyst_findings)
            and _has_meaningful_text_list(report_brief.driver_hypotheses)
            and _has_meaningful_text_list(report_brief.next_questions)
        ):
            checks.append(
                _quality_item(
                    check_id="brief-analyst-mode-depth",
                    verdict="fail",
                    title="Analyst brief is not rich enough",
                    summary="The analyst brief is missing findings, driver hypotheses, or next questions.",
                    fix_suggestion="Regenerate the brief with a deeper analytical narrative contract.",
                    auto_fixable=True,
                    fix_scope="narrative",
                )
            )

    for section, computed_section in zip(report_plan.sections, computed_report_data.sections, strict=False):
        if section.section_id not in report_section_ids:
            continue
        brief_section = brief_by_section.get(section.section_id)
        if not computed_section.metrics:
            checks.append(
                _quality_item(
                    check_id=f"section-{section.section_id}-metrics",
                    verdict="fail",
                    title="Section has no metrics",
                    summary=f"Section '{section.title}' rendered without a deterministic metric payload.",
                    section_id=section.section_id,
                    fix_suggestion="Adjust the section metric or storyboard block before exporting.",
                )
            )
            continue

        primary_metric = computed_section.metrics[0]
        if primary_metric.semantic_validity == "invalid":
            checks.append(
                _quality_item(
                    check_id=f"metric-{section.section_id}-semantic",
                    verdict="fail",
                    title="Metric is semantically invalid",
                    summary=f"Section '{section.title}' used a metric that is not semantically valid for aggregation.",
                    detail=primary_metric.aggregation_reason,
                    section_id=section.section_id,
                    fix_suggestion="Swap the metric or split the secondary attribute into its own section.",
                )
            )
        elif primary_metric.semantic_validity == "warn":
            checks.append(
                _quality_item(
                    check_id=f"metric-{section.section_id}-restricted",
                    verdict="warn",
                    title="Metric uses a restricted field",
                    summary=f"Section '{section.title}' uses a restricted or distribution-style field and should be reviewed.",
                    detail=primary_metric.aggregation_reason,
                    section_id=section.section_id,
                    fix_suggestion="Confirm the aggregation or keep this section as explanatory context only.",
                )
            )

        source_field = primary_metric.source_fields[0] if primary_metric.source_fields else None
        semantic_field = field_map.get(source_field) if source_field else None
        if primary_metric.metric_kind != "derived" and semantic_field is not None:
            allowed_aggregations = list(getattr(semantic_field, "allowed_aggregations", []) or [])
            if primary_metric.aggregation and allowed_aggregations and primary_metric.aggregation not in allowed_aggregations:
                checks.append(
                    _quality_item(
                        check_id=f"metric-{section.section_id}-aggregation",
                        verdict="fail",
                        title="Aggregation is invalid for field",
                        summary=f"{source_field} cannot be safely aggregated with {primary_metric.aggregation}.",
                        detail=primary_metric.aggregation_reason,
                        section_id=section.section_id,
                        fix_suggestion="Use a semantically allowed aggregation or choose a different field.",
                    )
                )

        if question_tokens:
            section_tokens = _section_focus_tokens(section, brief_section)
            if not (question_tokens & section_tokens):
                checks.append(
                    _quality_item(
                        check_id=f"section-{section.section_id}-answers_storyboard_question",
                        verdict="warn",
                    title="Section relevance is weak",
                    summary=f"Section '{section.title}' does not clearly reflect the operator question.",
                    detail="The section title and rationale should share the main business concepts from the question.",
                    section_id=section.section_id,
                    fix_suggestion="Rename, split, or replace the section so it answers a recognizable part of the question.",
                    auto_fixable=True,
                    fix_scope="plan",
                )
            )

        primary_visual = next((visual for visual in section.visuals if visual.kind not in TABLE_VISUAL_KINDS), None)
        if report_plan.report_mode == "executive" and section.relevance_score < 0.45:
            checks.append(
                _quality_item(
                    check_id=f"section-{section.section_id}-executive-relevance",
                    verdict="fail",
                    title="Executive section relevance is too weak",
                    summary=f"Section '{section.title}' stayed on the executive surface without clearing the relevance threshold.",
                    detail=section.relevance_reason,
                    section_id=section.section_id,
                    fix_suggestion="Demote the section to Trust or replace it with a more question-matched analysis.",
                )
            )
        if primary_visual is not None:
            normalized_visual_kind = report_visual_registry.normalize_visual_kind(primary_visual.kind)
            if primary_visual.validation_status in {"fallback", "unsupported", "failed"}:
                checks.append(
                    _quality_item(
                        check_id=f"visual-{section.section_id}-validation",
                        verdict="warn" if primary_visual.validation_status == "fallback" else "fail",
                        title="Visual selection required downgrade or failed validation",
                        summary=f"Section '{section.title}' is using visual '{normalized_visual_kind}' with validation status '{primary_visual.validation_status}'.",
                        detail=" ".join(primary_visual.validation_notes[:3]) if primary_visual.validation_notes else None,
                        section_id=section.section_id,
                        fix_suggestion="Use a compatible registry-backed visual or regenerate the section with a validated visual shape.",
                        auto_fixable=True,
                        fix_scope="visual",
                    )
                )
            if normalized_visual_kind not in report_visual_registry.available_visual_kinds():
                checks.append(
                    _quality_item(
                        check_id=f"visual-{section.section_id}-registry",
                        verdict="fail",
                        title="Visual kind is outside the allowed registry",
                        summary=f"Section '{section.title}' selected unsupported visual kind '{normalized_visual_kind}'.",
                        section_id=section.section_id,
                        fix_suggestion="Choose a registry-backed visual or rerun the planner.",
                    )
                )
        if not _visual_has_signal(computed_section):
            checks.append(
                _quality_item(
                    check_id=f"visual-{section.section_id}-blank",
                    verdict="fail" if report_plan.report_mode == "executive" else "warn",
                    title="Section visual is blank or near-empty",
                    summary=f"Section '{section.title}' does not have a meaningful chart payload.",
                    section_id=section.section_id,
                    fix_suggestion="Degrade this section to a ranked table or regenerate it with a chart-safe payload.",
                    auto_fixable=True,
                    fix_scope="visual",
                )
            )
        if section.section_type == "trend" and primary_visual and not _section_has_supported_visual(section, TREND_VISUAL_KINDS):
            checks.append(
                _quality_item(
                    check_id=f"visual-{section.section_id}-trend",
                    verdict="warn",
                    title="Trend visual mismatch",
                    summary=f"Section '{section.title}' is trend-oriented but the visual is '{primary_visual.kind}'.",
                    section_id=section.section_id,
                    fix_suggestion="Use a line chart or a compact table for time-oriented sections.",
                    auto_fixable=True,
                    fix_scope="visual",
                )
            )
        if section.section_type == "distribution_breakdown" and primary_visual and not _section_has_supported_visual(section, DISTRIBUTION_VISUAL_KINDS):
            checks.append(
                _quality_item(
                    check_id=f"visual-{section.section_id}-distribution",
                    verdict="warn",
                    title="Distribution visual mismatch",
                    summary=f"Section '{section.title}' should use a distribution-style visual instead of '{primary_visual.kind}'.",
                    section_id=section.section_id,
                    fix_suggestion="Use a grouped bar, horizontal bar, or table for the distribution breakdown.",
                    auto_fixable=True,
                    fix_scope="visual",
                )
            )

        if brief_section is None or not brief_section.narrative_paragraphs:
            checks.append(
                _quality_item(
                    check_id=f"narrative-{section.section_id}-missing",
                    verdict="fail",
                    title="Section narrative is missing",
                    summary=f"Section '{section.title}' does not contain an AI-written narrative.",
                    section_id=section.section_id,
                    fix_suggestion="Regenerate the report so the section is written from deterministic facts.",
                    auto_fixable=True,
                    fix_scope="narrative",
                )
            )
        else:
            text_blob = " ".join(brief_section.narrative_paragraphs + brief_section.insight_claims)
            if not (
                _has_meaningful_text(brief_section.what_the_data_says)
                and _has_meaningful_text(brief_section.what_it_suggests)
                and _has_meaningful_text(brief_section.why_it_matters_now)
            ):
                checks.append(
                    _quality_item(
                        check_id=f"narrative-{section.section_id}-rich-fields",
                        verdict="warn",
                        title="Section narrative is not fully expressive",
                        summary=f"Section '{section.title}' is missing one or more of the richer narrative fields.",
                        detail="Each section should say what the data says, what it suggests, and why it matters now.",
                        section_id=section.section_id,
                        fix_suggestion="Regenerate the section so the richer narrative fields are populated.",
                        auto_fixable=True,
                        fix_scope="narrative",
                    )
                )
            if computed_section.key_facts:
                metric_name = _normalize(primary_metric.name)
                if metric_name and metric_name not in _normalize(text_blob):
                    checks.append(
                        _quality_item(
                            check_id=f"narrative-{section.section_id}-grounding",
                            verdict="warn",
                            title="Narrative may not be grounded enough",
                            summary=f"Section '{section.title}' does not clearly reference its computed metric.",
                            detail="The narrative should mention the main metric or finding directly so the section reads as analysis rather than generic prose.",
                            section_id=section.section_id,
                            fix_suggestion="Regenerate the section narrative with the deterministic facts in view.",
                            auto_fixable=True,
                            fix_scope="narrative",
                        )
                    )
            if not re.search(r"\d", text_blob) and _normalize(primary_metric.name) not in _normalize(text_blob):
                checks.append(
                    _quality_item(
                        check_id=f"narrative-{section.section_id}-grounding-facts",
                        verdict="warn",
                        title="Narrative grounding is thin",
                        summary=f"Section '{section.title}' reads more like generic prose than evidence-backed analysis.",
                        detail="The section narrative should reference the main metric directly or include concrete findings from the computed payload.",
                        section_id=section.section_id,
                        fix_suggestion="Rewrite the section so the main finding is stated explicitly.",
                        auto_fixable=True,
                        fix_scope="narrative",
                    )
                )

    if question:
        if "patient" in question_tokens and "segments" in question_tokens:
            operational_tokens = {"facility", "facilities", "department", "departments", "site", "sites", "location", "locations"}
            patient_tokens = {"sex", "gender", "age", "payer", "insurance", "arrival", "complaint", "chief"}
            leading_section_tokens = set().union(
                *[
                    _section_focus_tokens(section, brief_by_section.get(section.section_id))
                    for section in rendered_sections[:2]
                ]
            )
            if leading_section_tokens & operational_tokens and not (leading_section_tokens & patient_tokens):
                checks.append(
                    _quality_item(
                        check_id="question_coverage_patient_segments",
                        verdict="fail" if report_plan.report_mode == "executive" else "warn",
                        title="Patient-segment question was answered with operational segmentation",
                        summary="The leading report sections emphasize facility or department comparisons instead of patient-oriented segments.",
                        fix_suggestion="Prioritize age, sex, insurance, arrival mode, or chief complaint before site-level breakdowns when the question asks about patient segments.",
                        auto_fixable=True,
                        fix_scope="plan",
                    )
                )

        if any(token in question for token in ("wait", "waiting", "time to provider", "time to triage")):
            has_wait_metric = any(
                metric.metric_kind == "derived" or (metric.aggregation in {"average", "median"} and any("time" in field for field in metric.source_fields))
                for metric in computed_report_data.metrics
            )
            if not has_wait_metric:
                checks.append(
                    _quality_item(
                        check_id="question_coverage_wait_time",
                        verdict="fail",
                        title="Question is not answered by a wait-time metric",
                        summary="The report question is about wait time, but the report does not surface a duration-style KPI.",
                        fix_suggestion="Use a derived wait-time KPI or a duration field with average or median aggregation.",
                    )
                )

        if "age" in question_tokens:
            has_age_section = any(
                "age" in _normalize(section.title)
                or "age" in _normalize(section.question_answered)
                or any("age" in field for metric in section.metrics for field in metric.source_fields)
                for section in rendered_sections
            )
            if not has_age_section:
                checks.append(
                    _quality_item(
                        check_id="secondary_angle_requires_own_section",
                        verdict="warn",
                        title="Age angle is missing",
                        summary="The prompt mentions age, but no age-focused section was generated.",
                        fix_suggestion="Split age into a separate distribution section instead of a comparison badge.",
                        auto_fixable=True,
                        fix_scope="plan",
                    )
                )

        if "average" in question_tokens and any(metric.aggregation == "sum" for metric in computed_report_data.metrics):
            checks.append(
                _quality_item(
                    check_id="metric_matches_question_average",
                    verdict="fail",
                    title="Average wording conflicts with surfaced metric",
                    summary="The question implies an average-oriented answer, but at least one surfaced report metric is using sum.",
                    fix_suggestion="Prefer average or median when the operator asks for an average-style answer.",
                )
            )

        count_question = bool(question_tokens & {"count", "counts", "volume", "volumes", "encounters", "records"})
        surfaced_metrics = [metric for metric in computed_report_data.metrics if metric.semantic_validity != "invalid"]
        if surfaced_metrics and not count_question and all(
            _metric_uses_count_only(metric.name, metric.source_fields, metric.aggregation)
            for metric in surfaced_metrics[: min(2, len(surfaced_metrics))]
        ):
            checks.append(
                _quality_item(
                    check_id="metric_matches_question",
                    verdict="fail",
                    title="Surfaced metrics do not match the question",
                    summary="The report is emphasizing row counts even though the operator did not ask a count-oriented question.",
                    fix_suggestion="Promote a question-matched metric into the hero row and main analysis section.",
                )
            )

        if _question_mentions_charge_or_cost_concept(report_contract.business_question) and not any(
            _metric_reflects_charge_or_cost(metric)
            for metric in computed_report_data.metrics
        ):
            checks.append(
                _quality_item(
                    check_id="metric_matches_question_charges",
                    verdict="warn",
                    title="Question mentions charges but surfaced metrics do not",
                    summary="The report question asks about charges or cost, but the main report metrics do not clearly reflect that concept.",
                    fix_suggestion="Promote a charges metric into the report KPI row or primary analysis section.",
                    auto_fixable=True,
                    fix_scope="plan",
                )
            )

    report_surface_text = _report_surface_text(rendered_report)
    filler_findings = _filler_findings(report_surface_text)
    if filler_findings:
        checks.append(
            _quality_item(
                check_id="duplicate_or_template_filler_narrative",
                verdict="fail",
                title="Template filler narrative detected",
                summary="The report surface still contains repeated or template-style narrative that does not read like usable analysis.",
                detail=" ".join(filler_findings[:2]),
                fix_suggestion="Rewrite the executive summary and section narratives before export.",
                auto_fixable=True,
                fix_scope="narrative",
            )
        )

    if _has_internal_noise(report_surface_text):
        checks.append(
            _quality_item(
                check_id="executive_surface_contains_no_internal_noise",
                verdict="fail",
                title="Internal report-builder details leaked onto the report surface",
                summary="The main report draft exposes methodology or renderer internals that do not belong in an executive output.",
                fix_suggestion="Keep trust and methodology details in the Trust view, not in the exported report surface.",
                auto_fixable=True,
                fix_scope="narrative",
            )
        )

    if not rendered_sections:
        checks.append(
            _quality_item(
                check_id="question_coverage_sections",
                verdict="fail",
                title="No report-facing sections were generated",
                summary="The plan did not produce any report-facing analytical sections.",
                fix_suggestion="Adjust the storyboard or report plan so at least one executive-facing section can be rendered.",
            )
        )

    if rendered_sections and question_tokens:
        section_text_tokens = set().union(
            *[
                _meaningful_prompt_tokens(
                    " ".join(
                        filter(
                            None,
                            [
                                section.title,
                                section.question_answered,
                                section.why_this_section_exists,
                            ],
                        )
                    )
                )
                for section in rendered_sections
            ]
        )
        if not (question_tokens & section_text_tokens):
            checks.append(
                _quality_item(
                    check_id="section_relevance_weak",
                    verdict="fail",
                title="The report sections do not answer the stated question",
                summary="The report draft is structurally complete, but its sections do not line up with the operator's business question.",
                fix_suggestion="Rebuild the storyboard or regenerate the report with a question-matched section plan.",
                auto_fixable=True,
                fix_scope="plan",
            )
        )

    verdict: QualityCheckVerdict = "pass"
    if any(item.verdict == "fail" for item in checks):
        verdict = "fail"
    elif any(item.verdict == "warn" for item in checks):
        verdict = "warn"

    total_checks = len(checks) if checks else 1
    weighted_failures = sum(1.0 if item.verdict == "fail" else 0.5 for item in checks if item.verdict != "pass")
    score = max(0.0, 1.0 - (weighted_failures / total_checks))
    repair_scopes_applied = sorted(
        {
            item.fix_scope
            for item in checks
            if item.auto_fixable and item.fix_scope
        }
    )
    reviewer_summary = [
        f"Quality review identified {len(repair_scopes_applied)} auto-fix scope(s).",
        *[item.summary for item in checks if item.auto_fixable][:3],
    ]

    return ReportQualityCheck(
        session_id=session_id,
        verdict=verdict,
        score=round(score, 3),
        checks=checks,
        auto_fixes_applied=[],
        repair_scopes_applied=repair_scopes_applied,
        reviewer_pass_applied=bool(repair_scopes_applied),
        reviewer_summary=reviewer_summary[:5],
        open_issues=[item.summary for item in checks if item.verdict != "pass"][:8],
        grounding_notes=computed_report_data.formula_notes[:6],
        export_blocked=verdict == "fail",
    )
