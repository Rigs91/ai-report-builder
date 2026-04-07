from __future__ import annotations

import re

from app.models.contracts import (
    AuditMethodologySummary,
    DatasetProfile,
    IntentBrief,
    MetricSpec,
    MetricSemanticValidity,
    ReportContract,
    ReportIntent,
    ReportPlan,
    ReportStoryboard,
    ReportFilterSelection,
    ReportMode,
    SectionSpec,
    SemanticModel,
    StoryboardBlock,
    VisualSpec,
)
from app.services import report_contract_planner, report_visual_registry

ROW_COUNT_MEASURE = "record_count"
EXECUTIVE_SECTION_LIMIT = 4
OPERATIONAL_SECTION_LIMIT = 5
ANALYST_SECTION_LIMIT = 6
_DEMOGRAPHIC_GROUPS = {"age_demographic", "demographic_mix"}
_EXECUTIVE_PENALTY_GROUPS = {"volume", "age_demographic", "demographic_mix"}
_SECTION_FOCUS_STOPWORDS = {
    "a",
    "across",
    "an",
    "and",
    "are",
    "by",
    "compare",
    "comparison",
    "does",
    "do",
    "driving",
    "for",
    "highest",
    "how",
    "in",
    "into",
    "is",
    "largest",
    "least",
    "lowest",
    "most",
    "of",
    "or",
    "show",
    "that",
    "the",
    "these",
    "this",
    "those",
    "through",
    "top",
    "what",
    "which",
    "with",
    "within",
}
_GROUP_KEYWORDS: dict[str, set[str]] = {
    "wait_access": {"wait", "waiting", "triage", "provider", "arrival", "access", "seen"},
    "throughput": {"throughput", "flow", "turnaround", "queue", "backlog"},
    "length_of_stay": {"los", "length", "stay", "boarding", "boarded"},
    "lwbs": {"lwbs", "left", "without", "being", "seen"},
    "volume": {"record", "count", "volume", "encounter", "visit", "admission", "census"},
    "charges": {"charge", "charges", "cost", "costs", "balance", "amount", "financial", "revenue"},
    "payer_mix": {"payer", "payor", "insurance", "coverage"},
    "disposition_mix": {"disposition", "discharge", "discharged"},
    "surgery_mix": {"surgery", "surgical", "procedure", "or", "operating"},
    "age_demographic": {"age", "dob", "birth"},
    "demographic_mix": {"sex", "gender", "race", "ethnicity", "ethncty", "city", "state"},
}


def _humanize(value: str | None) -> str:
    if not value:
        return "Unknown"
    return value.replace("_", " ").replace("-", " ").title()


def _clean_section_title(value: str | None, *, fallback: str | None = None) -> str:
    text = str(value or fallback or "").strip()
    text = re.sub(r"\s+", " ", text).strip()
    text = text.rstrip("?.!,;: ")
    if not text:
        return "Section"
    return text[:1].upper() + text[1:]


_LOW_VALUE_SELECTION_REASONS = {
    "derived from the prompt using the cleaned working-layer field catalog",
    "preferred visual from the prior storyboard selection",
    "keeps the chart shape already chosen for this section",
}


def _normalize_free_text(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().lower()).strip()


def _clean_selection_reason(value: str | None) -> str:
    sentences: list[str] = []
    seen: set[str] = set()
    for sentence in re.split(r"(?<=[.!?])\s+", str(value or "").strip()):
        rendered = sentence.strip()
        normalized = _normalize_free_text(rendered).rstrip(".")
        if not normalized or normalized in seen or normalized in _LOW_VALUE_SELECTION_REASONS:
            continue
        seen.add(normalized)
        sentences.append(rendered)
    return " ".join(sentences).strip()


def _combine_selection_reasons(primary: str | None, secondary: str | None) -> str:
    combined = " ".join(part for part in (primary, secondary) if str(part or "").strip())
    return _clean_selection_reason(combined)


def _normalize_section_focus_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _section_focus_tokens(section: SectionSpec) -> set[str]:
    focus_text = " ".join(
        item
        for item in [
            section.title,
            section.question_answered,
            section.semantic_group,
            *(metric.name for metric in section.metrics),
            *(metric.metric_id for metric in section.metrics if metric.metric_id),
        ]
        if item
    )
    return {
        token
        for token in _prompt_tokens(focus_text)
        if len(token) > 2 and token not in _SECTION_FOCUS_STOPWORDS
    }


def _sections_share_focus_angle(left: SectionSpec, right: SectionSpec) -> bool:
    if _normalize_section_focus_text(left.question_answered) == _normalize_section_focus_text(right.question_answered):
        return True
    if _normalize_section_focus_text(left.title) == _normalize_section_focus_text(right.title):
        return True

    left_tokens = _section_focus_tokens(left)
    right_tokens = _section_focus_tokens(right)
    if not left_tokens or not right_tokens:
        return False

    overlap = left_tokens & right_tokens
    union = left_tokens | right_tokens
    if not union:
        return False
    return (len(overlap) / len(union)) >= 0.6


def _is_row_count_measure(value: str | None) -> bool:
    return bool(value and value.lower() == ROW_COUNT_MEASURE)


def _report_mode(
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
    report_contract: ReportContract | None,
) -> ReportMode:
    return (
        (report_storyboard.report_mode if report_storyboard is not None else None)
        or (report_intent.report_mode if report_intent is not None else None)
        or (report_contract.report_mode if report_contract is not None else None)
        or "executive"
    )


def _metric_key(
    *,
    field_name: str | None,
    metric_id: str | None,
    aggregation: str | None,
    metric_kind: str,
) -> str:
    if metric_kind == "derived" and metric_id:
        return f"derived:{metric_id}"
    if _is_row_count_measure(field_name) or not field_name:
        return "raw:record_count:count"
    return f"raw:{field_name}:{aggregation or 'count'}"


def _semantic_group(*values: str | None) -> str | None:
    tokens: set[str] = set()
    for value in values:
        tokens.update(_prompt_tokens(value))
    if ROW_COUNT_MEASURE in tokens:
        return "volume"
    for group, keywords in _GROUP_KEYWORDS.items():
        if tokens & keywords:
            return group
    return None


def _question_demands_count(question_tokens: set[str]) -> bool:
    return bool(question_tokens & {"count", "counts", "volume", "volumes", "encounter", "encounters", "visit", "visits", "record", "records"})


def _question_demands_patient_segments(question_tokens: set[str]) -> bool:
    return bool(question_tokens & {"patient", "patients", "segment", "segments", "cohort", "cohorts", "demographic", "demographics"})


