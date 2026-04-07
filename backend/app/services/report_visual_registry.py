from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.models.contracts import ConfidenceLevel, ReportVisualKind, VisualChoiceCandidate

ROW_COUNT_MEASURE = "record_count"

VISUAL_KIND_ALIASES: dict[str, ReportVisualKind] = {
    "table": "standard_table",
    "hierarchical_table": "matrix_table",
    "kpi_row": "multi_kpi_panel",
    "butterfly": "butterfly_chart",
    "butterfly chart": "butterfly_chart",
}

EXECUTIVE_DASHBOARD_VISUALS: list[ReportVisualKind] = [
    "kpi_card",
    "multi_kpi_panel",
    "kpi_trend",
    "kpi_variance",
    "bullet_chart",
    "progress_bar",
    "traffic_light",
    "bar_chart",
    "horizontal_bar",
    "grouped_bar_chart",
    "stacked_bar_chart",
    "percent_stacked_bar",
    "lollipop_chart",
    "dot_plot",
    "dumbbell_chart",
    "butterfly_chart",
    "line_chart",
    "multi_line_chart",
    "area_chart",
    "stacked_area_chart",
    "sparkline",
    "rolling_average_chart",
    "run_chart",
    "calendar_heatmap",
    "histogram",
    "box_plot",
    "percentile_chart",
    "scatter_plot",
    "bubble_chart",
    "scatter_trend",
    "correlation_heatmap",
    "donut_chart",
    "treemap",
    "waterfall_chart",
    "funnel_chart",
    "ranked_table",
    "matrix_table",
    "heatmap_table",
    "standard_table",
]

VISUAL_REGISTRY: dict[ReportVisualKind, dict[str, object]] = {
    "kpi_card": {"family": "kpi", "renderer": "kpi", "requires_metric": True},
    "multi_kpi_panel": {"family": "kpi", "renderer": "kpi", "requires_metric": True},
    "kpi_trend": {"family": "kpi", "renderer": "echarts", "requires_time": True},
    "kpi_variance": {"family": "kpi", "renderer": "kpi", "requires_metric": True},
    "bullet_chart": {"family": "kpi", "renderer": "kpi", "requires_metric": True},
    "progress_bar": {"family": "kpi", "renderer": "kpi", "requires_metric": True},
    "traffic_light": {"family": "kpi", "renderer": "kpi", "requires_metric": True},
    "bar_chart": {"family": "comparison", "renderer": "echarts", "requires_grouping": True},
    "horizontal_bar": {"family": "comparison", "renderer": "echarts", "requires_grouping": True},
    "grouped_bar_chart": {"family": "comparison", "renderer": "echarts", "requires_grouping": True, "requires_series": True},
    "stacked_bar_chart": {"family": "comparison", "renderer": "echarts", "requires_grouping": True, "requires_series": True},
    "percent_stacked_bar": {"family": "comparison", "renderer": "echarts", "requires_grouping": True, "requires_series": True},
    "lollipop_chart": {"family": "comparison", "renderer": "echarts", "requires_grouping": True},
    "dot_plot": {"family": "comparison", "renderer": "echarts", "requires_grouping": True},
    "dumbbell_chart": {"family": "comparison", "renderer": "echarts", "requires_grouping": True, "requires_series": True},
    "butterfly_chart": {"family": "comparison", "renderer": "echarts", "requires_grouping": True, "requires_series": True, "requires_paired_series": True},
    "line_chart": {"family": "trend", "renderer": "echarts", "requires_time": True},
    "multi_line_chart": {"family": "trend", "renderer": "echarts", "requires_time": True, "requires_series": True},
    "area_chart": {"family": "trend", "renderer": "echarts", "requires_time": True},
    "stacked_area_chart": {"family": "trend", "renderer": "echarts", "requires_time": True, "requires_series": True},
    "sparkline": {"family": "trend", "renderer": "echarts", "requires_time": True},
    "rolling_average_chart": {"family": "trend", "renderer": "echarts", "requires_time": True},
    "run_chart": {"family": "trend", "renderer": "echarts", "requires_time": True},
    "calendar_heatmap": {"family": "trend", "renderer": "echarts", "requires_time": True},
    "histogram": {"family": "distribution", "renderer": "echarts", "requires_distribution": True},
    "box_plot": {"family": "distribution", "renderer": "echarts", "requires_distribution": True},
    "percentile_chart": {"family": "distribution", "renderer": "echarts", "requires_distribution": True},
    "scatter_plot": {"family": "relationship", "renderer": "echarts", "requires_relationship": True},
    "bubble_chart": {"family": "relationship", "renderer": "echarts", "requires_relationship": True, "uses_size": True},
    "scatter_trend": {"family": "relationship", "renderer": "echarts", "requires_relationship": True},
    "correlation_heatmap": {"family": "relationship", "renderer": "echarts", "requires_relationship": True},
    "donut_chart": {"family": "composition", "renderer": "echarts", "requires_grouping": True},
    "treemap": {"family": "composition", "renderer": "echarts", "requires_grouping": True},
    "waterfall_chart": {"family": "composition", "renderer": "echarts", "requires_waterfall": True},
    "funnel_chart": {"family": "process", "renderer": "echarts", "requires_funnel": True},
    "ranked_table": {"family": "table", "renderer": "table", "requires_grouping": True},
    "matrix_table": {"family": "table", "renderer": "table", "requires_matrix": True},
    "heatmap_table": {"family": "table", "renderer": "table", "requires_matrix": True},
    "standard_table": {"family": "table", "renderer": "table"},
    "table": {"family": "table", "renderer": "table"},
    "hierarchical_table": {"family": "table", "renderer": "table", "requires_matrix": True},
    "kpi_row": {"family": "kpi", "renderer": "kpi", "requires_metric": True},
}

