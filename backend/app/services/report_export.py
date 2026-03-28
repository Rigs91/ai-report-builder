from __future__ import annotations

import html
import math
import shutil
import subprocess
from pathlib import Path

from app.config import AppSettings
from app.models.contracts import AuditMethodologySummary, ComputedMetric, ExportArtifact, IntentBrief, RefinementRecord, RenderedBlock, RenderedReport, ReportPlan
from app.services import report_visual_registry, storage

TABLE_VISUAL_KINDS = {"standard_table", "matrix_table", "heatmap_table", "table", "hierarchical_table", "ranked_table"}
KPI_VISUAL_KINDS = {"kpi_card", "multi_kpi_panel", "kpi_trend", "kpi_variance", "bullet_chart", "progress_bar", "traffic_light", "kpi_row"}


def _safe_slug(value: str) -> str:
    return "".join(char.lower() if char.isalnum() else "-" for char in value).strip("-")


def _format_metric(metric: ComputedMetric) -> str:
    value = metric.value or 0
    if metric.unit == "percent":
        return f"{value:.1%}"
    if abs(value) >= 1000:
        return f"{value:,.1f}"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _render_metric_cards(report: RenderedReport) -> str:
    block = next((item for item in report.blocks if item.kind in {"kpi_row", "status_panel", "delta_callouts"}), None)
    metrics = list(block.body.get("metrics", [])) if block else []
    limit = 4 if report.report_mode == "executive" else 5 if report.report_mode == "operational" else 6
    cards = []
    for metric in metrics[:limit]:
        cards.append(
            f"""
            <article class="metric-card">
              <p class="metric-name">{html.escape(str(metric.get("name", "Metric")))}</p>
              <p class="metric-value">{html.escape(_format_metric(ComputedMetric.model_validate(metric)))}</p>
              <p class="metric-context">{html.escape(str(metric.get("context") or "Deterministic metric from the cleaned working layer."))}</p>
            </article>
            """
        )
    return "".join(cards)


def _render_summary(report: RenderedReport) -> str:
    block = next((item for item in report.blocks if item.kind == "summary"), None)
    if not block:
        return "<p class=\"muted\">Summary unavailable.</p>"
    paragraphs = [paragraph for paragraph in block.body.get("paragraphs", [])]
    return "".join(f"<p>{html.escape(str(paragraph))}</p>" for paragraph in paragraphs)


def _numeric_keys(rows: list[dict[str, object]], label_key: str) -> list[str]:
    if not rows:
        return []
    first_row = rows[0]
    return [key for key in first_row.keys() if key != label_key and isinstance(first_row.get(key), (int, float))]


def _render_visual_error(title: str, detail: str) -> str:
    return (
        '<div class="visual-error">'
        f"<p><strong>{html.escape(title)}</strong></p>"
        f"<p>{html.escape(detail)}</p>"
        "</div>"
    )


def _body_key_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if item]
    return []


def _render_visual_table(rows: list[dict[str, object]]) -> str:
    if not rows:
        return _render_visual_error("No visual rows were emitted", "The export path did not receive any rows for this section visual.")
    headers = list(rows[0].keys())
    head_html = "".join(f"<th>{html.escape(str(header))}</th>" for header in headers)
    row_html: list[str] = []
    for row in rows[:10]:
        row_html.append(
            "<tr>"
            + "".join(f"<td>{html.escape(str(row.get(header, '')))}</td>" for header in headers)
            + "</tr>"
        )
    return (
        '<div class="visual-table-wrap"><table class="visual-table">'
        f"<thead><tr>{head_html}</tr></thead>"
        f"<tbody>{''.join(row_html)}</tbody>"
        "</table></div>"
    )


def _render_kpi_visual(rows: list[dict[str, object]]) -> str:
    if not rows:
        return _render_visual_error("KPI payload is empty", "No KPI rows were available for export.")
    cards = []
    for row in rows[:4]:
        label = html.escape(str(row.get("label", "Metric")))
        actual = html.escape(str(row.get("Actual", row.get("value", "n/a"))))
        target = html.escape(str(row.get("Target", "")))
        variance = html.escape(str(row.get("Variance", "")))
        cards.append(
            f"""
            <article class="metric-card">
              <p class="metric-name">{label}</p>
              <p class="metric-value">{actual}</p>
              {f'<p class="metric-context">Target: {target}</p>' if target else ''}
              {f'<p class="metric-context">Variance: {variance}</p>' if variance else ''}
            </article>
            """
        )
    return f'<div class="metrics">{ "".join(cards) }</div>'