def _question_demands_ranked_breakdown(question_tokens: set[str]) -> bool:
    return bool(question_tokens & {"largest", "highest", "lowest", "top", "bottom", "most", "least", "rank", "ranked"})


def _grouping_dimension_matches_question(grouping_dimension: str | None, question_tokens: set[str]) -> bool:
    if not grouping_dimension:
        return False
    dimension_tokens = _prompt_tokens(grouping_dimension)
    return bool(dimension_tokens and dimension_tokens & question_tokens)


def _is_operational_dimension(field_name: str | None) -> bool:
    lowered = (field_name or "").lower()
    return any(token in lowered for token in ("facility", "site", "department", "dept", "location", "unit"))


def _section_limit(report_mode: ReportMode) -> int:
    return {
        "executive": EXECUTIVE_SECTION_LIMIT,
        "operational": OPERATIONAL_SECTION_LIMIT,
        "analyst": ANALYST_SECTION_LIMIT,
    }.get(report_mode, EXECUTIVE_SECTION_LIMIT)


def _section_relevance(
    *,
    report_mode: ReportMode,
    block: StoryboardBlock,
    section_type: str,
    semantic_group: str | None,
    metric: MetricSpec,
    question: str,
) -> tuple[float, str]:
    question_tokens = _prompt_tokens(question)
    section_tokens = _prompt_tokens(
        " ".join(
            item
            for item in [
                block.title,
                block.question_answered,
                block.grouping_dimension,
                block.breakout_dimension,
                block.primary_measure,
                block.comparison_measure,
                metric.name,
                metric.metric_id,
                semantic_group,
            ]
            if item
        )
    )
    overlap = question_tokens & section_tokens
    reasons: list[str] = []
    score = 0.28
    grouping_dimension_match = _grouping_dimension_matches_question(block.grouping_dimension, question_tokens)
    ranked_breakdown_question = _question_demands_ranked_breakdown(question_tokens)
    if overlap:
        score += min(0.32, 0.08 * len(overlap))
        reasons.append("Section concepts overlap with the operator question.")
    if grouping_dimension_match and section_type != "hero_kpi":
        score += 0.12
        reasons.append("The grouping dimension directly matches the business question.")
    if _question_demands_patient_segments(question_tokens):
        patient_segment_score = report_visual_registry.patient_segment_dimension_score(block.grouping_dimension, question)
        if patient_segment_score > 0:
            score += min(0.18, patient_segment_score / 300)
            reasons.append("The grouping dimension fits a patient-segment question.")
        elif _is_operational_dimension(block.grouping_dimension):
            score -= 0.22
            reasons.append("The grouping dimension is operational rather than patient-oriented.")
    if metric.metric_kind == "derived":
        score += 0.18
        reasons.append("A derived KPI was selected for the section.")
    if section_type == "hero_kpi":
        score += 0.18
        reasons.append("Hero KPI sections are prioritized on the report surface.")
    elif section_type in {"primary_analysis", "trend"}:
        score += 0.12
    elif section_type == "ranked_comparison":
        score += 0.08
    elif section_type == "evidence":
        score -= 0.3
        reasons.append("Evidence sections belong in Trust rather than the executive surface.")
    if ranked_breakdown_question:
        if section_type in {"primary_analysis", "ranked_comparison", "hierarchical_breakdown"} and block.grouping_dimension:
            score += 0.14
            reasons.append("The question asks for a ranked breakdown, so grouped analysis is prioritized.")
        elif section_type == "hero_kpi":
            score -= 0.24
            reasons.append("A hero KPI summary does not answer a ranked breakdown question by itself.")

    if report_mode == "executive":
        if semantic_group in _DEMOGRAPHIC_GROUPS and not (question_tokens & _GROUP_KEYWORDS.get(semantic_group or "", set())):
            score -= 0.26
            reasons.append("Demographic detail was not explicitly requested for the executive view.")
        if semantic_group == "volume" and not _question_demands_count(question_tokens):
            score -= 0.2
            reasons.append("Base volume is supporting context, not the main executive answer.")
        if block.breakout_dimension:
            score -= 0.08
    elif report_mode == "operational":
        if section_type in {"trend", "ranked_comparison", "hierarchical_breakdown"}:
            score += 0.08
            reasons.append("Operational mode keeps more drilldown detail.")
    else:
        score += 0.06
        reasons.append("Analyst mode permits denser supporting analysis.")

    if semantic_group in {"wait_access", "throughput", "length_of_stay", "lwbs", "charges"} and (
        question_tokens & _GROUP_KEYWORDS.get(semantic_group, set())
    ):
        score += 0.14
        reasons.append("This KPI family directly matches the business question.")

    return max(0.0, min(score, 1.0)), " ".join(dict.fromkeys(reasons)) or "Section retained for report coverage."


def _apply_mode_section_limits(sections: list[SectionSpec], report_mode: ReportMode) -> list[SectionSpec]:
    if report_mode == "analyst":
        return sections

    report_sections = [section for section in sections if section.surface == "report"]
    trust_sections = [section for section in sections if section.surface != "report"]
    ranked = sorted(
        report_sections,
        key=lambda section: (
            section.relevance_score,
            1 if section.section_type == "hero_kpi" else 0,
            1 if section.metrics and section.metrics[0].metric_kind == "derived" else 0,
        ),
        reverse=True,
    )
    limit = _section_limit(report_mode)
    threshold = 0.45 if report_mode == "executive" else 0.2
    selected: list[SectionSpec] = []
    selected_by_group: dict[str, list[SectionSpec]] = {}

    for section in ranked:
        semantic_group = section.semantic_group or (section.metrics[0].semantic_group if section.metrics else None) or section.section_id
        existing_group_sections = selected_by_group.get(str(semantic_group), [])
        if report_mode == "executive" and existing_group_sections and any(
            _sections_share_focus_angle(existing, section) for existing in existing_group_sections
        ):
            trust_sections.append(
                section.model_copy(
                    update={
                        "surface": "trust",
                        "relevance_reason": f"{section.relevance_reason or 'Section was demoted.'} A higher-value section already covers this KPI family.",
                    }
                )
            )
            continue
        if len(selected) >= limit or (section.relevance_score < threshold and len(selected) >= 2):
            trust_sections.append(
                section.model_copy(
                    update={
                        "surface": "trust",
                        "relevance_reason": f"{section.relevance_reason or 'Section was demoted.'} It did not clear the {report_mode} relevance threshold.",
                    }
                )
            )
            continue
        selected.append(section)
        selected_by_group.setdefault(str(semantic_group), []).append(section)

    ordered = [
        *selected,
        *trust_sections,
    ]
    return ordered


