from __future__ import annotations

from copy import deepcopy
from re import findall

from app.models.contracts import (
    ComputedReportData,
    IntentBrief,
    RefinementRecord,
    RefinementScope,
    RenderedReport,
    ReportPlan,
    SemanticModel,
)
from app.services import intent, report_planning, report_rendering


RECOMPUTE_KEYWORDS = {
    "compare",
    "comparison",
    "trend",
    "monitor",
    "monitoring",
    "diagnose",
    "diagnostic",
    "outlier",
    "kpi",
    "target",
    "budget",
    "forecast",
    "segment",
    "breakdown",
    "by ",
    "instead",
    "swap",
    "replace",
    "add metric",
    "include metric",
    "new metric",
}


def _rendered_summary_paragraphs(rendered_report: RenderedReport) -> list[str]:
    for block in rendered_report.blocks:
        if block.kind == "summary":
            return list(block.body.get("paragraphs", []))
    return []


def _quoted_text(instruction: str) -> str | None:
    matches = findall(r'"([^"]+)"', instruction)
    if matches:
        return matches[0].strip()
    return None


def _title_from_instruction(current_title: str, instruction: str) -> str:
    quoted = _quoted_text(instruction)
    if quoted:
        return quoted[:96]

    trimmed = instruction.strip().rstrip(".")
    if not trimmed:
        return current_title
    return f"{current_title} | {trimmed[:64]}"


def _needs_recompute(
    scope: RefinementScope,
    instruction: str,
    current_intent: IntentBrief,
    semantic_model: SemanticModel,
) -> tuple[bool, IntentBrief | None]:
    if scope in {"summary", "title", "caveats"}:
        return False, None

    lowered = instruction.lower()
    candidate_prompt = f"{current_intent.raw_prompt.rstrip()} Refinement request: {instruction.strip()}"
    candidate_intent = intent.build_intent_brief(
        current_intent.session_id,
        candidate_prompt,
        semantic_model,
    )
    intent_shifted = (
        candidate_intent.analysis_type != current_intent.analysis_type
        or candidate_intent.audience != current_intent.audience
        or candidate_intent.recommended_archetypes != current_intent.recommended_archetypes
    )
    keyword_requested = any(keyword in lowered for keyword in RECOMPUTE_KEYWORDS)
    return intent_shifted or keyword_requested, candidate_intent


def apply_wording_refinement(
    *,
    rendered_report: RenderedReport,
    computed_report_data: ComputedReportData,
    report_plan: ReportPlan,
    instruction: str,
    scope: RefinementScope,
    prior_refinements: list[RefinementRecord],
) -> tuple[ReportPlan, RenderedReport, RefinementRecord]:
    next_plan = report_plan.model_copy(deep=True)
    next_rendered = rendered_report.model_copy(deep=True)
    summary_paragraphs = _rendered_summary_paragraphs(next_rendered) or computed_report_data.narrative_summary[:2]
    revision_count = len(prior_refinements) + 1

    if scope == "title":
        next_rendered.title_text = _title_from_instruction(next_rendered.title_text, instruction)
        result_summary = ["Updated the report title without changing any deterministic metrics."]
    elif scope == "caveats":
        for block in next_rendered.blocks:
            if block.kind == "caveats":
                items = list(block.body.get("items", []))
                block.body["items"] = [f"Refinement note: {instruction.strip().rstrip('.')}.", *items]
                break
        result_summary = ["Added a refinement note to the caveat section and preserved all computed values."]
    else:
        refined_summary = [
            f"Refinement emphasis: {instruction.strip().rstrip('.')}.",
            "All KPI values, chart payloads, and supporting tables remain unchanged.",
            *summary_paragraphs[:2],
        ]
        for block in next_rendered.blocks:
            if block.kind == "summary":
                block.body["paragraphs"] = refined_summary
                break
        next_plan.narrative_goals = [
            f"Refinement request: {instruction.strip().rstrip('.')}.",
            *next_plan.narrative_goals,
        ]
        result_summary = ["Updated report wording and emphasis without triggering a deterministic recompute."]

    next_rendered.revision_count = revision_count
    next_rendered.export_artifacts = []
    next_rendered.export_ready = False

    refinement_record = RefinementRecord(
        instruction=instruction,
        scope=scope,
        recomputed=False,
        result_summary=result_summary,
    )
    return next_plan, next_rendered, refinement_record


def apply_recomputed_refinement(
    *,
    session_id: str,
    instruction: str,
    current_intent: IntentBrief,
    semantic_model: SemanticModel,
    profile,
    methodology_summary,
    computed_report_data: ComputedReportData,
    prior_refinements: list[RefinementRecord],
) -> tuple[IntentBrief, ReportPlan, RenderedReport, RefinementRecord]:
    recomputed, candidate_intent = _needs_recompute("full_report", instruction, current_intent, semantic_model)
    if not recomputed or candidate_intent is None:
        raise ValueError("Refinement did not require a deterministic recompute.")

    next_plan = report_planning.build_report_plan(
        session_id=session_id,
        profile=profile,
        semantic_model=semantic_model,
        intent_brief=candidate_intent,
        methodology_summary=methodology_summary,
    )
    next_rendered = report_rendering.build_rendered_report(
        session_id=session_id,
        profile=profile,
        report_brief=None,
        report_intent=None,
        report_storyboard=None,
        report_contract=None,
        report_plan=next_plan,
        computed_report_data=computed_report_data,
    )
    next_rendered.revision_count = len(prior_refinements) + 1
    next_rendered.export_artifacts = []
    next_rendered.export_ready = False

    refinement_record = RefinementRecord(
        instruction=instruction,
        scope="full_report",
        recomputed=True,
        updated_prompt=candidate_intent.raw_prompt,
        result_summary=[
            f"Recomputed the report after interpreting the refinement as a {candidate_intent.analysis_type} request.",
            f"Selected archetype: {next_plan.archetype}.",
        ],
    )
    return candidate_intent, next_plan, next_rendered, refinement_record


def determine_recompute(
    *,
    scope: RefinementScope,
    instruction: str,
    current_intent: IntentBrief,
    semantic_model: SemanticModel,
) -> tuple[bool, IntentBrief | None]:
    return _needs_recompute(scope, instruction, current_intent, semantic_model)