def _render_svg_bar_chart(
    rows: list[dict[str, object]],
    label_key: str,
    numeric_keys: list[str],
    *,
    stacked: bool = False,
) -> str:
    width = 760
    height = 280
    left = 58
    right = 20
    top = 18
    bottom = 52
    inner_width = width - left - right
    inner_height = height - top - bottom
    series_keys = numeric_keys[:3]
    if not series_keys:
        return "<p class=\"muted\">No numeric payload was available for this visual.</p>"

    max_value = 0.0
    for row in rows[:8]:
        if stacked:
            max_value = max(max_value, sum(float(row.get(key, 0) or 0) for key in series_keys))
        else:
            max_value = max(max_value, *(float(row.get(key, 0) or 0) for key in series_keys))
    max_value = max(max_value, 1.0)

    palette = ["#206c68", "#6b8f71", "#c17a2c"]
    band_width = inner_width / max(len(rows[:8]), 1)
    group_width = max(18.0, band_width * 0.72)
    bar_width = group_width if stacked else max(8.0, group_width / max(len(series_keys), 1) - 6.0)

    items: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" aria-label="Chart preview">',
        f'<line x1="{left}" y1="{top + inner_height}" x2="{width - right}" y2="{top + inner_height}" stroke="#cad4cf" stroke-width="1" />',
    ]

    for index, row in enumerate(rows[:8]):
        x_origin = left + index * band_width + (band_width - group_width) / 2
        label = html.escape(str(row.get(label_key, "Item")))
        if stacked:
            current_y = top + inner_height
            for series_index, key in enumerate(series_keys):
                value = float(row.get(key, 0) or 0)
                bar_height = 0.0 if max_value <= 0 else (value / max_value) * inner_height
                current_y -= bar_height
                items.append(
                    f'<rect x="{x_origin:.1f}" y="{current_y:.1f}" width="{group_width:.1f}" height="{bar_height:.1f}" rx="4" fill="{palette[series_index % len(palette)]}" />'
                )
        else:
            for series_index, key in enumerate(series_keys):
                value = float(row.get(key, 0) or 0)
                bar_height = 0.0 if max_value <= 0 else (value / max_value) * inner_height
                bar_x = x_origin + series_index * (bar_width + 6.0)
                bar_y = top + inner_height - bar_height
                items.append(
                    f'<rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_width:.1f}" height="{bar_height:.1f}" rx="4" fill="{palette[series_index % len(palette)]}" />'
                )
        items.append(
            f'<text x="{x_origin + group_width / 2:.1f}" y="{height - 18}" text-anchor="middle" font-size="11" fill="#5d6a68">{label[:18]}</text>'
        )

    items.append("</svg>")
    return "".join(items)


def _render_svg_line_chart(rows: list[dict[str, object]], label_key: str, numeric_keys: list[str]) -> str:
    width = 760
    height = 280
    left = 58
    right = 20
    top = 18
    bottom = 52
    inner_width = width - left - right
    inner_height = height - top - bottom
    key = numeric_keys[0] if numeric_keys else None
    if key is None:
        return "<p class=\"muted\">No numeric payload was available for this visual.</p>"

    values = [float(row.get(key, 0) or 0) for row in rows[:8]]
    max_value = max(values) if values else 1.0
    min_value = min(values) if values else 0.0
    span = max(max_value - min_value, 1.0)
    points: list[str] = []
    labels: list[str] = []

    for index, row in enumerate(rows[:8]):
        value = values[index]
        x = left + (inner_width * index / max(len(values) - 1, 1))
        y = top + inner_height - (((value - min_value) / span) * inner_height)
        points.append(f"{x:.1f},{y:.1f}")
        labels.append(
            f'<text x="{x:.1f}" y="{height - 18}" text-anchor="middle" font-size="11" fill="#5d6a68">{html.escape(str(row.get(label_key, "Point")))[:18]}</text>'
        )

    circles = []
    for point in points:
        x_value, y_value = point.split(",", 1)
        circles.append(f'<circle cx="{x_value}" cy="{y_value}" r="4" fill="#206c68" />')

    return "".join(
        [
            f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" aria-label="Line chart preview">',
            f'<line x1="{left}" y1="{top + inner_height}" x2="{width - right}" y2="{top + inner_height}" stroke="#cad4cf" stroke-width="1" />',
            f'<polyline fill="none" stroke="#206c68" stroke-width="3" points="{" ".join(points)}" />',
            *circles,
            *labels,
            "</svg>",
        ]
    )