def _derived_metric_for_block(semantic_model: SemanticModel, block: StoryboardBlock):
    if block.metric_kind != "derived" or not block.metric_id:
        return None
    return next((metric for metric in semantic_model.derived_metrics if metric.metric_id == block.metric_id), None)


def _primary_metric_label(block: StoryboardBlock, semantic_model: SemanticModel) -> str:
    derived_metric = _derived_metric_for_block(semantic_model, block)
    if derived_metric is not None:
        return derived_metric.title
    if block.primary_measure and not _is_row_count_measure(block.primary_measure):
        return _humanize(block.primary_measure)
    return "Record Count"


def _semantic_field_lookup(semantic_model: SemanticModel) -> dict[str, object]:
    lookup: dict[str, object] = {}
    for field in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]:
        lookup[field.name] = field
    return lookup


def _question_context(block: StoryboardBlock, report_intent: ReportIntent | None) -> str:
    return " ".join(
        item
        for item in [
            report_intent.operator_question if report_intent else None,
            block.question_answered,
            block.title,
        ]
        if item
    )


def _audience_mode(audience: str | None) -> str:
    return "executive" if audience in {"executive", "operator", "general"} else "analyst"


def _prompt_tokens(value: str | None) -> set[str]:
    return {
        token
        for token in re.split(r"[^a-z0-9]+", (value or "").lower())
        if token
    }


def _metric_semantic_validity(field_name: str | None, semantic_model: SemanticModel) -> tuple[object | None, MetricSemanticValidity]:
    if not field_name or _is_row_count_measure(field_name):
        return None, "valid"
    field_lookup = _semantic_field_lookup(semantic_model)
    field = field_lookup.get(field_name)
    if field is None:
        return None, "warn"
    if getattr(field, "metric_eligibility", "restricted") == "disallowed":
        return field, "invalid"
    if getattr(field, "metric_eligibility", "restricted") == "restricted":
        return field, "warn"
    return field, "valid"


def _selected_aggregation(field_name: str | None, semantic_model: SemanticModel, *, question: str) -> tuple[str, str, MetricSemanticValidity]:
    if _is_row_count_measure(field_name) or not field_name:
        return "count", "Record volume should be counted, not aggregated as a raw numeric field.", "valid"

    field, validity = _metric_semantic_validity(field_name, semantic_model)
    if field is None:
        return "count", "No semantic aggregation policy was available for this field, so the planner fell back to row count instead of risking a misleading total.", "warn"

    allowed = list(getattr(field, "allowed_aggregations", []) or [])
    preferred = getattr(field, "preferred_aggregation", None)
    question_tokens = _prompt_tokens(question)
    lowered_question = (question or "").lower()

    if validity == "invalid" or not allowed:
        return (
            "count",
            f"{field_name} is not semantically valid as a KPI metric. The planner fell back to record counting instead of aggregating it.",
            "invalid",
        )
    if "median" in question_tokens and "median" in allowed:
        return "median", f"{field_name} was summarized with median because the request asked for a median-oriented view.", validity
    if {"average", "avg", "mean"} & question_tokens and "average" in allowed:
        return "average", f"{field_name} was summarized with average because the request asked for an average-oriented view.", validity
    if {"distribution", "breakdown", "profile"} & question_tokens and "median" in allowed and getattr(field, "distribution_only", False):
        return "median", f"{field_name} is safer as a distribution-style attribute, so the planner used median rather than a total.", validity
    if {"total", "totals", "sum"} & question_tokens and "sum" in allowed:
        return "sum", f"{field_name} was summarized with sum because the request asked for a total-oriented view.", validity
    if "time" in lowered_question and getattr(field, "aggregation_family", None) == "duration_metric" and "average" in allowed:
        return "average", f"{field_name} behaves like a duration metric, so average is the preferred aggregation.", validity
    if preferred in allowed:
        return str(preferred), f"{field_name} uses its preferred semantic aggregation for this report.", validity
    return str(allowed[0]), f"{field_name} uses the first semantically allowed aggregation for this report.", validity


def _non_identifier_dimensions(semantic_model: SemanticModel) -> list[str]:
    preferred: list[str] = []
    fallback: list[str] = []
    for field in semantic_model.dimensions:
        lowered = field.name.lower()
        if any(token in lowered for token in ("id", "key", "uuid", "guid", "note")):
            fallback.append(field.name)
            continue
        preferred.append(field.name)
    return preferred or fallback


def _best_measure_for_intent(semantic_model: SemanticModel, intent_brief: IntentBrief) -> str | None:
    prompt_tokens = _prompt_tokens(intent_brief.raw_prompt)
    measures = [field.name for field in semantic_model.measures]
    if not measures:
        return ROW_COUNT_MEASURE

    def score(field_name: str) -> tuple[int, int]:
        lowered = field_name.lower()
        tokens = _prompt_tokens(lowered)
        value = 0
        if prompt_tokens & tokens:
            value += 80
        if any(token in prompt_tokens for token in {"sla", "risk", "pressure", "backlog", "open", "current", "hours"}):
            if "actual" in lowered:
                value += 90
            if "target" in lowered:
                value += 35
        if any(token in prompt_tokens for token in {"volume", "count", "ticket", "tickets", "incident", "incidents"}):
            if "count" in lowered:
                value += 60
            if "actual" in lowered:
                value += 20
        if intent_brief.analysis_type == "monitoring" and "actual" in lowered:
            value += 30
        if intent_brief.analysis_type == "trend" and "actual" in lowered:
            value += 20
        return value, -measures.index(field_name)

    best = max(measures, key=score)
    if score(best)[0] <= 0 and intent_brief.analysis_type in {"trend", "summary"}:
        return ROW_COUNT_MEASURE
    return best


def _best_comparison_measure(
    semantic_model: SemanticModel,
    intent_brief: IntentBrief,
    primary_measure: str | None,
) -> str | None:
    measures = [field.name for field in semantic_model.measures if field.name != primary_measure]
    if not measures:
        return None
    prompt_tokens = _prompt_tokens(intent_brief.raw_prompt)
    if primary_measure and "actual" in primary_measure.lower():
        target_match = next((field for field in measures if "target" in field.lower()), None)
        if target_match:
            return target_match
    if any(token in prompt_tokens for token in {"volume", "count", "ticket", "tickets", "incident", "incidents"}):
        return ROW_COUNT_MEASURE if primary_measure != ROW_COUNT_MEASURE else None
    return measures[0]


