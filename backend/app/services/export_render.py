from __future__ import annotations

from html import escape
from math import ceil

from app.models.contracts import (
    AuditMethodologySummary,
    ComputedMetric,
    ComputedReportData,
    ComputedVisualData,
    EvaluationResults,
    RefinementRecord,
    RenderedReport,
    ReportPlan,
)


THEME_BY_VARIANT = {
    "executive_brief": {"accent": "#1e6a64", "soft": "#d5ece8", "ink": "#1f2c2c"},
    "kpi_scorecard": {"accent": "#365f8f", "soft": "#dce7f5", "ink": "#203248"},
    "trend_story": {"accent": "#6b4a8e", "soft": "#ebe1f7", "ink": "#2b2334"},
    "comparison_sheet": {"accent": "#9a5b2e", "soft": "#f7e5d6", "ink": "#33271f"},
    "diagnostic_review": {"accent": "#8a4747", "soft": "#f5d9d6", "ink": "#311f1f"},
    "operations_watch": {"accent": "#2f6a52", "soft": "#dbeee5", "ink": "#1d3028"},
}


def build_export_file_name(session_id: str, rendered_report: RenderedReport, extension: str) -> str:
    revision = max(rendered_report.revision_count, 0)
    slug = (rendered_report.archetype or "report").lower().replace(" ", "-").replace("/", "-")
    return f"{session_id[:8]}-{slug}-r{revision}.{extension}"


def build_report_html_document(
    *,
    report_plan: ReportPlan,
    computed_report_data: ComputedReportData,
    rendered_report: RenderedReport,
    methodology_summary: AuditMethodologySummary | None,
    refinement_history: list[RefinementRecord],
    evaluation_results: EvaluationResults | None,
) -> str:
    theme = THEME_BY_VARIANT.get(rendered_report.template_variant or "executive_brief", THEME_BY_VARIANT["executive_brief"])
    metrics_html = _metric_cards(computed_report_data.metrics[:4], theme["soft"])
    primary_visual = next((item for item in computed_report_data.visuals if item.kind != "table"), None)
    table_visual = next((item for item in computed_report_data.visuals if item.kind == "table"), None)

    methodology_items = [
        *(methodology_summary.lineage_summary if methodology_summary else []),
        *(methodology_summary.repair_summary[:3] if methodology_summary else []),
        *(methodology_summary.metric_definitions[:3] if methodology_summary else []),
        *(methodology_summary.export_summary[:2] if methodology_summary else []),
        *(methodology_summary.evaluation_summary[:2] if methodology_summary else []),
    ]

    refinement_items = "".join(
        f"<li><strong>{escape(item.scope.title())}</strong>: {escape(item.instruction)}"
        f"{' (recomputed)' if item.recomputed else ' (wording only)'}</li>"
        for item in refinement_history[-4:]
    ) or "<li>No refinements have been applied yet.</li>"

    evaluation_items = "".join(
        f"<li><strong>{escape(outcome.case_id)}</strong>: {'pass' if outcome.passed else 'warn'}"
        f"{' - ' + escape(' '.join(outcome.notes)) if outcome.notes else ''}</li>"
        for outcome in (evaluation_results.outcomes if evaluation_results else [])
    ) or "<li>Evaluation results were not generated yet.</li>"

    methodology_html = "".join(f"<li>{escape(item)}</li>" for item in methodology_items) or "<li>Methodology summary pending.</li>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{escape(rendered_report.title_text)}</title>
  <style>
    :root {{
      --bg: #f4efe6;
      --surface: #fffaf4;
      --ink: {theme["ink"]};
      --muted: #647270;
      --line: rgba(31, 44, 44, 0.14);
      --accent: {theme["accent"]};
      --accent-soft: {theme["soft"]};
      --warning: #b06a2d;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: "Segoe UI", Arial, sans-serif;
    }}
    .page {{
      width: 1200px;
      margin: 0 auto;
      padding: 40px 36px 48px;
    }}
    .hero {{
      border: 1px solid var(--line);
      border-radius: 28px;
      padding: 28px 30px;
      background:
        radial-gradient(circle at top right, rgba(255, 255, 255, 0.82), transparent 38%),
        linear-gradient(135deg, var(--accent-soft), #fff8ef 72%);
    }}
    .eyebrow {{
      text-transform: uppercase;
      letter-spacing: 0.18em;
      font-size: 11px;
      color: var(--muted);
      font-weight: 700;
    }}
    h1 {{
      margin: 12px 0 10px;
      font-size: 42px;
      line-height: 1.02;
      letter-spacing: -0.03em;
    }}
    .subtitle {{
      margin: 0;
      font-size: 15px;
      line-height: 1.8;
      color: var(--muted);
      max-width: 820px;
    }}
    .pill-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-top: 18px;
    }}
    .pill {{
      display: inline-flex;
      align-items: center;
      padding: 8px 12px;
      border-radius: 999px;
      border: 1px solid var(--line);
      background: rgba(255, 255, 255, 0.76);
      font-size: 12px;
      font-weight: 700;
    }}
    .section-grid {{
      display: grid;
      grid-template-columns: 1.08fr 0.92fr;
      gap: 18px;
      margin-top: 18px;
    }}
    .panel {{
      border: 1px solid var(--line);
      border-radius: 24px;
      background: var(--surface);
      padding: 20px;
    }}
    .panel h2 {{
      margin: 0 0 12px;
      font-size: 18px;
    }}
    .summary p {{
      margin: 0 0 12px;
      line-height: 1.75;
      color: var(--muted);
      font-size: 14px;
    }}
    .metrics {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
      margin-top: 18px;
    }}
    .metric-card {{
      border-radius: 20px;
      border: 1px solid var(--line);
      padding: 16px;
      background: {theme["soft"]};
    }}
    .metric-card .label {{
      font-size: 11px;
      letter-spacing: 0.16em;
      text-transform: uppercase;
      color: var(--muted);
    }}
    .metric-card .value {{
      margin-top: 10px;
      font-size: 30px;
      font-weight: 700;
    }}
    .metric-card .meta {{
      margin-top: 8px;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.6;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }}
    th, td {{
      border-bottom: 1px solid var(--line);
      padding: 10px 8px;
      text-align: left;
      vertical-align: top;
    }}
    th {{
      font-size: 11px;
      letter-spacing: 0.15em;
      text-transform: uppercase;
      color: var(--muted);
    }}
    ul {{
      margin: 0;
      padding-left: 18px;
      line-height: 1.75;
      color: var(--muted);
      font-size: 14px;
    }}
    .chart-shell {{
      border-radius: 18px;
      border: 1px solid var(--line);
      background: #ffffff;
      padding: 10px 12px;
    }}
    .footer-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 16px;
      margin-top: 18px;
    }}
    .small-title {{
      margin: 0 0 10px;
      font-size: 14px;
      font-weight: 700;
    }}
    @page {{
      size: A4 landscape;
      margin: 14mm;
    }}
  </style>
