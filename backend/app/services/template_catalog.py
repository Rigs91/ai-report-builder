from __future__ import annotations

from app.models.contracts import ReportTemplateDefinition, VisualLintRule


VISUAL_LINT_RULES = [
    VisualLintRule(
        rule_id="max_kpi_cards_per_row",
        applies_to=["kpi_cards"],
        description="Do not show more than four KPI cards per row.",
        threshold="4",
    ),
    VisualLintRule(
        rule_id="max_chart_series_before_small_multiples",
        applies_to=["chart"],
        description="Review any chart with more than four series for small multiples.",
        threshold="4",
    ),
    VisualLintRule(
        rule_id="max_stacked_categories",
        applies_to=["stacked_chart"],
        description="Use an alternate view if stacked categories exceed six.",
        threshold="6",
    ),
    VisualLintRule(
        rule_id="max_pie_slices",
        applies_to=["pie", "donut"],
        description="Avoid pie or donut charts with more than five slices.",
        threshold="5",
    ),
    VisualLintRule(
        rule_id="no_dual_axis_without_justification",
        applies_to=["chart"],
        description="Do not use dual-axis charts without explicit justification.",
        threshold="justification_required",
    ),
    VisualLintRule(
        rule_id="label_wrap_or_fallback",
        applies_to=["chart", "table"],
        description="Long labels require wrapping, abbreviation, or a table fallback.",
        threshold="required",
    ),
    VisualLintRule(
        rule_id="dense_table_controls",
        applies_to=["table"],
        description="Dense tables require sort, search, freeze, or summarization support.",
        threshold="required",
    ),
    VisualLintRule(
        rule_id="chart_context_required",
        applies_to=["chart"],
        description="Every chart requires a title and context note.",
        threshold="required",
    ),
    VisualLintRule(
        rule_id="empty_state_next_action",
        applies_to=["empty_state"],
        description="Empty states must explain what happened and offer a next action.",
        threshold="required",
    ),
]


REPORT_TEMPLATE_DEFINITIONS = [
    ReportTemplateDefinition(
        name="Executive Summary",
        objective="Give leaders a one-screen answer with the most important KPIs and caveats first.",
        preferred_visuals=["kpi_cards", "bar_chart", "summary_table"],
        required_sections=["overview", "key_metrics", "evidence", "caveats"],
        lint_rule_ids=[rule.rule_id for rule in VISUAL_LINT_RULES[:5]],
    ),
    ReportTemplateDefinition(
        name="KPI Performance Report",
        objective="Explain KPI status, comparisons, and accountability.",
        audience_mode="analyst",
        preferred_visuals=["kpi_cards", "table", "bar_chart"],
        required_sections=["kpi_snapshot", "variance", "drivers", "caveats"],
        lint_rule_ids=[rule.rule_id for rule in VISUAL_LINT_RULES],
    ),
    ReportTemplateDefinition(
        name="Trend Analysis",
        objective="Show directional movement, inflections, and timing context.",
        preferred_visuals=["line_chart", "small_multiples", "summary_table"],
        required_sections=["trend", "drivers", "exceptions", "caveats"],
        lint_rule_ids=[rule.rule_id for rule in VISUAL_LINT_RULES],
    ),
    ReportTemplateDefinition(
        name="Comparison Report",
        objective="Compare segments, periods, or benchmarks without forcing manual chart design.",
        preferred_visuals=["bar_chart", "table", "bullet_chart"],
        required_sections=["comparison", "winners_losers", "variance", "caveats"],
        lint_rule_ids=[rule.rule_id for rule in VISUAL_LINT_RULES],
    ),
    ReportTemplateDefinition(
        name="Diagnostic / Outlier Report",
        objective="Surface anomalies, likely drivers, and confidence/caveat notes.",
        audience_mode="analyst",
        preferred_visuals=["scatter_plot", "table", "bar_chart"],
        required_sections=["outliers", "segments", "drivers", "caveats"],
        lint_rule_ids=[rule.rule_id for rule in VISUAL_LINT_RULES],
    ),
    ReportTemplateDefinition(
        name="Operational Monitoring View",
        objective="Provide a repeatable monitoring view with clear thresholds and actionability.",
        audience_mode="analyst",
        preferred_visuals=["kpi_cards", "line_chart", "table"],
        required_sections=["status", "alerts", "recent_changes", "actions"],
        lint_rule_ids=[rule.rule_id for rule in VISUAL_LINT_RULES],
    ),
]