def _best_dimension_for_intent(semantic_model: SemanticModel, intent_brief: IntentBrief) -> str | None:
    dimensions = _non_identifier_dimensions(semantic_model)
    if not dimensions:
        return None
    prompt_tokens = _prompt_tokens(intent_brief.raw_prompt)

    def score(field_name: str) -> tuple[int, int]:
        lowered = field_name.lower()
        tokens = _prompt_tokens(lowered)
        value = 0
        if prompt_tokens & tokens:
            value += 90
        if lowered in {"queue", "status", "severity", "site", "owner"}:
            value += 40
        if intent_brief.analysis_type in {"monitoring", "comparison"} and lowered in {"queue", "status", "severity"}:
            value += 30
        return value, -dimensions.index(field_name)

    best = max(dimensions, key=score)
    return best


def _best_time_field_for_intent(semantic_model: SemanticModel, intent_brief: IntentBrief) -> str | None:
    time_fields = [field.name for field in semantic_model.time_fields]
    if not time_fields:
        return None
    prompt_tokens = _prompt_tokens(intent_brief.raw_prompt)
    if any(token in prompt_tokens for token in {"closed", "resolved", "completed"}):
        closed_match = next((field for field in time_fields if "close" in field.lower()), None)
        if closed_match:
            return closed_match
    if intent_brief.analysis_type in {"trend", "monitoring"} or {"week", "weekly", "month", "daily", "current"} & prompt_tokens:
        opened_match = next((field for field in time_fields if "open" in field.lower()), None)
        if opened_match:
            return opened_match
    return time_fields[0]


def _recommended_visual(
    *,
    analysis_type: str,
    question: str | None,
    primary_measure: str | None,
    comparison_measure: str | None,
    grouping_dimension: str | None,
    time_field: str | None,
    breakout_dimension: str | None = None,
) -> str:
    selection = report_visual_registry.resolve_visual_selection(
        preferred_kind="line_chart" if analysis_type == "trend" else None,
        proposed_candidates=None,
        question=question,
        metric_kind="raw",
        primary_measure=primary_measure,
        comparison_measure=comparison_measure,
        grouping_dimension=grouping_dimension,
        time_field=time_field,
        breakout_dimension=breakout_dimension,
        top_n=None,
    )
    return selection.selected_kind


def _synthesized_block(
    *,
    block_id: str,
    title: str,
    question_answered: str,
    analysis_type: str,
    primary_measure: str | None,
    comparison_measure: str | None,
    grouping_dimension: str | None,
    time_field: str | None,
    breakout_dimension: str | None = None,
    selection_reason: str,
) -> StoryboardBlock:
    selection = report_visual_registry.resolve_visual_selection(
        preferred_kind=_recommended_visual(
            analysis_type=analysis_type,
            question=question_answered,
            primary_measure=primary_measure,
            comparison_measure=comparison_measure,
            grouping_dimension=grouping_dimension,
            time_field=time_field,
            breakout_dimension=breakout_dimension,
        ),
        proposed_candidates=report_visual_registry.default_visual_candidates(
            question=question_answered,
            metric_kind="raw",
            primary_measure=primary_measure,
            comparison_measure=comparison_measure,
            grouping_dimension=grouping_dimension,
            time_field=time_field,
            breakout_dimension=breakout_dimension,
            top_n=None,
        ),
        question=question_answered,
        metric_kind="raw",
        primary_measure=primary_measure,
        comparison_measure=comparison_measure,
        grouping_dimension=grouping_dimension,
        time_field=time_field,
        breakout_dimension=breakout_dimension,
        top_n=None,
    )
    return StoryboardBlock(
        block_id=block_id,
        title=title,
        question_answered=question_answered,
        primary_measure=primary_measure,
        comparison_measure=comparison_measure if comparison_measure != primary_measure else None,
        grouping_dimension=grouping_dimension,
        time_field=time_field,
        breakout_dimension=breakout_dimension,
        recommended_visual=selection.selected_kind,
        visual_candidates=selection.curated_candidates,
        curated_validated_visuals=selection.curated_candidates,
        advanced_validated_visuals=selection.advanced_candidates,
        selection_reason=f"{selection_reason} {selection.reason}".strip(),
        visual_validation_notes=selection.validation_notes,
        status="confirmed",
    )


def legacy_report_contract_from_intent(
    *,
    session_id: str,
    semantic_model: SemanticModel,
    intent_brief: IntentBrief,
    safe_fields: list[str],
) -> ReportContract:
    primary_measure = _best_measure_for_intent(semantic_model, intent_brief)
    comparison_measure = _best_comparison_measure(semantic_model, intent_brief, primary_measure)
    primary_dimension = _best_dimension_for_intent(semantic_model, intent_brief)
    primary_time_field = _best_time_field_for_intent(semantic_model, intent_brief)
    recommended_archetype = (
        intent_brief.recommended_archetypes[0]
        if intent_brief.recommended_archetypes
        else "Executive Summary"
    )
    quality_notes = ["Legacy intent brief was bridged into a storyboard-driven report contract for compatibility."]

    if intent_brief.analysis_type == "trend" and not primary_time_field:
        recommended_archetype = "Executive Summary"
        quality_notes.append(
            "Trend request fell back to Executive Summary because no safe time field was available."
        )

    block = _synthesized_block(
        block_id="legacy-primary",
        title="Primary analysis",
        question_answered=intent_brief.success_question,
        analysis_type=intent_brief.analysis_type,
        primary_measure=primary_measure,
        comparison_measure=comparison_measure,
        grouping_dimension=primary_dimension,
        time_field=primary_time_field,
        selection_reason="Derived from the legacy intent brief and validated against the semantic model.",
    )

    return ReportContract(
        session_id=session_id,
        status="confirmed",
        raw_prompt=intent_brief.raw_prompt,
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        safe_fields=safe_fields,
        business_question=intent_brief.success_question,
        decision_summary=intent_brief.success_question,
        audience=intent_brief.audience,
        analysis_type=intent_brief.analysis_type,
        recommended_archetype=recommended_archetype,
        primary_measure=primary_measure,
        comparison_measure=comparison_measure,
        primary_dimension=primary_dimension,
        primary_time_field=primary_time_field,
        what_i_heard=[intent_brief.success_question],
        what_will_be_built=[block.question_answered],
        analysis_blocks=[block],
        quality_notes=quality_notes,
        caveats=list(intent_brief.constraints),
        strategy_provider="legacy",
        strategy_model="deterministic-intent-bridge",
    )