CURATED_VISUAL_LIMIT = 4
ADVANCED_VISUAL_LIMIT = 8


@dataclass(frozen=True)
class ResolvedVisualSelection:
    selected_kind: ReportVisualKind
    curated_candidates: list[VisualChoiceCandidate]
    advanced_candidates: list[VisualChoiceCandidate]
    reason: str
    status: str
    validation_notes: list[str]

PATIENT_SEGMENT_FIELD_TOKENS: dict[str, int] = {
    "sex": 45,
    "gender": 45,
    "age": 42,
    "payer": 34,
    "payor": 34,
    "insurance": 34,
    "arrival": 28,
    "mode": 28,
    "chief": 24,
    "complaint": 24,
    "race": 20,
    "ethnicity": 20,
    "language": 18,
}


def normalize_visual_kind(kind: str | None) -> ReportVisualKind:
    rendered = (kind or "").strip().lower()
    if not rendered:
        return "standard_table"
    return VISUAL_KIND_ALIASES.get(rendered, rendered)  # type: ignore[return-value]


def available_visual_kinds() -> list[ReportVisualKind]:
    return list(EXECUTIVE_DASHBOARD_VISUALS)


def renderer_family_for_kind(kind: str | None) -> str:
    normalized = normalize_visual_kind(kind)
    rules = VISUAL_REGISTRY.get(normalized, {})
    return str(rules.get("renderer") or "table")


def supports_chart(kind: str | None) -> bool:
    return renderer_family_for_kind(kind) in {"echarts", "kpi"}


def supports_table(kind: str | None) -> bool:
    return renderer_family_for_kind(kind) == "table"


def _question_tokens(question: str | None) -> set[str]:
    return {
        token
        for token in "".join(char if char.isalnum() else " " for char in (question or "").lower()).split()
        if token
    }


def _has_patient_segment_intent(question: str | None) -> bool:
    tokens = _question_tokens(question)
    return bool(tokens & {"patient", "patients", "segment", "segments", "cohort", "cohorts", "demographic", "demographics"})


def patient_segment_dimension_score(field_name: str | None, question: str | None) -> int:
    if not field_name:
        return 0
    lowered = field_name.lower()
    score = 0
    for token, weight in PATIENT_SEGMENT_FIELD_TOKENS.items():
        if token in lowered:
            score += weight
    if _has_patient_segment_intent(question):
        if any(token in lowered for token in ("facility", "site", "department", "dept", "location")):
            score -= 40
        if score:
            score += 20
    return score