def _render_svg_butterfly_chart(rows: list[dict[str, object]], label_key: str, numeric_keys: list[str]) -> str:
    series_keys = numeric_keys[:2]
    if len(series_keys) < 2:
        return _render_visual_error("Butterfly chart unavailable", "Paired numeric series are required for a butterfly chart export.")

    left_key, right_key = series_keys
    width = 760
    height = 300
    center_x = width / 2
    top = 22
    row_height = 38
    available_width = width / 2 - 88
    max_value = max(
        [
            1.0,
            *[abs(float(row.get(left_key, 0) or 0)) for row in rows[:6]],
            *[abs(float(row.get(right_key, 0) or 0)) for row in rows[:6]],
        ]
    )

    items: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" aria-label="Butterfly chart preview">',
        f'<line x1="{center_x:.1f}" y1="{top - 8}" x2="{center_x:.1f}" y2="{height - 28}" stroke="#cad4cf" stroke-width="1" />',
        f'<text x="{center_x - 10:.1f}" y="18" text-anchor="end" font-size="12" fill="#5d6a68">{html.escape(left_key)}</text>',
        f'<text x="{center_x + 10:.1f}" y="18" text-anchor="start" font-size="12" fill="#5d6a68">{html.escape(right_key)}</text>',
    ]

    for index, row in enumerate(rows[:6]):
        y = top + index * row_height
        label = html.escape(str(row.get(label_key, "Item")))
        left_value = abs(float(row.get(left_key, 0) or 0))
        right_value = abs(float(row.get(right_key, 0) or 0))
        left_width = 0.0 if max_value <= 0 else (left_value / max_value) * available_width
        right_width = 0.0 if max_value <= 0 else (right_value / max_value) * available_width
        items.extend(
            [
                f'<rect x="{center_x - left_width:.1f}" y="{y:.1f}" width="{left_width:.1f}" height="20" rx="4" fill="#206c68" />',
                f'<rect x="{center_x:.1f}" y="{y:.1f}" width="{right_width:.1f}" height="20" rx="4" fill="#c17a2c" />',
                f'<text x="{center_x - 12:.1f}" y="{y + 14:.1f}" text-anchor="end" font-size="11" fill="#1f2c2c">{left_value:.1f}</text>',
                f'<text x="{center_x + 12:.1f}" y="{y + 14:.1f}" text-anchor="start" font-size="11" fill="#1f2c2c">{right_value:.1f}</text>',
                f'<text x="{center_x:.1f}" y="{y + 35:.1f}" text-anchor="middle" font-size="11" fill="#5d6a68">{label[:22]}</text>',
            ]
        )

    items.append("</svg>")
    return "".join(items)