def _coerce_storyboard_bundle(
    *,
    session_id: str,
    semantic_model: SemanticModel,
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
    report_contract: ReportContract | None,
    intent_brief: IntentBrief | None,
) -> tuple[ReportIntent, ReportStoryboard, ReportContract]:
    if report_contract is not None:
        if not report_contract.analysis_blocks and intent_brief is not None:
            report_contract = legacy_report_contract_from_intent(
                session_id=session_id,
                semantic_model=semantic_model,
                intent_brief=intent_brief,
                safe_fields=report_contract.safe_fields
                or list(
                    dict.fromkeys(
                        [
                            *[item.name for item in semantic_model.measures],
                            *[item.name for item in semantic_model.dimensions],
                            *[item.name for item in semantic_model.time_fields],
                        ]
                    )
                ),
            )
        hydrated_intent = report_intent or report_contract_planner.build_report_intent(report_contract)
        hydrated_storyboard = (
            report_storyboard
            if report_storyboard is not None and report_storyboard.blocks
            else report_contract_planner.build_report_storyboard(report_contract)
        )
        return (
            hydrated_intent,
            hydrated_storyboard,
            report_contract,
        )

    if intent_brief is None:
        raise ValueError("A confirmed storyboard or legacy intent brief is required to build the report plan.")

    safe_fields = list(
        dict.fromkeys(
            [
                *[item.name for item in semantic_model.measures],
                *[item.name for item in semantic_model.dimensions],
                *[item.name for item in semantic_model.time_fields],
            ]
        )
    )
    legacy_contract = legacy_report_contract_from_intent(
        session_id=session_id,
        semantic_model=semantic_model,
        intent_brief=intent_brief,
        safe_fields=safe_fields,
    )
    return (
        report_contract_planner.build_report_intent(legacy_contract),
        report_contract_planner.build_report_storyboard(legacy_contract),
        legacy_contract,
    )


def _metric_spec_from_field(
    field_name: str | None,
    *,
    semantic_model: SemanticModel,
    question: str,
    comparison: bool = False,
    preferred_aggregation: str | None = None,
) -> MetricSpec:
    if _is_row_count_measure(field_name) or not field_name:
        return MetricSpec(
            name="Record Count" if not comparison else "Comparison Count",
            metric_key="raw:record_count:count",
            description="Count of rows in scope for this storyboard section.",
            metric_kind="raw",
            semantic_group="volume",
            source_fields=[],
            aggregation="count",
            formula="count_rows()",
            aggregation_reason="Row counts are always computed with count_rows().",
            semantic_validity="valid",
            selection_confidence="high",
        )
    aggregation, aggregation_reason, semantic_validity = _selected_aggregation(
        field_name,
        semantic_model,
        question=question,
    )
    field, _ = _metric_semantic_validity(field_name, semantic_model)
    allowed = list(getattr(field, "allowed_aggregations", []) or []) if field is not None else []
    if preferred_aggregation and preferred_aggregation in allowed:
        aggregation = preferred_aggregation
        aggregation_reason = f"{field_name} uses the operator-selected aggregation '{preferred_aggregation}' because it is semantically allowed for this field."
    if semantic_validity == "invalid":
        return MetricSpec(
            name="Record Count" if not comparison else "Comparison Count",
            metric_key="raw:record_count:count",
            description=(
                f"{_humanize(field_name)} is identifier-like or non-aggregatable, so the planner fell back to row count."
            ),
            metric_kind="raw",
            semantic_group="volume",
            source_fields=[],
            aggregation="count",
            formula="count_rows()",
            aggregation_reason=aggregation_reason,
            semantic_validity="invalid",
            selection_confidence="medium",
        )
    return MetricSpec(
        name=_humanize(field_name),
        metric_key=_metric_key(
            field_name=field_name,
            metric_id=None,
            aggregation=aggregation,
            metric_kind="raw",
        ),
        description=(
            f"{'Comparison' if comparison else 'Primary'} metric for this storyboard section."
        ),
        metric_kind="raw",
        source_fields=[field_name],
        semantic_group=_semantic_group(field_name, question),
        aggregation=aggregation,  # type: ignore[arg-type]
        formula=f"{aggregation}({field_name})",
        aggregation_reason=aggregation_reason,
        semantic_validity=semantic_validity,
        selection_confidence="medium" if comparison else "high",
    )


def _metric_spec_from_block(
    block: StoryboardBlock,
    semantic_model: SemanticModel,
    *,
    question: str,
) -> MetricSpec:
    derived_metric = _derived_metric_for_block(semantic_model, block)
    if derived_metric is not None:
        return MetricSpec(
            name=derived_metric.title,
            metric_key=_metric_key(
                field_name=None,
                metric_id=derived_metric.metric_id,
                aggregation=derived_metric.aggregation,
                metric_kind="derived",
            ),
            description=derived_metric.description,
            metric_kind="derived",
            metric_id=derived_metric.metric_id,
            semantic_group=_semantic_group(
                derived_metric.metric_id,
                derived_metric.title,
                question,
                *(derived_metric.source_fields or []),
            ),
            source_fields=list(derived_metric.source_fields),
            source_field_map=dict(derived_metric.source_field_map),
            match_values=list(derived_metric.match_values),
            aggregation=derived_metric.aggregation,
            formula_kind=derived_metric.formula_kind,
            formula=derived_metric.formula_hint,
            unit=derived_metric.unit,
            exclusion_rules=list(derived_metric.exclusion_rules),
            aggregation_reason="A derived metric matched the report question and has an explicit deterministic formula.",
            semantic_validity="valid",
            selection_confidence=derived_metric.confidence,
        )
    return _metric_spec_from_field(
        block.primary_measure,
        semantic_model=semantic_model,
        question=question,
        preferred_aggregation=block.preferred_aggregation,
    )


def _section_type_for_block(
    block: StoryboardBlock,
    primary_metric: MetricSpec,
    *,
    semantic_model: SemanticModel,
) -> str:
    primary_field = block.primary_measure or (primary_metric.source_fields[0] if primary_metric.source_fields else None)
    semantic_field = _semantic_field_lookup(semantic_model).get(primary_field) if primary_field else None
    visual_kind = report_visual_registry.normalize_visual_kind(block.recommended_visual)
    if visual_kind in {"kpi_card", "multi_kpi_panel", "kpi_trend", "kpi_variance", "bullet_chart", "progress_bar", "traffic_light"}:
        return "hero_kpi"
    if block.breakout_dimension and block.grouping_dimension:
        return "hierarchical_breakdown"
    if block.top_n:
        return "ranked_comparison"
    if block.time_field:
        return "trend"
    if visual_kind in {"standard_table", "matrix_table", "heatmap_table"}:
        return "evidence"
    if semantic_field is not None and getattr(semantic_field, "distribution_only", False):
        return "distribution_breakdown"
    return "primary_analysis"