def _candidate(
    kind: ReportVisualKind,
    reason: str,
    confidence: ConfidenceLevel = "medium",
    *,
    tier: str = "curated",
    validation_rationale: str | None = None,
) -> VisualChoiceCandidate:
    normalized = normalize_visual_kind(kind)
    return VisualChoiceCandidate(
        kind=normalized,
        reason=reason,
        confidence=confidence,
        tier=tier,  # type: ignore[arg-type]
        validation_rationale=validation_rationale or reason,
        renderer_family=renderer_family_for_kind(normalized),
        supports_chart=supports_chart(normalized),
        supports_table=supports_table(normalized),
    )


def default_visual_candidates(
    *,
    question: str | None,
    metric_kind: str = "raw",
    primary_measure: str | None,
    comparison_measure: str | None,
    grouping_dimension: str | None,
    time_field: str | None,
    breakout_dimension: str | None,
    top_n: int | None,
) -> list[VisualChoiceCandidate]:
    tokens = _question_tokens(question)
    candidates: list[VisualChoiceCandidate] = []
    is_row_count = bool(primary_measure and primary_measure.lower() == ROW_COUNT_MEASURE)
    has_distribution = metric_kind == "derived" or (primary_measure is not None and not is_row_count)
    has_series = bool(comparison_measure and comparison_measure != primary_measure) or bool(breakout_dimension)
    ranking_focus = bool(grouping_dimension and tokens & {"which", "largest", "biggest", "highest", "lowest", "top", "bottom", "longest", "shortest"})
    explicit_trend_focus = bool(tokens & {"trend", "trending", "monthly", "weekly", "daily"} or {"over", "time"} <= tokens)
    prefer_grouped_comparison = ranking_focus and not explicit_trend_focus
    composition_focus = bool(tokens & {"mix", "share", "composition", "percent", "distribution", "disposition", "follow", "follows"})

    if grouping_dimension and breakout_dimension:
        candidates.extend(
            [
                *(
                    [
                        _candidate(
                            "grouped_bar_chart",
                            "Grouped bars keep the highest-impact category pairs readable for ranked hotspot questions.",
                            "high",
                        ),
                        _candidate(
                            "stacked_bar_chart",
                            "A stacked bar keeps totals visible while still showing the nested composition.",
                            "high",
                        ),
                    ]
                    if prefer_grouped_comparison and not composition_focus
                    else [
                        _candidate("percent_stacked_bar", "A percent-stacked comparison shows composition within each primary group.", "high"),
                        _candidate("stacked_bar_chart", "A stacked bar keeps category totals and composition visible together.", "high"),
                    ]
                ),
                _candidate("matrix_table", "A matrix keeps a nested grouped breakdown auditable when there are many combinations.", "medium"),
                _candidate("heatmap_table", "A heatmap table surfaces two-dimensional intensity clearly when many group pairs exist.", "medium"),
                *(
                    [_candidate("percent_stacked_bar", "A percent-stacked comparison shows composition within each primary group.", "medium")]
                    if prefer_grouped_comparison and not composition_focus
                    else []
                ),
            ]
        )
    elif grouping_dimension and has_series:
        if prefer_grouped_comparison:
            candidates.extend(
                [
                    _candidate(
                        "horizontal_bar",
                        "A ranked horizontal bar keeps the primary grouped comparison readable even when a secondary series exists.",
                        "high",
                    ),
                    _candidate(
                        "grouped_bar_chart",
                        "Grouped bars keep the paired measures visible while preserving the ranked segment order.",
                        "high",
                    ),
                ]
            )
        if {"relationship", "driver", "drivers", "vs", "versus", "correlation"} & tokens:
            candidates.extend(
                [
                    _candidate("scatter_trend", "A scatter with trend line is appropriate when the question is about drivers or relationship.", "high"),
                    _candidate("scatter_plot", "Scatter is the clearest default for a two-measure relationship.", "high"),
                    _candidate("bubble_chart", "Bubble adds size context when segment size matters.", "medium"),
                ]
            )
        candidates.extend(
            [
                _candidate("grouped_bar_chart", "Grouped bars compare two measures across the same segments.", "high"),
                _candidate("dumbbell_chart", "Dumbbell charts emphasize gaps between paired measures for each segment.", "medium"),
                _candidate(
                    "butterfly_chart",
                    "A butterfly chart is strong when exactly two comparable series should mirror against the same segments.",
                    "medium",
                    tier="advanced",
                ),
                _candidate("dot_plot", "Dot plots provide a cleaner comparison when exact position matters more than filled bars.", "medium"),
                _candidate("ranked_table", "A ranked table is a safe fallback when the comparison is dense or auditability matters.", "medium"),
            ]
        )
    elif grouping_dimension:
        if {"mix", "share", "composition", "breakdown"} & tokens:
            candidates.extend(
                [
                    _candidate("donut_chart", "A donut can work for a simple part-to-whole category mix.", "medium"),
                    _candidate("treemap", "Treemap is useful when category mix needs a compact part-to-whole view.", "medium"),
                ]
            )
        candidates.extend(
            [
                _candidate("horizontal_bar", "Horizontal bars are the most readable default for ranked categorical comparisons.", "high"),
                _candidate("lollipop_chart", "A lollipop chart keeps ranking visible with less chart ink than a filled bar.", "medium"),
                _candidate("bar_chart", "A bar chart remains a safe category comparison fallback.", "medium"),
                _candidate("ranked_table", "A ranked table preserves precise values when category labels are long or numerous.", "medium"),
            ]
        )
    if time_field:
        if has_series:
            trend_candidates = [
                _candidate("multi_line_chart", "Time series with multiple numeric series is the strongest default trend view.", "high"),
                _candidate("stacked_area_chart", "Stacked area emphasizes how multiple time series build to the total trend.", "medium"),
            ]
        else:
            trend_candidates = [
                _candidate("line_chart", "A line chart is the clearest way to show trend over time.", "high"),
                _candidate("area_chart", "Area emphasizes the magnitude of the trend without changing the underlying time-series story.", "medium"),
                _candidate("run_chart", "Run charts are appropriate for healthcare operations trends.", "medium"),
                _candidate("sparkline", "A sparkline works when the section needs a compact trend callout.", "low"),
            ]
        if prefer_grouped_comparison:
            candidates.extend(
                [
                    candidate.model_copy(
                        update={
                            "reason": f"{candidate.reason} Kept as a secondary option because the question is primarily asking for ranked grouped comparison."
                        }
                    )
                    for candidate in trend_candidates
                ]
            )
        else:
            candidates = [*trend_candidates, *candidates]
    if has_distribution and {"distribution", "spread", "variability", "variance", "percentile"} & tokens:
        candidates.extend(
            [
                _candidate("box_plot", "A box plot shows spread and outliers directly.", "high"),
                _candidate("histogram", "Histogram shows how values are distributed across the population.", "high"),
                _candidate("percentile_chart", "Percentiles show where concentration and tail behavior sit.", "medium"),
            ]
        )
    if has_distribution and {"target", "goal", "variance", "benchmark"} & tokens:
        candidates.extend(
            [
                _candidate("bullet_chart", "Bullet charts compare actuals against a benchmark cleanly.", "high"),
                _candidate("kpi_variance", "Variance tiles work when a single KPI needs benchmark context.", "medium"),
                _candidate("progress_bar", "Progress bars work for a single KPI against a benchmark or threshold.", "low"),
            ]
        )
    if has_distribution and not grouping_dimension and not time_field:
        candidates.extend(
            [
                _candidate("kpi_card", "A KPI card is the safest single-value summary when the section is scalar.", "high"),
                _candidate("bullet_chart", "A bullet chart adds benchmark context to a scalar KPI.", "medium"),
                _candidate("progress_bar", "Progress bar is a simple bounded KPI summary.", "low"),
            ]
        )
    if {"status", "stage", "stages", "funnel", "journey", "flow"} & tokens and grouping_dimension:
        candidates.append(_candidate("funnel_chart", "A funnel is appropriate when grouped categories represent ordered stages.", "medium"))
    if {"change", "delta", "variance"} & tokens and (time_field or grouping_dimension):
        candidates.append(_candidate("waterfall_chart", "A waterfall chart explains sequential change contributions.", "medium"))
    if top_n:
        candidates.append(_candidate("ranked_table", "A ranked table is a strong fallback for explicit top-N requests.", "medium"))

    deduped: list[VisualChoiceCandidate] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = normalize_visual_kind(candidate.kind)
        if normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(
            candidate.model_copy(
                update={
                    "kind": normalized,
                    "renderer_family": renderer_family_for_kind(normalized),
                    "supports_chart": supports_chart(normalized),
                    "supports_table": supports_table(normalized),
                }
            )
        )
    if not deduped:
        deduped = [
            _candidate("standard_table", "The section falls back to a standard table because no stronger chart fit was available.", "medium")
        ]
    return deduped[:12]