def _render_visual(block: RenderedBlock | None) -> str:
    if not block:
        return "<p class=\"muted\">Primary visual unavailable.</p>"

    rows = list(block.body.get("rows", []))
    if not rows:
        return _render_visual_error("Visual unavailable", "No chart rows were emitted for this report.")

    first_row = rows[0]
    keys = list(first_row.keys())
    visual_kind = report_visual_registry.normalize_visual_kind(str(block.body.get("kind") or "").lower())
    label_key = str(block.body.get("x_key") or next((key for key in keys if "label" in key.lower()), keys[0]))
    y_keys = _body_key_list(block.body.get("y_keys")) or _numeric_keys(rows, label_key)
    numeric_keys = [key for key in y_keys if any(isinstance(row.get(key), (int, float)) for row in rows)]

    if visual_kind in KPI_VISUAL_KINDS:
        return _render_kpi_visual(rows)

    if visual_kind in {"line_chart", "multi_line_chart", "area_chart", "stacked_area_chart", "sparkline", "rolling_average_chart", "run_chart", "kpi_trend"}:
        return _render_svg_line_chart(rows, label_key, numeric_keys)
    if visual_kind == "butterfly_chart":
        return _render_svg_butterfly_chart(rows, label_key, numeric_keys)
    if visual_kind in {"stacked_bar_chart", "percent_stacked_bar"}:
        return _render_svg_bar_chart(rows, label_key, numeric_keys, stacked=True)
    if visual_kind in {"horizontal_bar", "bar_chart", "grouped_bar_chart", "lollipop_chart", "dot_plot", "dumbbell_chart", "funnel_chart", "waterfall_chart"}:
        return _render_svg_bar_chart(rows, label_key, numeric_keys)
    if visual_kind in TABLE_VISUAL_KINDS:
        return _render_visual_table(rows)
    if len(rows) < 2 or not numeric_keys:
        return _render_visual_table(rows)

    value_key = numeric_keys[0] if numeric_keys else keys[-1]
    max_value = max(float(row.get(value_key, 0) or 0) for row in rows) or 1.0

    items = []
    for row in rows[:8]:
        raw_value = float(row.get(value_key, 0) or 0)
        width = max(8, int(math.ceil((raw_value / max_value) * 100)))
        items.append(
            f"""
            <div class="chart-row">
              <div class="chart-label">{html.escape(str(row.get(label_key, 'Item')))}</div>
              <div class="chart-track"><span style="width:{width}%"></span></div>
              <div class="chart-value">{html.escape(str(row.get(value_key, '0')))}</div>
            </div>
            """
        )
    return "".join(items)


def _render_sections(report: RenderedReport) -> str:
    summaries = [block for block in report.blocks if block.kind == "section_summary"]
    charts_by_section = {
        str(block.body.get("section_id") or ""): block
        for block in report.blocks
        if block.kind == "section_chart"
    }
    cards: list[str] = []
    limit = 3 if report.report_mode == "executive" else 5 if report.report_mode == "operational" else len(summaries)
    for block in summaries[:limit]:
        section_id = str(block.body.get("section_id") or "")
        paragraphs = "".join(
            f"<p>{html.escape(str(paragraph))}</p>"
            for paragraph in block.body.get("paragraphs", [])
        )
        insights = "".join(
            f"<li>{html.escape(str(item))}</li>"
            for item in block.body.get("insights", [])[:3]
        )
        insights_html = f'<ul class="section-insights">{insights}</ul>' if insights else ""
        visual_html = _render_visual(charts_by_section.get(section_id))
        cards.append(
            f"""
            <section class="panel section-card">
              <div class="section-head">
                <p class="section-kicker">{html.escape(str(block.body.get("section_type") or "analysis"))}</p>
                <h2 class="section-display">{html.escape(block.title)}</h2>
                <p class="section-question">{html.escape(str(block.body.get("question_answered") or ""))}</p>
              </div>
              <div class="section-copy">{paragraphs}</div>
              {insights_html}
              <div class="section-visual">{visual_html}</div>
            </section>
            """
        )
    return "".join(cards) or "<p class=\"muted\">No analytical sections are available for export.</p>"


def _render_caveats(report: RenderedReport) -> str:
    block = next((item for item in report.blocks if item.kind == "caveats"), None)
    items = list(block.body.get("items", [])) if block else []
    if not items:
        return "<li>No additional caveats attached.</li>"
    return "".join(f"<li>{html.escape(str(item))}</li>" for item in items)