def _sort_rule_for_block(block: StoryboardBlock) -> str:
    if block.time_field:
        return "time_asc"
    return "value_desc"


def _visual_spec_from_candidate(
    block: StoryboardBlock,
    semantic_model: SemanticModel,
    candidate,
    *,
    selected_kind: str,
    is_selected: bool,
) -> VisualSpec:
    visual_kind = report_visual_registry.normalize_visual_kind(candidate.kind)
    validation_status = "validated"
    validation_notes: list[str] = []
    if visual_kind == "standard_table" and candidate.kind not in {"standard_table", "table"}:
        validation_status = "fallback"
        validation_notes.append(f"Storyboard visual '{candidate.kind}' normalized to '{visual_kind}'.")
    if not is_selected:
        validation_notes.append("Validated alternate visual available on the report surface.")
    return VisualSpec(
        title=block.title,
        kind=visual_kind,
        section_id=block.block_id,
        question_answered=block.question_answered,
        metric_names=[
            _primary_metric_label(block, semantic_model),
            *(
                [_humanize(block.comparison_measure)]
                if block.comparison_measure and not _is_row_count_measure(block.comparison_measure)
                else []
            ),
        ],
        dimension_names=[
            item
            for item in [block.grouping_dimension, block.breakout_dimension, block.time_field]
            if item
        ],
        grouping=block.grouping_dimension,
        breakout=block.breakout_dimension,
        sort_rule=_sort_rule_for_block(block),
        top_n=block.top_n,
        filters=list(block.filters),
        visual_rationale=candidate.reason or block.selection_reason,
        visual_candidates=list(block.visual_candidates),
        curated_validated_visuals=list(block.curated_validated_visuals or block.visual_candidates),
        advanced_validated_visuals=list(block.advanced_validated_visuals),
        selected_visual=report_visual_registry.normalize_visual_kind(selected_kind),
        stack_mode="percent" if visual_kind == "percent_stacked_bar" else "stacked" if visual_kind in {"stacked_bar_chart", "stacked_area_chart"} else None,
        orientation="horizontal" if visual_kind in {"horizontal_bar", "lollipop_chart", "butterfly_chart"} else "vertical",
        sort_key=_primary_metric_label(block, semantic_model),
        visual_selection_reason=candidate.reason or block.selection_reason,
        validation_status=validation_status,
        validation_notes=validation_notes,
        renderer_family=getattr(candidate, "renderer_family", None) or report_visual_registry.renderer_family_for_kind(visual_kind),
        supports_chart=bool(getattr(candidate, "supports_chart", False) or report_visual_registry.supports_chart(visual_kind)),
        supports_table=bool(getattr(candidate, "supports_table", False) or report_visual_registry.supports_table(visual_kind)),
        is_selected=is_selected,
        notes=[
            "Visual type selected deterministically from the storyboard block and available data shape.",
        ],
        context_note=block.question_answered,
        limit=block.top_n or 8,
    )


def _visual_specs_for_block(block: StoryboardBlock, semantic_model: SemanticModel) -> tuple[list[VisualSpec], str]:
    candidates = list(block.curated_validated_visuals or block.visual_candidates)
    if not candidates:
        candidates = report_visual_registry.default_visual_candidates(
            question=block.question_answered,
            metric_kind=block.metric_kind,
            primary_measure=block.primary_measure,
            comparison_measure=block.comparison_measure,
            grouping_dimension=block.grouping_dimension,
            time_field=block.time_field,
            breakout_dimension=block.breakout_dimension,
            top_n=block.top_n,
        )
    curated_kinds = {
        report_visual_registry.normalize_visual_kind(candidate.kind)
        for candidate in (block.curated_validated_visuals or candidates)
    }

    deduped = []
    seen: set[str] = set()
    preferred_kind = report_visual_registry.normalize_visual_kind(block.recommended_visual)
    for candidate in candidates:
        normalized = report_visual_registry.normalize_visual_kind(candidate.kind)
        if normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(candidate.model_copy(update={"kind": normalized}))
    if preferred_kind not in seen:
        deduped.insert(
            0,
            report_visual_registry._candidate(
                preferred_kind,
                "Preferred visual from the confirmed storyboard.",
                "medium",
            ),
        )

    question_tokens = _prompt_tokens(block.question_answered)
    ranking_focus = bool(
        block.grouping_dimension and question_tokens & {"which", "largest", "biggest", "highest", "lowest", "top", "bottom", "longest", "shortest"}
    )
    composition_focus = bool(
        question_tokens & {"mix", "share", "composition", "percent", "distribution", "disposition", "follow", "follows"}
    )
    should_replace_generic_bar_chart = preferred_kind == "bar_chart" and (ranking_focus or bool(block.breakout_dimension))

    selected_kind = preferred_kind
    if not report_visual_registry.supports_chart(selected_kind) or should_replace_generic_bar_chart:
        if block.breakout_dimension:
            chart_preference = (
                {
                    "percent_stacked_bar": 0,
                    "stacked_bar_chart": 1,
                    "grouped_bar_chart": 2,
                    "stacked_area_chart": 3,
                    "line_chart": 3,
                    "area_chart": 3,
                    "horizontal_bar": 4,
                    "lollipop_chart": 4,
                    "bar_chart": 5,
                }
                if composition_focus
                else {
                    "grouped_bar_chart": 0,
                    "stacked_bar_chart": 1,
                    "percent_stacked_bar": 2,
                    "stacked_area_chart": 3,
                    "line_chart": 3,
                    "area_chart": 3,
                    "horizontal_bar": 4,
                    "lollipop_chart": 4,
                    "bar_chart": 5,
                }
            )
        elif block.grouping_dimension:
            chart_preference = {
                "horizontal_bar": 0,
                "grouped_bar_chart": 1,
                "lollipop_chart": 2,
                "bar_chart": 3,
                "dot_plot": 4,
                "dumbbell_chart": 5,
                "waterfall_chart": 6,
                "butterfly_chart": 7,
                "line_chart": 8,
                "area_chart": 9,
            }
        else:
            chart_preference = {
                "line_chart": 0,
                "area_chart": 1,
                "bar_chart": 2,
                "horizontal_bar": 3,
                "waterfall_chart": 4,
            }
        chartable = min(
            (candidate for candidate in deduped if getattr(candidate, "supports_chart", False)),
            key=lambda candidate: (
                chart_preference.get(
                    report_visual_registry.normalize_visual_kind(candidate.kind),
                    10,
                ),
                0 if getattr(candidate, "supports_chart", False) else 1,
            ),
            default=None,
        )
        if chartable is not None:
            selected_kind = report_visual_registry.normalize_visual_kind(chartable.kind)

    ordered_candidates = sorted(
        deduped,
        key=lambda candidate: (
            0 if report_visual_registry.normalize_visual_kind(candidate.kind) == selected_kind else 1,
            0 if getattr(candidate, "supports_chart", False) else 1,
        ),
    )[:4]
    visuals = [
        _visual_spec_from_candidate(
            block,
            semantic_model,
            candidate.model_copy(
                update={
                    "tier": "curated" if report_visual_registry.normalize_visual_kind(candidate.kind) in curated_kinds else "advanced",
                }
            ),
            selected_kind=selected_kind,
            is_selected=report_visual_registry.normalize_visual_kind(candidate.kind) == selected_kind,
        )
        for candidate in ordered_candidates
    ]
    return visuals, selected_kind