def validate_visual_kind(
    kind: str | None,
    *,
    metric_kind: str = "raw",
    primary_measure: str | None,
    comparison_measure: str | None,
    grouping_dimension: str | None,
    time_field: str | None,
    breakout_dimension: str | None,
    question: str | None,
) -> tuple[bool, ReportVisualKind, list[str]]:
    normalized = normalize_visual_kind(kind)
    rules = VISUAL_REGISTRY.get(normalized)
    if rules is None:
        return False, "standard_table", [f"Visual kind '{kind}' is not in the supported registry."]

    notes: list[str] = []
    is_row_count = bool(primary_measure and primary_measure.lower() == ROW_COUNT_MEASURE)
    has_distribution = metric_kind == "derived" or (primary_measure is not None and not is_row_count)
    has_series = bool(comparison_measure and comparison_measure != primary_measure) or bool(breakout_dimension)
    has_relationship = bool(grouping_dimension and comparison_measure and comparison_measure != primary_measure and has_distribution)
    has_matrix = bool(grouping_dimension and breakout_dimension)
    question_tokens = _question_tokens(question)
    ranking_focus = bool(grouping_dimension and question_tokens & {"which", "largest", "highest", "lowest", "top", "bottom", "longest", "shortest"})
    explicit_comparison_focus = bool(question_tokens & {"compare", "comparison", "versus", "vs", "difference", "gap"})
    composition_focus = bool(
        breakout_dimension
        and question_tokens & {"mix", "share", "composition", "breakdown", "distribution", "disposition", "follow", "follows"}
    )
    grouping_lower = (grouping_dimension or "").lower()
    is_funnel_like = bool(
        grouping_dimension
        and (
            any(token in grouping_lower for token in ("status", "stage", "step", "disposition", "journey"))
            or bool(question_tokens & {"status", "stage", "stages", "funnel", "flow"})
        )
    )
    is_waterfall_like = bool(time_field or question_tokens & {"change", "delta", "variance"})

    if rules.get("requires_time") and not time_field:
        notes.append("This visual requires a usable time field.")
    if rules.get("requires_grouping") and not grouping_dimension:
        notes.append("This visual requires a grouping dimension.")
    if rules.get("requires_series") and not has_series:
        notes.append("This visual requires multiple series, a comparison metric, or a breakout dimension.")
    if rules.get("requires_paired_series") and not (comparison_measure or breakout_dimension):
        notes.append("This visual requires exactly two comparable series that can be mirrored against the same grouped categories.")
    if rules.get("requires_distribution") and not has_distribution:
        notes.append("This visual requires a numeric or derived metric distribution, not pure row count.")
    if rules.get("requires_relationship") and not has_relationship:
        notes.append("This visual requires a grouped relationship between two numeric measures.")
    if rules.get("requires_matrix") and not has_matrix:
        notes.append("This visual requires both a grouping and breakout dimension.")
    if rules.get("requires_funnel") and not is_funnel_like:
        notes.append("This visual requires stage-like grouped values.")
    if rules.get("requires_waterfall") and not is_waterfall_like:
        notes.append("This visual requires sequential change or ordered contributions.")
    if normalized in {"bullet_chart", "progress_bar", "traffic_light", "kpi_variance"} and not has_distribution:
        notes.append("This visual requires a numeric or derived KPI with benchmark context.")
    if normalized == "calendar_heatmap" and not time_field:
        notes.append("Calendar heatmap requires a usable date field.")
    if normalized == "percent_stacked_bar" and not has_series:
        notes.append("Percent-stacked bars require multi-series composition.")
    if normalized == "grouped_bar_chart" and composition_focus and not explicit_comparison_focus:
        notes.append("Grouped bars are not the default when the question is asking for composition within each primary group.")
    if normalized == "bar_chart" and ranking_focus and grouping_dimension and not explicit_comparison_focus and not breakout_dimension:
        notes.append("Generic vertical bars are not the default for ranked categorical questions; prefer horizontal bars or lollipop charts.")
    if (
        normalized == "butterfly_chart"
        and question_tokens
        and not comparison_measure
        and not breakout_dimension
        and not (question_tokens & {"compare", "comparison", "versus", "vs", "difference", "gap"})
    ):
        notes.append("Butterfly charts are only recommended when the section is explicitly comparing two cohorts or measures.")
    if normalized == "butterfly_chart" and ranking_focus and not explicit_comparison_focus and not breakout_dimension:
        notes.append("Butterfly charts are not the default for ranked questions unless the prompt explicitly asks for a mirrored paired comparison.")

    return len(notes) == 0, normalized, notes


