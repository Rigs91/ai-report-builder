from __future__ import annotations

from app.models.contracts import (
    ComputedReportData,
    ComputedSectionData,
    ComputedVisualData,
    RenderedBlock,
    ReportBrief,
    RenderedReport,
    ReportContract,
    ReportIntent,
    ReportPlan,
    ReportStoryboard,
)


TEMPLATE_VARIANTS = {
    "Executive Summary": "executive_brief",
    "KPI Performance Report": "kpi_scorecard",
    "Trend Analysis": "trend_story",
    "Comparison Report": "comparison_sheet",
    "Diagnostic / Outlier Report": "diagnostic_review",
    "Operational Monitoring View": "operations_watch",
}

TABLE_VISUAL_KINDS = {"standard_table", "matrix_table", "heatmap_table", "table", "hierarchical_table", "ranked_table"}


def _summary_title(archetype: str, report_mode: str) -> str:
    if report_mode == "executive":
        return "Decision readout"
    if report_mode == "operational":
        return "Operational readout"
    if report_mode == "analyst":
        return "Analyst summary"
    return {
        "Executive Summary": "Executive summary",
        "KPI Performance Report": "Performance summary",
        "Trend Analysis": "Trend summary",
        "Comparison Report": "Comparison summary",
        "Diagnostic / Outlier Report": "Diagnostic summary",
        "Operational Monitoring View": "Operations summary",
    }.get(archetype, "Report summary")


def _hero_title(
    plan: ReportPlan,
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
) -> str:
    if plan.story_title:
        return plan.story_title
    if report_storyboard and report_storyboard.story_title:
        return report_storyboard.story_title
    audience = (report_intent.audience.title() if report_intent else plan.audience_mode.title())
    return f"{plan.archetype} for {audience} Review"


def _hero_subtitle(
    plan: ReportPlan,
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
) -> str:
    if plan.story_subtitle:
        return plan.story_subtitle
    if report_storyboard and report_storyboard.subtitle:
        return report_storyboard.subtitle
    return report_intent.operator_question if report_intent else plan.archetype


def _headline_block(plan: ReportPlan, computed_report_data: ComputedReportData) -> RenderedBlock:
    headline_metrics = [metric.model_dump(mode="json") for metric in computed_report_data.metrics[:4]]
    return RenderedBlock(
        kind="kpi_row",
        title="Headline metrics",
        body={
            "template_variant": TEMPLATE_VARIANTS.get(plan.archetype, "executive_brief"),
            "metrics": headline_metrics,
        },
    )


def _primary_visual_block(computed_report_data: ComputedReportData) -> RenderedBlock | None:
    if not computed_report_data.visuals:
        return None

    primary_visual = next(
        (item for item in computed_report_data.visuals if item.kind not in TABLE_VISUAL_KINDS),
        computed_report_data.visuals[0],
    )
    return RenderedBlock(
        kind="primary_chart",
        title=primary_visual.title,
        body=primary_visual.model_dump(mode="json"),
    )


def _supporting_table_block(computed_report_data: ComputedReportData) -> RenderedBlock | None:
    table_visual = next((visual for visual in computed_report_data.visuals if visual.kind in TABLE_VISUAL_KINDS), None)
    if table_visual is None:
        return None

    return RenderedBlock(
        kind="supporting_table",
        title=table_visual.title,
        body=table_visual.model_dump(mode="json"),
    )


def _comparison_callout_block(plan: ReportPlan, computed_report_data: ComputedReportData) -> RenderedBlock | None:
    if plan.archetype not in {"Comparison Report", "KPI Performance Report"}:
        return None

    focus_metrics = [metric.model_dump(mode="json") for metric in computed_report_data.metrics[:2]]
    return RenderedBlock(
        kind="comparison_callouts",
        title="Comparison focus",
        body={
            "items": focus_metrics,
            "notes": [
                "Use the leading comparison deltas as the primary decision signal.",
                "Keep the evidence table close to the comparison story.",
            ],
        },
    )


def _operations_exception_block(plan: ReportPlan, computed_report_data: ComputedReportData) -> RenderedBlock | None:
    if plan.archetype != "Operational Monitoring View":
        return None

    return RenderedBlock(
        kind="exception_focus",
        title="Operational exception focus",
        body={
            "items": computed_report_data.caveats[:2]
            or ["No operational exception caveats were raised for this run."],
        },
    )


def _caveat_block(plan: ReportPlan, computed_report_data: ComputedReportData) -> RenderedBlock:
    items = list(dict.fromkeys([*computed_report_data.caveats, *computed_report_data.formula_notes]))
    if plan.fallback_reason:
        items.insert(0, plan.fallback_reason)
    return RenderedBlock(
        kind="caveats",
        title="Caveats and formulas",
        body={"items": items},
    )


def _summary_paragraphs(
    *,
    report_brief: ReportBrief | None,
    report_intent: ReportIntent | None,
    report_contract: ReportContract | None,
    computed_report_data: ComputedReportData,
) -> list[str]:
    paragraphs: list[str] = []
    if report_brief:
        if report_brief.executive_thesis:
            paragraphs.append(report_brief.executive_thesis)
        if report_brief.audience_summary:
            paragraphs.append(report_brief.audience_summary)
        paragraphs.extend(report_brief.executive_summary[:3])
        if report_brief.report_mode == "executive":
            paragraphs.extend(report_brief.implications[:2])
            paragraphs.extend(report_brief.recommended_actions[:2])
            paragraphs.extend(report_brief.watchouts[:2])
        elif report_brief.report_mode == "operational":
            paragraphs.extend(report_brief.operational_summary[:3])
            paragraphs.extend(report_brief.bottlenecks[:2])
            paragraphs.extend(report_brief.key_changes[:2])
            paragraphs.extend(report_brief.intervention_guidance[:2])
        elif report_brief.report_mode == "analyst":
            paragraphs.extend(report_brief.analyst_findings[:3])
            paragraphs.extend(report_brief.driver_hypotheses[:2])
            paragraphs.extend(report_brief.next_questions[:2])
    if report_intent:
        paragraphs.append(report_intent.decision_summary)
        paragraphs.extend(report_intent.what_will_be_built[:2])
    elif report_contract:
        paragraphs.append(report_contract.business_question)
        paragraphs.extend(report_contract.what_will_be_built[:2])
    return list(dict.fromkeys([item for item in paragraphs if item]))[:4]