def _comparison_metric_should_split(
    block: StoryboardBlock,
    semantic_model: SemanticModel,
    *,
    question: str | None = None,
) -> bool:
    if not block.comparison_measure or _is_row_count_measure(block.comparison_measure):
        return False
    if question:
        question_tokens = _prompt_tokens(question)
        if {"breakdown", "distribution", "profile", "mix", "segment", "within"} & question_tokens:
            return True
    field, validity = _metric_semantic_validity(block.comparison_measure, semantic_model)
    if field is None:
        return False
    if validity == "invalid":
        return True
    return bool(getattr(field, "distribution_only", False))


def _secondary_section_for_comparison(
    *,
    block: StoryboardBlock,
    semantic_model: SemanticModel,
    report_intent: ReportIntent | None,
    storyboard_caveats: list[str],
) -> SectionSpec | None:
    comparison_question = (
        f"How does {_humanize(block.comparison_measure)} vary across {_humanize(block.grouping_dimension)}?"
        if block.comparison_measure and block.grouping_dimension
        else f"What does the {_humanize(block.comparison_measure)} distribution look like?"
        if block.comparison_measure
        else None
    )
    split_question = report_intent.operator_question if report_intent else comparison_question
    if not _comparison_metric_should_split(block, semantic_model, question=split_question):
        return None
    comparison_measure = block.comparison_measure
    if not comparison_measure:
        return None
    metric = _metric_spec_from_field(
        comparison_measure,
        semantic_model=semantic_model,
        question=comparison_question,
        comparison=True,
        preferred_aggregation="average",
    )
    selection = report_visual_registry.resolve_visual_selection(
        preferred_kind="horizontal_bar" if block.grouping_dimension else "standard_table",
        proposed_candidates=report_visual_registry.default_visual_candidates(
            question=comparison_question,
            metric_kind=metric.metric_kind,
            primary_measure=comparison_measure,
            comparison_measure=None,
            grouping_dimension=block.grouping_dimension,
            time_field=block.time_field,
            breakout_dimension=None,
            top_n=block.top_n,
        ),
        question=comparison_question,
        metric_kind=metric.metric_kind,
        primary_measure=comparison_measure,
        comparison_measure=None,
        grouping_dimension=block.grouping_dimension,
        time_field=block.time_field,
        breakout_dimension=None,
        top_n=block.top_n,
    )
    candidate_block = block.model_copy(
        update={
            "recommended_visual": selection.selected_kind,
            "visual_candidates": selection.curated_candidates,
            "curated_validated_visuals": selection.curated_candidates,
            "advanced_validated_visuals": selection.advanced_candidates,
            "selection_reason": (
                f"{_humanize(comparison_measure)} is safer as its own distribution-style section than as a summed comparison KPI. {selection.reason}"
            ).strip(),
            "visual_validation_notes": selection.validation_notes,
            "comparison_measure": None,
            "primary_measure": comparison_measure,
            "breakout_dimension": None,
        }
    )
    visuals, selected_visual = _visual_specs_for_block(candidate_block, semantic_model)
    return SectionSpec(
        section_id=f"{block.block_id}-secondary-{comparison_measure}",
        section_type="distribution_breakdown",
        surface="report",
        title=f"{_humanize(comparison_measure)} breakdown",
        objective=f"Show the secondary attribute view for {_humanize(comparison_measure)} without forcing it into the main KPI slot.",
        question_answered=comparison_question,
        why_this_section_exists=(
            f"The prompt implied a secondary {_humanize(comparison_measure)} angle. It is more meaningful as its own section than as a comparison KPI."
        ),
        selected_visual=selected_visual,
        visual_candidates=list(selection.curated_candidates),
        curated_validated_visuals=list(selection.curated_candidates),
        advanced_validated_visuals=list(selection.advanced_candidates),
        visual_selection_reason=candidate_block.selection_reason,
        metrics=[metric],
        visuals=visuals,
        caveats=list(storyboard_caveats[:2]),
    )