def _visual_priority(
    candidate: VisualChoiceCandidate,
    *,
    preferred_kind: str | None,
    question: str | None,
    metric_kind: str,
    primary_measure: str | None,
    comparison_measure: str | None,
    grouping_dimension: str | None,
    time_field: str | None,
    breakout_dimension: str | None,
) -> tuple[int, int, int, str]:
    normalized = normalize_visual_kind(candidate.kind)
    rules = VISUAL_REGISTRY.get(normalized, {})
    family = str(rules.get("family") or "")
    tokens = _question_tokens(question)
    is_row_count = bool(primary_measure and primary_measure.lower() == ROW_COUNT_MEASURE)
    has_distribution = metric_kind == "derived" or (primary_measure is not None and not is_row_count)
    has_series = bool(comparison_measure and comparison_measure != primary_measure) or bool(breakout_dimension)
    ranking_focus = bool(grouping_dimension and tokens & {"which", "largest", "biggest", "highest", "lowest", "top", "bottom", "longest", "shortest"})
    composition_focus = bool(tokens & {"mix", "share", "composition", "breakdown", "distribution", "disposition", "follow", "follows"})
    distribution_focus = bool(tokens & {"distribution", "spread", "variability", "variance", "percentile"})
    relationship_focus = bool(tokens & {"relationship", "driver", "drivers", "vs", "versus", "correlation"})
    trend_focus = bool(time_field and (tokens & {"trend", "trending", "monthly", "weekly", "daily"} or {"over", "time"} <= tokens))
    benchmark_focus = bool(tokens & {"target", "goal", "variance", "benchmark"})
    process_focus = bool(tokens & {"status", "stage", "stages", "funnel", "journey", "flow"})
    change_focus = bool(tokens & {"change", "delta", "variance"})
    score = 0
    if (
        preferred_kind
        and normalized == normalize_visual_kind(preferred_kind)
        and not _should_override_preferred_visual(
            preferred_kind,
            question=question,
            grouping_dimension=grouping_dimension,
            breakout_dimension=breakout_dimension,
        )
    ):
        score += 120
    if supports_chart(normalized):
        score += 12
    if grouping_dimension and family == "comparison":
        score += 24
    if time_field and family == "trend":
        if trend_focus:
            score += 26
        elif not grouping_dimension:
            score += 20
        else:
            score += 4
    if has_distribution and family == "distribution":
        score += 18
    if relationship_focus and family == "relationship":
        score += 26
    if composition_focus and normalized in {"percent_stacked_bar", "stacked_bar_chart", "donut_chart", "treemap", "matrix_table", "heatmap_table"}:
        score += 22
    if ranking_focus and normalized in {"horizontal_bar", "lollipop_chart", "dot_plot", "dumbbell_chart", "butterfly_chart"}:
        score += 20
    if trend_focus and family == "trend":
        score += 18
    if distribution_focus and normalized in {"box_plot", "histogram", "percentile_chart"}:
        score += 22
    if benchmark_focus and normalized in {"bullet_chart", "kpi_variance", "progress_bar"}:
        score += 16
    if process_focus and normalized == "funnel_chart":
        score += 18
    if change_focus and normalized == "waterfall_chart":
        score += 18
    if normalized == "butterfly_chart" and has_series:
        score += 12
    if normalized in {"bar_chart", "horizontal_bar"}:
        score += 6
    if normalized in {"ranked_table", "standard_table"}:
        score -= 8
    if family == "table":
        score -= 4
    if getattr(candidate, "confidence", "medium") == "high":
        score += 6
    elif getattr(candidate, "confidence", "medium") == "low":
        score -= 2
    tier_score = 0 if getattr(candidate, "tier", "curated") == "curated" else 1
    chart_score = 0 if getattr(candidate, "supports_chart", False) else 1
    return (-score, tier_score, chart_score, normalized)