</head>
<body>
  <div class="page">
    <section class="hero">
      <p class="eyebrow">{escape(report_plan.archetype)} export</p>
      <h1>{escape(rendered_report.title_text)}</h1>
      <p class="subtitle">{escape(rendered_report.subtitle or "Renderer-owned export generated from the deterministic report payload.")}</p>
      <div class="pill-row">
        <span class="pill">{escape(report_plan.archetype)}</span>
        <span class="pill">{escape(report_plan.audience_mode.title())}</span>
        <span class="pill">Revision {max(rendered_report.revision_count, 0)}</span>
      </div>
    </section>

    <section class="section-grid">
      <div>
        <div class="panel summary">
          <h2>Narrative summary</h2>
          {_summary_html(computed_report_data.narrative_summary)}
        </div>
        <div class="metrics">{metrics_html}</div>
      </div>
      <div class="panel">
        <h2>{escape(primary_visual.title if primary_visual else "Primary visual")}</h2>
        <div class="chart-shell">
          {_visual_html(primary_visual)}
        </div>
      </div>
    </section>

    <section class="section-grid">
      <div class="panel">
        <h2>{escape(table_visual.title if table_visual else "Supporting evidence table")}</h2>
        {_table_html(table_visual)}
      </div>
      <div class="panel">
        <h2>Caveats and formulas</h2>
        {_list_html(computed_report_data.caveats + computed_report_data.formula_notes)}
      </div>
    </section>

    <section class="footer-grid">
      <div class="panel">
        <p class="small-title">Methodology</p>
        <ul>{methodology_html}</ul>
      </div>
      <div class="panel">
        <p class="small-title">Refinement history</p>
        <ul>{refinement_items}</ul>
      </div>
      <div class="panel">
        <p class="small-title">Evaluation summary</p>
        <ul>{evaluation_items}</ul>
      </div>
    </section>
  </div>