def build_export_html(
    *,
    report_plan: ReportPlan,
    rendered_report: RenderedReport,
    methodology: AuditMethodologySummary,
    refinements: list[RefinementRecord],
    intent_brief: IntentBrief,
) -> str:
    del methodology, refinements, intent_brief
    template_variant = rendered_report.template_variant or _safe_slug(report_plan.archetype)
    return f"""<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <title>{html.escape(rendered_report.title_text)}</title>
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <style>
      :root {{
        --ink: #1f2828;
        --muted: #5d6a68;
        --line: #d6ddd9;
        --surface: #f7f6f2;
        --card: #ffffff;
        --accent: #206c68;
        --warning: #a96a1c;
      }}
      @page {{ size: Letter portrait; margin: 0.55in; }}
      * {{ box-sizing: border-box; }}
      body {{
        margin: 0;
        background: linear-gradient(180deg, #f6f2ea 0%, #f8f8f5 100%);
        color: var(--ink);
        font-family: "Segoe UI", sans-serif;
      }}
      .page {{
        width: 100%;
        max-width: 1080px;
        margin: 0 auto;
        padding: 32px;
      }}
      .hero, .panel, .rail-card, .metric-card {{
        background: rgba(255,255,255,0.92);
        border: 1px solid var(--line);
        border-radius: 24px;
      }}
      .hero {{ padding: 28px; margin-bottom: 18px; }}
      .eyebrow {{ text-transform: uppercase; letter-spacing: 0.18em; font-size: 11px; color: var(--muted); }}
      .title {{ font-family: Georgia, serif; font-size: 34px; margin: 10px 0 6px; }}
      .subtitle {{ color: var(--muted); line-height: 1.7; }}
      .summary-copy p {{ margin: 0 0 10px; }}
      .panel {{ padding: 22px; }}
      .section-title {{ font-size: 15px; font-weight: 700; margin: 0 0 12px; }}
      .metrics {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }}
      .metric-card {{ padding: 16px; }}
      .metric-name {{ margin: 0; color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.12em; }}
      .metric-value {{ margin: 10px 0 6px; font-size: 30px; font-weight: 700; }}
      .metric-context {{ margin: 0; color: var(--muted); line-height: 1.6; font-size: 13px; }}
      .visual-error {{ border: 1px solid #e7d4b1; background: #fff7e7; border-radius: 18px; padding: 16px; }}
      .visual-table-wrap {{ overflow-x: auto; border: 1px solid var(--line); border-radius: 18px; background: white; }}
      .visual-table {{ width: 100%; border-collapse: collapse; }}
      .visual-table th, .visual-table td {{ padding: 12px 14px; border-top: 1px solid rgba(31,40,40,0.08); text-align: left; font-size: 13px; }}
      .visual-table th {{ border-top: 0; background: var(--surface); color: var(--muted); text-transform: uppercase; letter-spacing: 0.12em; font-size: 11px; }}
      .chart-row {{ display: grid; grid-template-columns: 1fr 1.5fr auto; gap: 12px; align-items: center; margin-bottom: 10px; }}
      .chart-label, .chart-value {{ font-size: 13px; color: var(--muted); }}
      .chart-track {{ height: 12px; background: #e4ece8; border-radius: 999px; overflow: hidden; }}
      .chart-track span {{ display: block; height: 100%; background: linear-gradient(90deg, var(--accent), #4e8f8b); border-radius: 999px; }}
      .chart-svg {{ width: 100%; height: auto; display: block; }}
      ul {{ margin: 0; padding-left: 18px; }}
      li, p {{ line-height: 1.75; }}
      .section-stack {{ display: grid; gap: 18px; margin-top: 18px; }}
      .section-card {{ break-inside: avoid; }}
      .section-head {{ margin-bottom: 14px; }}
      .section-kicker {{ margin: 0; color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.16em; }}
      .section-display {{ margin: 8px 0 6px; font-size: 24px; font-family: Georgia, serif; }}
      .section-question {{ margin: 0; color: var(--muted); }}
      .section-copy p {{ margin: 0 0 10px; }}
      .section-insights {{ margin-top: 12px; }}
      .section-visual {{ margin-top: 16px; }}
      .footer-card {{ margin-top: 18px; }}
      .muted {{ color: var(--muted); }}
      .footer {{ margin-top: 18px; color: var(--muted); font-size: 12px; }}
      @media print {{
        body {{ background: white; }}
        .page {{ max-width: none; padding: 0; }}
      }}
    </style>
  </head>
  <body class="template-{template_variant}">
    <main class="page">
      <section class="hero">
        <p class="eyebrow">{html.escape(report_plan.archetype)}</p>
        <h1 class="title">{html.escape(rendered_report.title_text)}</h1>
        <p class="subtitle">{html.escape(rendered_report.subtitle or intent_brief.success_question)}</p>
      </section>

      <section class="panel">
        <p class="section-title">Headline metrics</p>
        <div class="metrics">{_render_metric_cards(rendered_report)}</div>
      </section>

      <section class="panel summary-copy">
        <p class="section-title">Executive summary</p>
        {_render_summary(rendered_report)}
      </section>

      <div class="section-stack">
        {_render_sections(rendered_report)}
      </div>

      <section class="panel footer-card">
        <p class="section-title">Caveats</p>
        <ul>{_render_caveats(rendered_report)}</ul>
      </section>

      <p class="footer">Numeric values remain deterministic and tied to the cleaned working layer.</p>
    </main>
  </body>
</html>
"""