def _brief_mode_payload(report_brief: ReportBrief | None) -> dict[str, list[str] | bool]:
    if report_brief is None:
        return {}
    payload: dict[str, list[str] | bool] = {
        "executive_summary": list(report_brief.executive_summary[:4]),
        "implications": list(report_brief.implications[:4]),
        "recommended_actions": list(report_brief.recommended_actions[:4]),
        "watchouts": list(report_brief.watchouts[:4]),
        "operational_summary": list(report_brief.operational_summary[:4]),
        "bottlenecks": list(report_brief.bottlenecks[:4]),
        "key_changes": list(report_brief.key_changes[:4]),
        "intervention_guidance": list(report_brief.intervention_guidance[:4]),
        "analyst_findings": list(report_brief.analyst_findings[:4]),
        "driver_hypotheses": list(report_brief.driver_hypotheses[:4]),
        "next_questions": list(report_brief.next_questions[:4]),
        "reviewer_pass_applied": report_brief.reviewer_pass_applied,
        "reviewer_focus": list(report_brief.reviewer_focus[:4]),
        "reviewer_summary": list(report_brief.reviewer_summary[:4]),
    }
    return payload


def _section_visual(section: ComputedSectionData) -> ComputedVisualData | None:
    return next((visual for visual in section.visuals if visual.kind not in TABLE_VISUAL_KINDS and visual.rows), None)


def _section_table(section: ComputedSectionData) -> ComputedVisualData | None:
    return next((visual for visual in section.visuals if visual.kind in TABLE_VISUAL_KINDS and visual.rows), None)


def _section_blocks(
    sections: list[ComputedSectionData],
    *,
    plan: ReportPlan,
    report_brief: ReportBrief | None,
) -> list[RenderedBlock]:
    blocks: list[RenderedBlock] = []
    brief_by_section = {section.section_id: section for section in (report_brief.sections if report_brief else [])}
    report_section_ids = {section.section_id for section in plan.sections if section.surface == "report"}
    for section in sections:
        if section.section_id not in report_section_ids:
            continue
        brief_section = brief_by_section.get(section.section_id)
        blocks.append(
            RenderedBlock(
                kind="section_summary",
                title=section.title,
                body={
                    "section_id": section.section_id,
                    "section_type": section.section_type,
                    "question_answered": section.question_answered,
                    "metrics": [metric.model_dump(mode="json") for metric in section.metrics],
                    "paragraphs": list(brief_section.narrative_paragraphs) if brief_section else [],
                    "insights": list(brief_section.insight_claims) if brief_section else [],
                    "what_the_data_says": brief_section.what_the_data_says if brief_section else None,
                    "what_it_suggests": brief_section.what_it_suggests if brief_section else None,
                    "why_it_matters_now": brief_section.why_it_matters_now if brief_section else None,
                    "recommended_actions": list(brief_section.recommended_actions) if brief_section else [],
                    "next_questions": list(brief_section.next_questions) if brief_section else [],
                    "why_this_section_exists": (brief_section.why_this_section_exists if brief_section else None) or section.why_this_section_exists,
                    "caveats": section.caveats,
                },
            )
        )
        visual = _section_visual(section)
        if visual is not None:
            blocks.append(
                RenderedBlock(
                    kind="section_chart",
                    title=visual.title,
                    body=visual.model_dump(mode="json"),
                )
            )
    return blocks


def build_rendered_report(
    plan: ReportPlan,
    computed_report_data: ComputedReportData,
    report_brief: ReportBrief | None,
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
    report_contract: ReportContract | None,
) -> RenderedReport:
    blocks: list[RenderedBlock] = [
        RenderedBlock(
            kind="summary",
            title=_summary_title(plan.archetype, plan.report_mode),
            body={
                "question": report_intent.operator_question if report_intent else report_contract.business_question if report_contract else plan.archetype,
                "decision_summary": report_intent.decision_summary if report_intent else report_contract.decision_summary if report_contract else None,
                "executive_thesis": report_brief.executive_thesis if report_brief else None,
                "report_mode": plan.report_mode,
                "mode_summary": _brief_mode_payload(report_brief),
                "paragraphs": _summary_paragraphs(
                    report_brief=report_brief,
                    report_intent=report_intent,
                    report_contract=report_contract,
                    computed_report_data=computed_report_data,
                ),
                "template_variant": TEMPLATE_VARIANTS.get(plan.archetype, "executive_brief"),
            },
        ),
        _headline_block(plan, computed_report_data),
    ]
    blocks.extend(_section_blocks(computed_report_data.sections, plan=plan, report_brief=report_brief))

    blocks.append(_caveat_block(plan, computed_report_data))

    return RenderedReport(
        session_id=plan.session_id,
        report_mode=plan.report_mode,
        archetype=plan.archetype,
        template_variant=TEMPLATE_VARIANTS.get(plan.archetype, "executive_brief"),
        title_text=_hero_title(plan, report_intent, report_storyboard),
        subtitle=_hero_subtitle(plan, report_intent, report_storyboard),
        blocks=blocks,
        revision_count=0,
        export_ready=False,
        export_artifacts=[],
    )