def build_report_plan(
    *,
    session_id: str,
    profile: DatasetProfile,
    semantic_model: SemanticModel,
    report_intent: ReportIntent | None = None,
    report_storyboard: ReportStoryboard | None = None,
    report_contract: ReportContract | None = None,
    intent_brief: IntentBrief | None = None,
    methodology_summary: AuditMethodologySummary | None = None,
) -> ReportPlan:
    report_intent, report_storyboard, report_contract = _coerce_storyboard_bundle(
        session_id=session_id,
        semantic_model=semantic_model,
        report_intent=report_intent,
        report_storyboard=report_storyboard,
        report_contract=report_contract,
        intent_brief=intent_brief,
    )

    blocks = report_storyboard.blocks or report_contract.analysis_blocks
    report_mode = _report_mode(report_intent, report_storyboard, report_contract)
    if not blocks:
        raise ValueError("The confirmed storyboard does not contain any analysis blocks.")

    normalized_blocks: list[StoryboardBlock] = []
    fallback_reason: str | None = None
    for block in blocks:
        selection = report_visual_registry.resolve_visual_selection(
            preferred_kind=block.recommended_visual,
            proposed_candidates=[
                *(block.curated_validated_visuals or block.visual_candidates),
                *block.advanced_validated_visuals,
            ],
            question=_question_context(block, report_intent),
            metric_kind=block.metric_kind,
            primary_measure=block.primary_measure,
            comparison_measure=block.comparison_measure,
            grouping_dimension=block.grouping_dimension,
            time_field=block.time_field,
            breakout_dimension=block.breakout_dimension,
            top_n=block.top_n,
        )
        if selection.status == "fallback":
            fallback_reason = (
                fallback_reason
                or f"One or more storyboard visuals were downgraded for safety: {' '.join(selection.validation_notes[:2])}"
            )
        normalized_blocks.append(
            block.model_copy(
                update={
                    "recommended_visual": selection.selected_kind,
                    "visual_candidates": selection.curated_candidates,
                    "curated_validated_visuals": selection.curated_candidates,
                    "advanced_validated_visuals": selection.advanced_candidates,
                    "selection_reason": _combine_selection_reasons(block.selection_reason, selection.reason),
                    "visual_validation_notes": selection.validation_notes,
                }
            )
        )
    blocks = normalized_blocks

    selected_archetype = report_contract.recommended_archetype
    if report_contract.analysis_type == "trend" and not blocks[0].time_field:
        selected_archetype = "Executive Summary"
        fallback_reason = "Trend request fell back to Executive Summary because no safe time field was available."

    sections: list[SectionSpec] = []
    for block_index, block in enumerate(blocks):
        question = _question_context(block, report_intent)
        primary_metric = _metric_spec_from_block(block, semantic_model, question=question)
        if block_index == 0:
            mismatch_reason = report_contract_planner._question_metric_mismatch_reason(
                question,
                metric_kind=primary_metric.metric_kind,
                primary_measure=block.primary_measure or report_contract.primary_measure,
            )
            if mismatch_reason:
                raise ValueError(
                    f"{mismatch_reason} Confirm a derived KPI or revise the question before generating the report."
                )
        secondary_section = _secondary_section_for_comparison(
            block=block,
            semantic_model=semantic_model,
            report_intent=report_intent,
            storyboard_caveats=report_storyboard.caveats,
        )
        metrics = [
            primary_metric,
            *(
                [
                    _metric_spec_from_field(
                        block.comparison_measure,
                        semantic_model=semantic_model,
                        question=question,
                        comparison=True,
                        preferred_aggregation=block.preferred_aggregation,
                    )
                ]
                if (
                    block.comparison_measure
                    and block.comparison_measure != block.primary_measure
                    and secondary_section is None
                )
                else []
            ),
        ]
        visuals, selected_visual = _visual_specs_for_block(block, semantic_model)
        section_type = _section_type_for_block(block, primary_metric, semantic_model=semantic_model)
        semantic_group = primary_metric.semantic_group or _semantic_group(
            block.primary_measure,
            block.metric_id,
            block.question_answered,
            report_intent.operator_question if report_intent else None,
        )
        relevance_score, relevance_reason = _section_relevance(
            report_mode=report_mode,
            block=block,
            section_type=section_type,
            semantic_group=semantic_group,
            metric=primary_metric,
            question=question,
        )
        sections.append(
            SectionSpec(
                section_id=block.block_id,
                section_type=section_type,
                surface="trust" if section_type == "evidence" else "report",
                title=_clean_section_title(block.title, fallback=block.question_answered),
                objective=_clean_selection_reason(block.selection_reason) or "This section keeps the report aligned to the stated question.",
                question_answered=block.question_answered,
                why_this_section_exists=(
                    _clean_selection_reason(block.selection_reason) or "This section keeps the report aligned to the stated question."
                ),
                audience_fit=report_mode,
                relevance_score=relevance_score,
                question_match_score=relevance_score,
                relevance_reason=relevance_reason,
                semantic_group=semantic_group,
                selected_visual=selected_visual,
                visual_candidates=list(block.visual_candidates),
                curated_validated_visuals=list(block.curated_validated_visuals or block.visual_candidates),
                advanced_validated_visuals=list(block.advanced_validated_visuals),
                visual_selection_reason=(
                    _clean_selection_reason(block.selection_reason) or "This visual keeps the section aligned to the stated question."
                ),
                metrics=metrics,
                visuals=visuals,
                caveats=list(report_storyboard.caveats[:2]),
            )
        )
        if secondary_section is not None:
            secondary_metric = secondary_section.metrics[0] if secondary_section.metrics else primary_metric
            secondary_group = secondary_section.semantic_group or secondary_metric.semantic_group or _semantic_group(
                block.comparison_measure,
                secondary_metric.metric_id,
                secondary_section.question_answered,
                report_intent.operator_question if report_intent else None,
            )
            secondary_score, secondary_reason = _section_relevance(
                report_mode=report_mode,
                block=block,
                section_type=secondary_section.section_type,
                semantic_group=secondary_group,
                metric=secondary_metric,
                question=secondary_section.question_answered or question,
            )
            sections.append(
                secondary_section.model_copy(
                    update={
                        "audience_fit": report_mode,
                        "relevance_score": secondary_score,
                        "question_match_score": secondary_score,
                        "relevance_reason": secondary_reason,
                        "semantic_group": secondary_group,
                    }
                )
            )

    sections = _apply_mode_section_limits(sections, report_mode)

    assumptions = [
        f"Row meaning: {profile.row_meaning}.",
        f"Grain: {semantic_model.grain}.",
        f"Storyboard sections: {len(sections)}.",
    ]
    if methodology_summary and methodology_summary.repair_summary:
        assumptions.append("Repair actions were reviewed before deterministic report computation.")
    if report_contract.quality_notes:
        assumptions.extend(report_contract.quality_notes[:2])

    primary_block = blocks[0]
    return ReportPlan(
        session_id=session_id,
        archetype=selected_archetype,
        audience_mode=_audience_mode(report_intent.audience),
        report_mode=report_mode,
        story_title=report_storyboard.story_title or report_contract.story_title or report_intent.story_title or selected_archetype,
        story_subtitle=report_storyboard.subtitle or report_intent.operator_question,
        primary_metric_kind=primary_block.metric_kind,
        primary_metric_id=primary_block.metric_id,
        primary_formula_hint=primary_block.formula_hint or report_contract.primary_formula_hint,
        primary_metric_unit=primary_block.unit or report_contract.primary_metric_unit,
        primary_measure=primary_block.primary_measure or report_contract.primary_measure,
        comparison_measure=primary_block.comparison_measure or report_contract.comparison_measure,
        primary_dimension=primary_block.grouping_dimension or report_contract.primary_dimension,
        primary_time_field=primary_block.time_field or report_contract.primary_time_field,
        fallback_reason=fallback_reason,
        sections=sections,
        narrative_goals=[
            report_intent.operator_question,
            report_intent.decision_summary,
            *report_intent.what_will_be_built[:3],
        ],
        assumptions=assumptions[:8],
    )