def validate_export_surface(rendered_report: RenderedReport, report_plan: ReportPlan) -> list[str]:
    issues: list[str] = []
    if not rendered_report.title_text:
        issues.append("Rendered report is missing a title.")
    if not report_plan.sections:
        issues.append("Report plan is missing structured sections.")
    if not rendered_report.blocks:
        issues.append("Rendered report is missing blocks.")
    if not any(block.kind == "summary" for block in rendered_report.blocks):
        issues.append("Rendered report is missing an executive summary block.")
    if not any(block.kind == "section_summary" for block in rendered_report.blocks):
        issues.append("Rendered report is missing report sections.")
    headline_block = next((block for block in rendered_report.blocks if block.kind == "kpi_row"), None)
    if rendered_report.report_mode == "executive" and not list((headline_block.body.get("metrics", []) if headline_block else [])):
        issues.append("Executive export is missing headline metrics.")
    return issues


def create_html_export(
    *,
    settings: AppSettings,
    session_id: str,
    report_plan: ReportPlan,
    rendered_report: RenderedReport,
    methodology: AuditMethodologySummary,
    refinements: list[RefinementRecord],
    intent_brief: IntentBrief,
) -> tuple[ExportArtifact, str, list[str]]:
    issues = validate_export_surface(rendered_report, report_plan)
    html_payload = build_export_html(
        report_plan=report_plan,
        rendered_report=rendered_report,
        methodology=methodology,
        refinements=refinements,
        intent_brief=intent_brief,
    )
    file_name = f"{session_id[:10]}-{_safe_slug(report_plan.archetype)}.html"
    path = storage.write_html_export(settings, session_id, file_name, html_payload)
    artifact = ExportArtifact(
        format="html",
        file_path=str(path),
        file_name=path.name,
        mime_type="text/html",
        size_bytes=path.stat().st_size,
    )
    return artifact, html_payload, issues


def create_pdf_export(settings: AppSettings, session_id: str, html_artifact: ExportArtifact) -> ExportArtifact:
    node_path = shutil.which("node")
    if not node_path:
        raise ValueError("Node.js was not found on PATH. PDF export requires Node for browser print rendering.")

    playwright_dir = settings.root_dir / "frontend" / "node_modules" / "playwright"
    if not playwright_dir.exists():
        raise ValueError("Playwright is not installed. Run scripts/bootstrap.ps1 before requesting PDF export.")

    pdf_name = Path(html_artifact.file_name).with_suffix(".pdf").name
    target_path = settings.pdf_output_dir / session_id / pdf_name
    target_path.parent.mkdir(parents=True, exist_ok=True)
    script_path = settings.root_dir / "backend" / "scripts" / "render_pdf.mjs"
    command = [
        node_path,
        str(script_path),
        "--input-html",
        html_artifact.file_path,
        "--output-pdf",
        str(target_path),
        "--playwright-dir",
        str(playwright_dir),
    ]
    result = subprocess.run(command, cwd=settings.root_dir, capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(
            "PDF export failed.\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
    pdf_bytes = target_path.read_bytes()
    if not pdf_bytes.startswith(b"%PDF"):
        raise ValueError("PDF export did not produce a valid PDF header.")

    return ExportArtifact(
        format="pdf",
        file_path=str(target_path),
        file_name=target_path.name,
        mime_type="application/pdf",
        size_bytes=len(pdf_bytes),
    )


def attach_export_artifact(rendered_report: RenderedReport, artifact: ExportArtifact) -> RenderedReport:
    next_report = rendered_report.model_copy(deep=True)
    next_report.export_ready = True
    existing = [item for item in next_report.export_artifacts if item.format != artifact.format]
    next_report.export_artifacts = [*existing, artifact]
    return next_report