def _should_override_preferred_visual(
    preferred_kind: str | None,
    *,
    question: str | None,
    grouping_dimension: str | None,
    breakout_dimension: str | None,
) -> bool:
    normalized = normalize_visual_kind(preferred_kind)
    if not normalized:
        return False

    tokens = _question_tokens(question)
    ranking_focus = bool(grouping_dimension and tokens & {"which", "largest", "biggest", "highest", "lowest", "top", "bottom", "longest", "shortest"})
    composition_focus = bool(tokens & {"mix", "share", "composition", "breakdown", "distribution", "disposition", "follow", "follows"})

    if normalized == "bar_chart" and ranking_focus:
        return True
    if breakout_dimension and ranking_focus and not composition_focus and normalized in {
        "percent_stacked_bar",
        "stacked_area_chart",
        "multi_line_chart",
    }:
        return True
    return False


def _retier_candidate(candidate: VisualChoiceCandidate, *, tier: str) -> VisualChoiceCandidate:
    normalized = normalize_visual_kind(candidate.kind)
    return candidate.model_copy(
        update={
            "kind": normalized,
            "tier": tier,
            "validation_rationale": candidate.validation_rationale or candidate.reason,
            "renderer_family": getattr(candidate, "renderer_family", None) or renderer_family_for_kind(normalized),
            "supports_chart": bool(getattr(candidate, "supports_chart", False) or supports_chart(normalized)),
            "supports_table": bool(getattr(candidate, "supports_table", False) or supports_table(normalized)),
        }
    )