</body>
</html>"""
    return html


def validate_export_html(html: str) -> list[str]:
    checks: list[str] = []
    if "<!DOCTYPE html>" not in html:
        checks.append("HTML export is missing a DOCTYPE declaration.")
    if "Narrative summary" not in html:
        checks.append("HTML export is missing the narrative summary section.")
    if "Caveats and formulas" not in html:
        checks.append("HTML export is missing the caveat/formula section.")
    return checks


def _metric_cards(metrics: list[ComputedMetric], accent_soft: str) -> str:
    if not metrics:
        return '<div class="metric-card"><div class="label">Metric</div><div class="value">Pending</div><div class="meta">Metrics were not present for export.</div></div>'
    cards = []
    for metric in metrics:
        cards.append(
            f'<div class="metric-card" style="background:{accent_soft}">'
            f'<div class="label">{escape(metric.name)}</div>'
            f'<div class="value">{escape(_format_metric(metric))}</div>'
            f'<div class="meta">{escape(metric.context or metric.formula or "Deterministic metric output.")}</div>'
            "</div>"
        )
    return "".join(cards)


def _format_metric(metric: ComputedMetric) -> str:
    if metric.value is None:
        return "N/A"
    if metric.unit == "percent":
        return f"{metric.value:.1%}"
    if abs(metric.value) >= 1000:
        return f"{metric.value:,.1f}"
    return f"{metric.value:.2f}".rstrip("0").rstrip(".")


def _summary_html(paragraphs: list[str]) -> str:
    if not paragraphs:
        return "<p>No narrative summary was generated.</p>"
    return "".join(f"<p>{escape(paragraph)}</p>" for paragraph in paragraphs)


def _list_html(items: list[str]) -> str:
    if not items:
        return "<ul><li>No items were captured.</li></ul>"
    return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>"


def _table_html(visual: ComputedVisualData | None) -> str:
    if visual is None or not visual.rows:
        return "<p>No table rows were generated.</p>"

    columns = list(visual.rows[0].keys())
    head = "".join(f"<th>{escape(str(column))}</th>" for column in columns)
    rows = []
    for row in visual.rows[:8]:
        cells = "".join(f"<td>{escape(str(row.get(column, '')))}</td>" for column in columns)
        rows.append(f"<tr>{cells}</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def _visual_html(visual: ComputedVisualData | None) -> str:
    if visual is None or not visual.rows:
        return "<p>No visual payload was generated.</p>"

    kind = str(visual.kind or "")
    if kind in {"line_chart", "multi_line_chart", "area_chart", "stacked_area_chart", "sparkline", "rolling_average_chart", "run_chart", "kpi_trend"}:
        return _line_chart_svg(visual)
    if kind in {"kpi_card", "multi_kpi_panel", "kpi_variance", "bullet_chart", "progress_bar", "traffic_light"}:
        return _kpi_visual_svg(visual)
    if kind == "butterfly_chart":
        return _butterfly_chart_svg(visual)
    if kind in {
        "bar_chart",
        "horizontal_bar",
        "grouped_bar_chart",
        "stacked_bar_chart",
        "percent_stacked_bar",
        "lollipop_chart",
        "dot_plot",
        "dumbbell_chart",
        "ranked_table",
    }:
        return _bar_chart_svg(visual)
    if kind in {"table", "standard_table", "matrix_table", "heatmap_table"}:
        return _table_html(visual)
    return "<p>Visual export for this chart type falls back to the supporting table.</p>"


def _safe_number(value: object, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _kpi_visual_svg(visual: ComputedVisualData) -> str:
    row = visual.rows[0] if visual.rows else None
    if row is None:
        return "<p>No KPI data was available.</p>"
    actual_key = next((key for key in (visual.y_keys or []) if key in row), None)
    if actual_key is None:
        actual_key = next(
            (
                key
                for key, value in row.items()
                if key not in {"label", visual.target_key or "", visual.lower_bound_key or "", visual.upper_bound_key or ""}
                and isinstance(value, (int, float))
            ),
            None,
        )
    if actual_key is None:
        return "<p>No KPI data was available.</p>"

    label = escape(str(row.get("label") or visual.title or actual_key))
    actual = _safe_number(row.get(actual_key))
    target = _safe_number(row.get(visual.target_key or "Target"), actual)
    lower = _safe_number(row.get(visual.lower_bound_key or "Lower Bound"), min(actual, target))
    upper = _safe_number(row.get(visual.upper_bound_key or "Upper Bound"), max(actual, target, 1.0))
    minimum = min(lower, actual, target, 0.0)
    maximum = max(upper, actual, target, 1.0)
    denominator = maximum - minimum or 1.0
    progress = max(0.0, min(1.0, (actual - minimum) / denominator))
    target_progress = max(0.0, min(1.0, (target - minimum) / denominator))

    if visual.kind == "traffic_light":
        if actual <= lower:
            active_index = 0
        elif actual >= upper:
            active_index = 2
        else:
            active_index = 1
        tones = ["#c44f4f", "#d48a2f", "#2f8f62"]
        circles = []
        for index, tone in enumerate(tones):
            circles.append(
                f'<circle cx="{120 + index * 110}" cy="92" r="34" fill="{tone}" fill-opacity="{1.0 if index == active_index else 0.24}" stroke="{tone}" stroke-width="4" />'
            )
        return (
            f'<svg viewBox="0 0 540 200" width="100%" height="200" role="img" aria-label="{escape(visual.title)}">'
            f'<text x="24" y="34" font-size="14" font-weight="700" fill="#1f2c2c">{label}</text>'
            f'<text x="24" y="62" font-size="30" font-weight="700" fill="#1f2c2c">{actual:.1f}</text>'
            f'{"".join(circles)}'
            f'<text x="24" y="156" font-size="12" fill="#647270">Lower bound: {lower:.1f}</text>'
            f'<text x="190" y="156" font-size="12" fill="#647270">Target: {target:.1f}</text>'
            f'<text x="326" y="156" font-size="12" fill="#647270">Upper bound: {upper:.1f}</text>'
            f"</svg>"
        )

    bar_width = 420 * progress
    target_x = 60 + 420 * target_progress
    return (
        f'<svg viewBox="0 0 540 200" width="100%" height="200" role="img" aria-label="{escape(visual.title)}">'
        f'<text x="24" y="34" font-size="14" font-weight="700" fill="#1f2c2c">{label}</text>'
        f'<text x="24" y="64" font-size="30" font-weight="700" fill="#1f2c2c">{actual:.1f}</text>'
        '<rect x="60" y="100" width="420" height="18" rx="9" fill="#edf1f0" />'
        f'<rect x="60" y="100" width="{bar_width:.2f}" height="18" rx="9" fill="#1e6a64" />'
        f'<line x1="{target_x:.2f}" y1="92" x2="{target_x:.2f}" y2="126" stroke="#9a5b2e" stroke-width="3" />'
        f'<text x="60" y="154" font-size="12" fill="#647270">Lower bound: {lower:.1f}</text>'
        f'<text x="224" y="154" font-size="12" fill="#647270">Target: {target:.1f}</text>'
        f'<text x="360" y="154" font-size="12" fill="#647270">Upper bound: {upper:.1f}</text>'
        f"</svg>"
    )


def _line_chart_svg(visual: ComputedVisualData) -> str:
    x_key = visual.x_key or "label"
    y_key = next((key for key in (visual.y_keys or []) if key in visual.rows[0]), None)
    if y_key is None:
      y_key = next((key for key in visual.rows[0].keys() if key != x_key), None)
    if y_key is None:
        return "<p>No line data was available.</p>"

    values = [float(row.get(y_key, 0) or 0) for row in visual.rows[:8]]
    labels = [escape(str(row.get(x_key, ""))) for row in visual.rows[:8]]
    max_value = max(values) if values else 1
    width = 540
    height = 220
    padding_x = 38
    padding_y = 20
    usable_width = width - padding_x * 2
    usable_height = height - padding_y * 2
    step = usable_width / max(len(values) - 1, 1)
    points = []
    for index, value in enumerate(values):
        x = padding_x + index * step
        y = padding_y + usable_height - ((value / max_value) * usable_height if max_value else 0)
        points.append((x, y))
    polyline = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    markers = "".join(
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#1e6a64" />'
        for x, y in points
    )
    label_html = "".join(
        f'<text x="{points[index][0]:.1f}" y="{height - 4}" text-anchor="middle" font-size="10" fill="#647270">{label}</text>'
        for index, label in enumerate(labels)
    )
    return (
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="220" role="img" aria-label="{escape(visual.title)}">'
        f'<line x1="{padding_x}" y1="{height - padding_y}" x2="{width - padding_x}" y2="{height - padding_y}" stroke="#d5d8d8" />'
        f'<line x1="{padding_x}" y1="{padding_y}" x2="{padding_x}" y2="{height - padding_y}" stroke="#d5d8d8" />'
        f'<polyline points="{polyline}" fill="none" stroke="#1e6a64" stroke-width="3" />'
        f"{markers}{label_html}</svg>"
    )


def _bar_chart_svg(visual: ComputedVisualData) -> str:
    x_key = visual.x_key or "label"
    y_key = next((key for key in (visual.y_keys or []) if key in visual.rows[0]), None)
    if y_key is None:
        y_key = next((key for key in visual.rows[0].keys() if key != x_key), None)
    if y_key is None:
        return "<p>No bar data was available.</p>"

    rows = visual.rows[:6]
    values = [float(row.get(y_key, 0) or 0) for row in rows]
    labels = [escape(str(row.get(x_key, ""))) for row in rows]
    max_value = max(values) if values else 1
    width = 540
    row_height = 34
    height = max(180, row_height * len(rows) + 40)
    bars = []
    for index, value in enumerate(values):
        top = 12 + index * row_height
        bar_width = 400 * (value / max_value if max_value else 0)
        bars.append(
            f'<text x="0" y="{top + 14}" font-size="11" fill="#647270">{labels[index]}</text>'
            f'<rect x="128" y="{top}" width="{bar_width:.1f}" height="20" rx="8" fill="#1e6a64" />'
            f'<text x="{ceil(138 + bar_width)}" y="{top + 14}" font-size="11" fill="#1f2c2c">{escape(f"{value:,.1f}")}</text>'
        )
    return f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" role="img" aria-label="{escape(visual.title)}">{"".join(bars)}</svg>'


def _butterfly_chart_svg(visual: ComputedVisualData) -> str:
    if not visual.rows:
        return "<p>No butterfly data was available.</p>"
    x_key = visual.x_key or "label"
    y_keys = [key for key in (visual.y_keys or []) if key in visual.rows[0]]
    if len(y_keys) < 2:
        fallback_keys = [
            key
            for key in visual.rows[0].keys()
            if key not in {x_key, visual.series_key or "", "label"} and isinstance(visual.rows[0].get(key), (int, float))
        ]
        y_keys = fallback_keys[:2]
    if len(y_keys) < 2:
        return "<p>The butterfly chart payload is missing the paired numeric series required for export.</p>"

    left_key, right_key = y_keys[:2]
    rows = visual.rows[:6]
    left_values = [abs(float(row.get(left_key, 0) or 0)) for row in rows]
    right_values = [abs(float(row.get(right_key, 0) or 0)) for row in rows]
    labels = [escape(str(row.get(x_key, ""))) for row in rows]
    max_value = max([*left_values, *right_values, 1.0])
    width = 640
    row_height = 40
    height = max(220, row_height * len(rows) + 70)
    center_x = 340
    bar_max_width = 180
    bars = [
        f'<text x="{center_x - 24}" y="20" text-anchor="end" font-size="11" fill="#647270">{escape(left_key.replace("_", " ").title())}</text>',
        f'<text x="{center_x + 24}" y="20" font-size="11" fill="#647270">{escape(right_key.replace("_", " ").title())}</text>',
        f'<line x1="{center_x}" y1="28" x2="{center_x}" y2="{height - 18}" stroke="#d5d8d8" stroke-width="1" />',
    ]
    for index, label in enumerate(labels):
        top = 34 + index * row_height
        left_width = bar_max_width * (left_values[index] / max_value if max_value else 0)
        right_width = bar_max_width * (right_values[index] / max_value if max_value else 0)
        bars.append(
            f'<text x="0" y="{top + 14}" font-size="11" fill="#647270">{label}</text>'
            f'<rect x="{center_x - left_width:.1f}" y="{top}" width="{left_width:.1f}" height="18" rx="8" fill="#b06a2d" />'
            f'<rect x="{center_x}" y="{top}" width="{right_width:.1f}" height="18" rx="8" fill="#1e6a64" />'
            f'<text x="{center_x - left_width - 8:.1f}" y="{top + 14}" text-anchor="end" font-size="11" fill="#1f2c2c">{escape(f"{left_values[index]:,.1f}")}</text>'
            f'<text x="{center_x + right_width + 8:.1f}" y="{top + 14}" font-size="11" fill="#1f2c2c">{escape(f"{right_values[index]:,.1f}")}</text>'
        )
    return f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" role="img" aria-label="{escape(visual.title)}">{"".join(bars)}</svg>'