def resolve_visual_selection(
    *,
    preferred_kind: str | None,
    proposed_candidates: Iterable[VisualChoiceCandidate] | None,
    question: str | None,
    metric_kind: str = "raw",
    primary_measure: str | None,
    comparison_measure: str | None,
    grouping_dimension: str | None,
    time_field: str | None,
    breakout_dimension: str | None,
    top_n: int | None,
) -> ResolvedVisualSelection:
    deterministic_candidates = default_visual_candidates(
        question=question,
        metric_kind=metric_kind,
        primary_measure=primary_measure,
        comparison_measure=comparison_measure,
        grouping_dimension=grouping_dimension,
        time_field=time_field,
        breakout_dimension=breakout_dimension,
        top_n=top_n,
    )
    ordered: list[VisualChoiceCandidate] = []
    if preferred_kind:
        ordered.append(
            _candidate(
                normalize_visual_kind(preferred_kind),
                "Keeps the chart shape already chosen for this section.",
                "medium",
            )
        )
    ordered.extend(list(proposed_candidates or []))
    ordered.extend(deterministic_candidates)

    seen: set[str] = set()
    normalized_candidates: list[VisualChoiceCandidate] = []
    validation_notes: list[str] = []
    for candidate in ordered:
        normalized_kind = normalize_visual_kind(candidate.kind)
        if normalized_kind in seen:
            continue
        seen.add(normalized_kind)
        normalized_candidates.append(
            candidate.model_copy(
                update={
                    "kind": normalized_kind,
                    "validation_rationale": getattr(candidate, "validation_rationale", None) or candidate.reason,
                    "renderer_family": renderer_family_for_kind(normalized_kind),
                    "supports_chart": supports_chart(normalized_kind),
                    "supports_table": supports_table(normalized_kind),
                }
            )
        )

    validated_candidates: list[VisualChoiceCandidate] = []
    validated_kind_set: set[str] = set()
    selected_kind: ReportVisualKind | None = None
    selected_reason = ""
    status = "validated"
    preferred_normalized = normalize_visual_kind(preferred_kind)
    for normalized_candidate in normalized_candidates:
        valid, resolved_kind, notes = validate_visual_kind(
            normalized_candidate.kind,
            question=question,
            metric_kind=metric_kind,
            primary_measure=primary_measure,
            comparison_measure=comparison_measure,
            grouping_dimension=grouping_dimension,
            time_field=time_field,
            breakout_dimension=breakout_dimension,
        )
        if valid:
            if resolved_kind not in validated_kind_set:
                validated_kind_set.add(resolved_kind)
                validated_candidates.append(normalized_candidate.model_copy(update={"kind": resolved_kind}))
            if selected_kind is None:
                selected_kind = resolved_kind
                selected_reason = normalized_candidate.reason
        validation_notes.extend(notes)

    if validated_candidates:
        ranked_candidates = sorted(
            validated_candidates,
            key=lambda candidate: _visual_priority(
                candidate,
                preferred_kind=preferred_kind,
                question=question,
                metric_kind=metric_kind,
                primary_measure=primary_measure,
                comparison_measure=comparison_measure,
                grouping_dimension=grouping_dimension,
                time_field=time_field,
                breakout_dimension=breakout_dimension,
            ),
        )
        if (
            preferred_kind
            and preferred_normalized in {normalize_visual_kind(candidate.kind) for candidate in ranked_candidates}
            and not _should_override_preferred_visual(
                preferred_normalized,
                question=question,
                grouping_dimension=grouping_dimension,
                breakout_dimension=breakout_dimension,
            )
        ):
            selected_kind = preferred_normalized
            selected_reason = next(
                (candidate.reason for candidate in ranked_candidates if normalize_visual_kind(candidate.kind) == preferred_normalized),
                selected_reason,
            )
            status = "validated"
        else:
            selected_kind = normalize_visual_kind(ranked_candidates[0].kind)
            selected_reason = ranked_candidates[0].reason
            if preferred_kind and selected_kind != preferred_normalized:
                status = "fallback"
                validation_notes.append(
                    f"Preferred visual '{preferred_normalized}' was replaced by '{selected_kind}'."
                )
        curated_candidates: list[VisualChoiceCandidate] = []
        curated_seen: set[str] = set()
        for candidate in ranked_candidates:
            normalized_kind = normalize_visual_kind(candidate.kind)
            if normalized_kind in curated_seen:
                continue
            curated_candidates.append(_retier_candidate(candidate, tier="curated"))
            curated_seen.add(normalized_kind)
            if len(curated_candidates) >= CURATED_VISUAL_LIMIT:
                break
        if selected_kind not in curated_seen:
            selected_candidate = next(
                (candidate for candidate in ranked_candidates if normalize_visual_kind(candidate.kind) == selected_kind),
                ranked_candidates[0],
            )
            curated_candidates = [_retier_candidate(selected_candidate, tier="curated"), *curated_candidates[: CURATED_VISUAL_LIMIT - 1]]
            curated_seen = {normalize_visual_kind(candidate.kind) for candidate in curated_candidates}
        advanced_candidates = [
            _retier_candidate(candidate, tier="advanced")
            for candidate in ranked_candidates
            if normalize_visual_kind(candidate.kind) not in curated_seen
        ][:ADVANCED_VISUAL_LIMIT]
        return ResolvedVisualSelection(
            selected_kind=selected_kind,
            curated_candidates=curated_candidates,
            advanced_candidates=advanced_candidates,
            reason=selected_reason or ranked_candidates[0].reason,
            status=status,
            validation_notes=validation_notes,
        )

    fallback = "standard_table"
    normalized_candidates = normalized_candidates or deterministic_candidates[:CURATED_VISUAL_LIMIT]
    validation_notes.append("No chart-safe visual candidate passed validation, so the section fell back to a standard table.")
    curated_fallback = [
        _retier_candidate(candidate, tier="curated")
        for candidate in normalized_candidates[:CURATED_VISUAL_LIMIT]
    ]
    return ResolvedVisualSelection(
        selected_kind=fallback,
        curated_candidates=curated_fallback,
        advanced_candidates=[],
        reason=normalized_candidates[0].reason if normalized_candidates else "Standard table fallback.",
        status="fallback",
        validation_notes=validation_notes,
    )
